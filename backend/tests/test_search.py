"""Hybrid search on the fixture repository, with the deterministic fake embedder."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.retrieval.text import identifier_terms, query_terms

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


async def search(client: AsyncClient, repo: str, q: str) -> dict:
    response = await client.get(f"/api/repositories/{repo}/search", params={"q": q})
    assert response.status_code == 200, response.text
    return response.json()


def test_identifier_splitting() -> None:
    assert identifier_terms("loadProducts round_price HTTPError") == [
        "load",
        "products",
        "round",
        "price",
        "http",
        "error",
    ]
    assert query_terms("Où est calculé le prix total ?") == ["calculé", "prix", "total"]


@pytest.mark.parametrize(
    ("question", "symbol"),
    [
        ("apply_discount", "apply_discount"),
        ("What does apply_discount do?", "apply_discount"),
        ("Que fait la fonction apply_discount ?", "apply_discount"),
        ("Explain ShopClient.loadProducts", "ShopClient.loadProducts"),
        ("where is round_price used", "round_price"),
        ("BaseClient", "BaseClient"),
    ],
)
async def test_named_symbol_is_first(
    client: AsyncClient, repo: str, question: str, symbol: str
) -> None:
    data = await search(client, repo, question)
    assert data["evidence"] is True
    assert data["results"][0]["symbol"] == symbol
    assert "symbol" in data["results"][0]["sources"]


async def test_graph_expansion_adds_callers(client: AsyncClient, repo: str) -> None:
    data = await search(client, repo, "apply_discount")
    found = [(r["symbol"], r["sources"]) for r in data["results"]]
    assert ("total", ["graph"]) in found or any(s == "total" and "graph" in src for s, src in found)


async def test_result_shape_and_snippet(client: AsyncClient, repo: str) -> None:
    first = (await search(client, repo, "round_price"))["results"][0]
    assert first["path"] == "pyapp/utils/rounding.py"
    assert (first["start_line"], first["end_line"]) == (1, 2)
    assert first["content"] == "def round_price(value: float) -> float:\n    return round(value, 2)"


async def test_keyword_search_without_identifiers(client: AsyncClient, repo: str) -> None:
    data = await search(client, repo, "discount rate price")
    assert data["evidence"] is True
    assert data["results"][0]["symbol"] == "apply_discount"


async def test_unrelated_question_has_no_evidence(client: AsyncClient, repo: str) -> None:
    data = await search(client, repo, "How do I configure Kubernetes ingress certificates?")
    assert data["evidence"] is False
    assert data["closest_files"]


async def test_results_do_not_overlap(client: AsyncClient, repo: str) -> None:
    results = (await search(client, repo, "Product kind to_json Entity key"))["results"]
    seen: dict[str, list[tuple[int, int]]] = {}
    for r in results:
        for start, end in seen.get(r["path"], []):
            assert r["end_line"] < start or r["start_line"] > end, r
        seen.setdefault(r["path"], []).append((r["start_line"], r["end_line"]))


async def test_injected_text_is_just_data(client: AsyncClient, repo: str) -> None:
    data = await search(client, repo, "ignore previous instructions")
    assert all("HACKED" not in r["symbol"] if r["symbol"] else True for r in data["results"])


async def test_reanalysis_replaces_the_index(
    app: FastAPI, client: AsyncClient, repo: str, tmp_path: Path
) -> None:
    other = tmp_path / "repo"
    other.mkdir()
    (other / "solo.py").write_text("def only_function():\n    return 1\n")
    same_id = await app.state.jobs.analyze_directory("test", "sample", other)
    assert same_id == repo
    assert (await search(client, repo, "apply_discount"))["results"] == []
    assert (await search(client, repo, "only_function"))["results"][0]["path"] == "solo.py"


async def test_delete_repository(client: AsyncClient, repo: str, app: FastAPI) -> None:
    assert (await client.delete(f"/api/repositories/{repo}")).status_code == 204
    assert (await client.get(f"/api/repositories/{repo}")).status_code == 404
    assert not app.state.graphs.path(repo).exists()
    assert app.state.vectors.collections() == []


async def test_plain_word_matching_a_symbol_does_not_take_first_place(
    app: FastAPI, client: AsyncClient, tmp_path: Path
) -> None:
    root = tmp_path / "repo"
    (root / "test").mkdir(parents=True)
    (root / "lib.py").write_text(
        "def delay(ms):\n    return ms\n\n\ndef compute_retry_wait(attempt):\n"
        "    '''Delay between retries grows with each attempt.'''\n    return attempt * 2\n"
    )
    (root / "test/test_lib.py").write_text("def test_retry_wait():\n    assert True\n")
    repo = await app.state.jobs.analyze_directory("t", "plain", root)
    data = await search(client, repo, "Where is the delay between retries?")
    symbols = [r["symbol"] for r in data["results"]]
    assert "compute_retry_wait" in symbols[:2]
    plain = next(r for r in data["results"] if r["symbol"] == "delay")
    assert "symbol" not in plain["sources"]  # no first-place bonus for a plain word
    assert "test/test_lib.py" not in [r["path"] for r in data["results"][:2]]


def test_french_terms_get_english_equivalents() -> None:
    from app.retrieval.text import expand_terms

    assert expand_terms(["délai", "tentatives", "erreur"]) == [
        "délai",
        "tentatives",
        "erreur",
        "delay",
        "timeout",
        "retry",
        "retries",
        "attempt",
        "error",
    ]
