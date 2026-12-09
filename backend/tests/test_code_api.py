"""API tests on the fixture repository, analyzed from disk without GitHub."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        yield client


@pytest.fixture
async def repo(app: FastAPI, client: AsyncClient) -> str:
    return await app.state.jobs.analyze_directory("test", "sample", FIXTURE)


async def test_progress_stages_and_summary(client: AsyncClient, repo: str) -> None:
    data = (await client.get(f"/api/repositories/{repo}")).json()
    assert data["status"] == "ready"
    summary = data["summary"]
    assert summary["files"] == 13
    assert summary["symbols"] == 21
    assert summary["parse_errors"] == 1
    assert summary["calls"]["resolved"] == 12
    assert summary["central"][0] == {
        "id": "sym:web/lib/client.ts::parse",
        "label": "parse",
        "type": "Function",
        "path": "web/lib/client.ts",
        "score": 4,
    }


async def test_file_list(client: AsyncClient, repo: str) -> None:
    files = (await client.get(f"/api/repositories/{repo}/files")).json()["files"]
    assert files[0] == {
        "path": "README.md",
        "language": "markdown",
        "lines": 7,
        "symbols": 0,
        "parse_error": None,
    }
    broken = next(f for f in files if f["path"] == "pyapp/broken.py")
    assert broken["parse_error"].startswith("Syntax error on line 1")
    assert next(f for f in files if f["path"] == "pyapp/models.py")["symbols"] == 6


async def test_file_content_range(client: AsyncClient, repo: str) -> None:
    url = f"/api/repositories/{repo}/files/content"
    data = (await client.get(url, params={"path": "pyapp/pricing.py", "start": 5, "end": 7})).json()
    assert data == {
        "path": "pyapp/pricing.py",
        "language": "python",
        "start": 5,
        "end": 7,
        "total_lines": 20,
        "content": "def apply_discount(price: float, rate: float) -> float:\n"
        '    """Reduce a price by a rate between 0 and 1."""\n'
        "    return r.round_price(price * (1 - rate))",
    }
    whole = (await client.get(url, params={"path": "pyapp/utils/rounding.py"})).json()
    assert (whole["start"], whole["end"]) == (1, 2)


@pytest.mark.parametrize(
    "path", ["../../etc/passwd", "/etc/passwd", "pyapp/../../x", ".env", "pyapp/missing.py"]
)
async def test_only_indexed_files_are_served(client: AsyncClient, repo: str, path: str) -> None:
    response = await client.get(f"/api/repositories/{repo}/files/content", params={"path": path})
    assert (response.status_code, response.json()["error"]["code"]) == (404, "file_not_found")


async def test_bad_line_range(client: AsyncClient, repo: str) -> None:
    url = f"/api/repositories/{repo}/files/content"
    response = await client.get(url, params={"path": "pyapp/pricing.py", "start": 9, "end": 3})
    assert response.status_code == 422


async def test_file_graph(client: AsyncClient, repo: str) -> None:
    data = (await client.get(f"/api/repositories/{repo}/graph", params={"level": "file"})).json()
    assert len(data["nodes"]) == 11
    assert data["hidden"] == 0
    app_node = next(n for n in data["nodes"] if n["id"] == "file:web/App.tsx")
    assert (app_node["type"], app_node["label"], app_node["path"]) == (
        "File",
        "App.tsx",
        "web/App.tsx",
    )
    assert {
        "source": "file:web/App.tsx",
        "target": "file:web/lib/index.ts",
        "type": "DEPENDS_ON",
    } in data["edges"]
    capped = (await client.get(f"/api/repositories/{repo}/graph", params={"limit": 3})).json()
    assert (len(capped["nodes"]), capped["hidden"]) == (3, 8)
    web = {"directory": "web/lib"}
    assert (
        len((await client.get(f"/api/repositories/{repo}/graph", params=web)).json()["nodes"]) == 2
    )


async def test_symbol_graph_for_a_file(client: AsyncClient, repo: str) -> None:
    params = {"level": "symbol", "focus": "file:pyapp/pricing.py"}
    data = (await client.get(f"/api/repositories/{repo}/graph", params=params)).json()
    ids = {node["id"] for node in data["nodes"]}
    assert "sym:pyapp/pricing.py::total" in ids
    total = next(n for n in data["nodes"] if n["id"] == "sym:pyapp/pricing.py::total")
    assert (total["start_line"], total["end_line"]) == (10, 11)


async def test_dependencies_of_a_symbol(client: AsyncClient, repo: str) -> None:
    node = "sym:pyapp/pricing.py::total"
    data = (
        await client.get(f"/api/repositories/{repo}/dependencies", params={"node": node})
    ).json()
    assert data["node"]["label"] == "total"
    assert [(i["id"], i["line"]) for i in data["called_by"]] == [
        ("sym:pyapp/pricing.py::checkout", 16)
    ]
    assert [(i["id"], i["line"]) for i in data["calls"]] == [
        ("sym:pyapp/pricing.py::apply_discount", 11)
    ]
    assert [i["id"] for i in data["imports"]] == [
        "file:pyapp/__init__.py",
        "file:pyapp/utils/rounding.py",
    ]


async def test_dependencies_of_a_file(client: AsyncClient, repo: str) -> None:
    node = "file:pyapp/models.py"
    data = (
        await client.get(f"/api/repositories/{repo}/dependencies", params={"node": node})
    ).json()
    assert [i["id"] for i in data["imports"]] == ["pkg:dataclasses", "pkg:json"]
    assert [(i["id"], i["line"]) for i in data["imported_by"]] == [
        ("file:pyapp/__init__.py", 1),
        ("file:pyapp/pricing.py", 1),
    ]
    assert [i["id"] for i in data["called_by"]] == ["sym:pyapp/pricing.py::checkout"]
    assert data["related"] == [
        {
            "id": "file:pyapp/__init__.py",
            "label": "__init__.py",
            "type": "File",
            "path": "pyapp/__init__.py",
            "start_line": None,
            "end_line": None,
            "line": None,
        }
    ]


async def test_unknown_node(client: AsyncClient, repo: str) -> None:
    response = await client.get(f"/api/repositories/{repo}/dependencies", params={"node": "x"})
    assert (response.status_code, response.json()["error"]["code"]) == (404, "node_not_found")


async def test_node_search(client: AsyncClient, repo: str) -> None:
    data = (await client.get(f"/api/repositories/{repo}/nodes", params={"q": "client"})).json()
    labels = [n["label"] for n in data["nodes"]]
    assert labels[:2] == ["client.ts", "BaseClient"]
    assert "ShopClient.loadProducts" in labels


async def test_repository_not_ready(client: AsyncClient) -> None:
    response = await client.get("/api/repositories/nope/graph")
    assert response.status_code == 404
