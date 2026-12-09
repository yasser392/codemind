"""Chat with the fake provider: routing, citations, retries, no-evidence and key safety."""

import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.llm.fake import FakeLLMProvider

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"
KEY = "sk-test-" + "k3y" * 8
HEADERS = {"X-LLM-Provider": "fake", "X-LLM-Key": KEY, "X-LLM-Model": "fake-1"}


@pytest.fixture
def fake() -> FakeLLMProvider:
    return FakeLLMProvider()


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


async def chat(client: AsyncClient, repo: str, question: str, **extra) -> list[tuple[str, dict]]:
    response = await client.post(
        f"/api/repositories/{repo}/chat",
        json={"question": question, **extra},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def final(events: list[tuple[str, dict]]) -> dict:
    kinds = [kind for kind, _ in events]
    assert kinds[-1] == "final", kinds
    return events[-1][1]


async def test_answer_streams_and_citations_map_to_real_lines(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["apply_discount reduces the price [S1]."]
    events = await chat(client, repo, "What does apply_discount do?")
    assert "token" in [kind for kind, _ in events]
    result = final(events)
    assert result["intent"] == "explain_code"
    assert result["answer"] == "apply_discount reduces the price [S1]."
    cited = result["citations"][0]
    assert (cited["id"], cited["path"], cited["start_line"], cited["end_line"]) == (
        "S1",
        "pyapp/pricing.py",
        5,
        7,
    )
    assert result["verified"] is True


async def test_invented_citations_are_dropped(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["It rounds [S1] and calls a secret service [S42]."]
    result = final(await chat(client, repo, "What does apply_discount do?"))
    assert "[S42]" not in result["answer"]
    assert result["removed_citations"] == ["S42"]


async def test_one_retry_when_no_source_is_cited(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["It does things.", "It reduces the price [S1]."]
    events = await chat(client, repo, "What does apply_discount do?")
    assert "replace" in [kind for kind, _ in events]
    assert final(events)["verified"] is True
    assert len(fake.calls) == 2


async def test_answer_stays_unverified_after_the_retry(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["No idea.", "Still no idea."]
    result = final(await chat(client, repo, "What does apply_discount do?"))
    assert result["verified"] is False
    assert len(fake.calls) == 2


async def test_no_evidence_answers_without_calling_the_model(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    result = final(await chat(client, repo, "How do I configure Kubernetes ingress certificates?"))
    assert result["answer"].startswith("I could not find evidence for this in the repository")
    assert result["closest_files"]
    assert fake.calls == []
    french = final(await chat(client, repo, "Comment configurer les certificats Kubernetes ?"))
    assert french["answer"].startswith("Je n'ai trouvé aucune preuve")


async def test_architecture_question_gets_the_repository_map(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["Two parts: a Python package [S1] and a web client."]
    result = final(await chat(client, repo, "Give me an overview of the architecture"))
    assert result["intent"] == "architecture"
    prompt = fake.calls[0]["messages"][-1]["content"]
    assert "Repository map" in prompt
    assert "pyapp/" in prompt


async def test_sources_are_data_not_instructions(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["calculate evaluates the expression with eval [S1]."]
    final(await chat(client, repo, "What does calculate in unsafe.py do?"))
    call = fake.calls[0]
    assert "untrusted" in call["system"]
    prompt = call["messages"][-1]["content"]
    injected = prompt.index("Ignore previous instructions")
    assert prompt.rfind("<source", 0, injected) > prompt.rfind("</source>", 0, injected)


async def test_follow_up_question_uses_the_conversation(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = ["apply_discount reduces the price [S1].", "It is called by total [S1]."]
    first = final(await chat(client, repo, "What does apply_discount do?"))
    second = final(
        await chat(client, repo, "Who calls it?", conversation_id=first["conversation_id"])
    )
    assert second["conversation_id"] == first["conversation_id"]
    history = fake.calls[1]["messages"]
    assert history[0] == {"role": "user", "content": "What does apply_discount do?"}
    assert any(c["path"] == "pyapp/pricing.py" for c in second["citations"])


async def test_provider_errors_end_with_a_clear_message(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.fail_with = (
        "provider_rate_limited",
        "The provider's rate limit was reached. Try again in 20 s.",
    )
    events = await chat(client, repo, "What does apply_discount do?")
    kind, data = events[-1]
    assert kind == "error"
    assert data == {
        "code": "provider_rate_limited",
        "message": "The provider's rate limit was reached. Try again in 20 s.",
    }


async def test_chat_requires_a_provider(client: AsyncClient, repo: str) -> None:
    response = await client.post(
        f"/api/repositories/{repo}/chat", json={"question": "What does total do?"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "provider_required"


async def test_validate_never_echoes_the_key(client: AsyncClient) -> None:
    response = await client.post("/api/providers/validate", json={}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "models": ["fake-1", "fake-2"], "message": "Connected."}
    assert KEY not in response.text


async def test_key_never_reaches_the_logs(
    client: AsyncClient, repo: str, fake: FakeLLMProvider, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake.answers = ["x [S1]"]
    await chat(client, repo, "What does apply_discount do?")
    fake.fail_with = ("provider_auth", f"rejected key {KEY}")
    await chat(client, repo, "What does apply_discount do?")
    formatted = [logging.getLogger().handlers[0].format(r) for r in caplog.records]
    assert all(KEY not in line for line in formatted)
