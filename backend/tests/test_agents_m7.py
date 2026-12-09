"""Documentation and dependency-impact answers with the fake provider."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.llm.fake import FakeLLMProvider

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"
HEADERS = {"X-LLM-Provider": "fake", "X-LLM-Key": "k", "X-LLM-Model": "fake-1"}


@pytest.fixture
def fake() -> FakeLLMProvider:
    return FakeLLMProvider()


@pytest.fixture
def settings(settings):
    settings.run_static_checks = True
    return settings


@pytest.fixture
async def client(app: FastAPI, fake: FakeLLMProvider) -> AsyncIterator[AsyncClient]:
    app.state.provider_override = fake
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        yield client


@pytest.fixture
async def repo(app: FastAPI, client: AsyncClient) -> str:
    return await app.state.jobs.analyze_directory("test", "sample", FIXTURE)


async def final(client: AsyncClient, repo: str, question: str) -> dict:
    response = await client.post(
        f"/api/repositories/{repo}/chat", json={"question": question}, headers=HEADERS
    )
    blocks = response.text.strip().split("\n\n")
    last = dict(line.split(": ", 1) for line in blocks[-1].splitlines())
    assert last["event"] == "final", response.text[-500:]
    return json.loads(last["data"])


async def test_impact_question_lists_callers_and_importers(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["Changing `total` affects `checkout` [S2]."]
    result = await final(client, repo, "What happens if I change total?")
    assert result["intent"] == "dependencies"
    prompt = fake.calls[0]["messages"][-1]["content"]
    assert "Impact of changing total" in prompt
    assert "checkout (pyapp/pricing.py:14)" in prompt
    paths = [c["path"] for c in result["citations"]]
    assert paths == ["pyapp/pricing.py"]


async def test_impact_in_french(client: AsyncClient, repo: str, fake: FakeLLMProvider) -> None:
    fake.answers = ["`Product` est utilisé par `checkout` [S1]."]
    result = await final(client, repo, "Qui utilise la classe Product ?")
    assert result["intent"] == "dependencies"
    assert result["language"] == "fr"
    assert "Impact of changing Product" in fake.calls[0]["messages"][-1]["content"]


async def test_issue_question_in_chat_uses_findings(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["Tool-confirmed: bare except in calculate [S1]."]
    result = await final(client, repo, "Are there bugs in this code?")
    assert result["intent"] == "issues"
    assert "E722" in fake.calls[0]["messages"][-1]["content"]


async def test_readme_generation_with_sources_section(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["# Sample shop\n\nPrices come from `apply_discount` [S1]. Invented [S77]."]
    response = await client.post(
        f"/api/repositories/{repo}/documentation", json={"target": "readme"}, headers=HEADERS
    )
    data = response.json()
    assert response.status_code == 200, data
    assert "[S77]" not in data["markdown"]
    assert "## Sources" in data["markdown"]
    cited = data["citations"][0]
    assert (
        f"- [S1] `{cited['path']}` lines {cited['start_line']}–{cited['end_line']}"
        in data["markdown"]
    )
    assert data["verified"] is True


async def test_module_documentation_uses_that_file(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["## pricing\n\n`total` sums discounted prices [S1]."]
    response = await client.post(
        f"/api/repositories/{repo}/documentation",
        json={"target": "module", "path": "pyapp/pricing.py"},
        headers=HEADERS,
    )
    data = response.json()
    assert all(c["path"] == "pyapp/pricing.py" for c in data["citations"])
    prompt = fake.calls[0]["messages"][-1]["content"]
    assert 'path="pyapp/pricing.py"' in prompt


async def test_documentation_for_unknown_file(client: AsyncClient, repo: str) -> None:
    response = await client.post(
        f"/api/repositories/{repo}/documentation",
        json={"target": "module", "path": "../../etc/passwd"},
        headers=HEADERS,
    )
    assert (response.status_code, response.json()["error"]["code"]) == (404, "file_not_found")
