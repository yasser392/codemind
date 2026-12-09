from pathlib import Path

from app.checks.base import Finding
from app.checks.javascript import check_javascript
from app.checks.python_tools import run_bandit, run_ruff
from app.checks.secrets import find_secrets
from app.retrieval.text import is_test_path

MAX_FINDINGS = 2000
_ORDER = {"high": 0, "medium": 1, "low": 2}


def run_checks(
    files: list[tuple[str, str, str]], work_dir: Path, timeout: float
) -> tuple[list[Finding], dict[str, str]]:
    """files: (path, language, text). Returns findings, most severe first, and tool statuses."""
    findings: list[Finding] = []
    status = {"ruff": "ok", "bandit": "ok", "codemind": "ok"}
    python = [(path, text) for path, language, text in files if language == "python"]
    if python:
        check_dir = work_dir / "checks"
        for path, text in python:
            target = check_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        status["ruff"], ruff = run_ruff(check_dir, timeout)
        status["bandit"], bandit = run_bandit(check_dir, timeout)
        findings += ruff + bandit
    else:
        status["ruff"] = status["bandit"] = "no_python_files"
    for path, language, text in files:
        if language in ("javascript", "typescript"):
            try:
                findings += check_javascript(path, text)
            except RecursionError:
                status["codemind"] = "partial"
        if language in ("python", "javascript", "typescript", "json"):
            findings += find_secrets(path, text)
    # `assert` is how tests check things; bandit's B101 there is noise.
    findings = [f for f in findings if not (f.rule == "B101" and is_test_path(f.path))]
    unique = {(f.tool, f.rule, f.path, f.line): f for f in findings}
    findings = sorted(unique.values(), key=lambda f: (_ORDER[f.severity], f.path, f.line, f.rule))
    return findings[:MAX_FINDINGS], status
