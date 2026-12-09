"""Static findings on the fixture: right tool, rule, file and line, with labels."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.checks.javascript import check_javascript
from app.checks.secrets import find_secrets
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


def key(finding: dict) -> tuple:
    return (finding["tool"], finding["rule"], finding["path"], finding["line"])


async def test_deliberate_issues_are_found_at_the_right_lines(
    client: AsyncClient, repo: str
) -> None:
    data = (await client.post(f"/api/repositories/{repo}/issues", json={})).json()
    found = {key(f): f for f in data["findings"]}
    bare_except = found[("ruff", "E722", "pyapp/unsafe.py", 5)]
    assert bare_except["label"] == "tool_confirmed"
    use_of_eval = found[("bandit", "B307", "pyapp/unsafe.py", 4)]
    assert use_of_eval["severity"] == "medium"
    assert "return eval(expression)" in use_of_eval["snippet"]
    inner_html = found[("codemind", "js-inner-html", "web/legacy.js", 4)]
    assert inner_html["label"] == "potential"
    assert data["summary"]["tools"] == {"ruff": "ok", "bandit": "ok", "codemind": "ok"}
    assert data["explanation"] is None


async def test_findings_are_ordered_by_severity(client: AsyncClient, repo: str) -> None:
    findings = (await client.post(f"/api/repositories/{repo}/issues", json={})).json()["findings"]
    order = {"high": 0, "medium": 1, "low": 2}
    ranks = [order[f["severity"]] for f in findings]
    assert ranks == sorted(ranks)


async def test_repository_cannot_switch_off_the_checks(
    app: FastAPI, client: AsyncClient, tmp_path: Path
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[tool.ruff.lint]\nignore = ["E722"]\n[tool.bandit]\nskips = ["B307"]\n'
    )
    (root / "ruff.toml").write_text('lint.ignore = ["E722"]\n')
    (root / "a.py").write_text("try:\n    eval('1')\nexcept:\n    pass\n")
    repo = await app.state.jobs.analyze_directory("t", "configured", root)
    rules = {
        f["rule"]
        for f in (await client.post(f"/api/repositories/{repo}/issues", json={})).json()["findings"]
    }
    assert {"E722", "B307"} <= rules


async def test_ai_explanation_labels_findings_and_cites_them(
    client: AsyncClient, repo: str, fake: FakeLLMProvider
) -> None:
    fake.answers = [
        "Tool-confirmed: `calculate` calls eval on input [S1]. Potential: innerHTML [S9]."
    ]
    data = (
        await client.post(
            f"/api/repositories/{repo}/issues", json={"explain": True}, headers=HEADERS
        )
    ).json()
    explanation = data["explanation"]
    assert explanation["citations"][0]["path"] in {f["path"] for f in data["findings"]}
    assert explanation["removed_citations"] == ["S9"] or "S9" not in explanation["answer"]
    system = fake.calls[0]["system"]
    assert "Tool-confirmed" in system and "Potential" in system and "never" in system.lower()


async def test_explanation_needs_a_provider(client: AsyncClient, repo: str) -> None:
    response = await client.post(f"/api/repositories/{repo}/issues", json={"explain": True})
    assert response.json()["error"]["code"] == "provider_required"


def test_javascript_checks() -> None:
    source = (
        "eval(code);\n"
        "const f = new Function('a', 'return a');\n"
        "el.innerHTML = html;\n"
        "try { run() } catch (e) {}\n"
        "<div dangerouslySetInnerHTML={{ __html: x }} />;\n"
        "document.write(x);\n"
        "// eval(commented) is ignored\n"
    )
    found = [(f.rule, f.line) for f in check_javascript("a.jsx", source)]
    assert found == [
        ("js-eval", 1),
        ("js-new-function", 2),
        ("js-inner-html", 3),
        ("js-empty-catch", 4),
        ("js-dangerously-set-inner-html", 5),
        ("js-document-write", 6),
    ]


def test_secret_like_values_are_reported_without_the_value() -> None:
    value = "sk_live_" + "Z" * 24
    findings = find_secrets("config.py", f'API_KEY = "{value}"\npassword = ""\nname = "short"\n')
    assert [(f.rule, f.line) for f in findings] == [("hardcoded-secret", 1)]
    assert value not in findings[0].message


def test_asserts_in_tests_and_duplicates_are_not_reported(tmp_path: Path) -> None:
    from app.checks.runner import run_checks

    code = "def f(x):\n    assert x\n    return x\n"
    findings, _ = run_checks(
        [("tests/test_a.py", "python", code), ("src/a.py", "python", code)], tmp_path, 60
    )
    b101 = [(f.path, f.line) for f in findings if f.rule == "B101"]
    assert b101 == [("src/a.py", 2)]
    keys = [(f.tool, f.rule, f.path, f.line) for f in findings]
    assert len(keys) == len(set(keys))
