"""ruff and bandit on a clean copy of the Python files. The code is read, never run.

The copy holds only the indexed .py files, so a repository cannot ship configuration that
switches checks off, and ruff also runs with --isolated."""

import json
import os
import subprocess
import sys
from pathlib import Path

from app.checks.base import Finding, Severity

RUFF_RULES = "F,E7,E9,B,PLE"
_LOW = {"F401", "F841", "E701", "E702", "E703", "E711", "E712", "E713", "E714", "E731", "E741"}


def _env(home: Path) -> dict[str, str]:
    # A minimal environment: no proxies, credentials or user configuration.
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run(args: list[str], cwd: Path, timeout: float) -> tuple[str, str]:
    """Returns (status, stdout)."""
    try:
        result = subprocess.run(  # noqa: S603 (fixed argument list, no shell)
            args,
            cwd=cwd,
            env=_env(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "timeout", ""
    except OSError:
        return "unavailable", ""
    return "ok", result.stdout


def _relative(path: str, root: Path) -> str:
    """Tool paths can be absolute or relative to the tool's folder (bandit: ./a.py)."""
    candidate = Path(path) if Path(path).is_absolute() else root / path
    try:
        return candidate.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path


def run_ruff(root: Path, timeout: float) -> tuple[str, list[Finding]]:
    status, output = _run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--no-cache",
            "--exit-zero",
            "--output-format",
            "json",
            "--select",
            RUFF_RULES,
            ".",
        ],
        root,
        timeout,
    )
    if status != "ok":
        return status, []
    try:
        items = json.loads(output or "[]")
    except ValueError:
        return "failed", []
    findings = []
    for item in items:
        code = item.get("code") or "syntax-error"
        severity: Severity = "low" if code in _LOW else "medium"
        findings.append(
            Finding(
                "ruff",
                code,
                severity,
                "tool_confirmed",
                item["message"],
                _relative(item["filename"], root),
                item["location"]["row"],
                item.get("end_location", {}).get("row"),
            )
        )
    return "ok", findings


def run_bandit(root: Path, timeout: float) -> tuple[str, list[Finding]]:
    status, output = _run(
        [sys.executable, "-m", "bandit", "-r", ".", "-f", "json", "-q"], root, timeout
    )
    if status != "ok":
        return status, []
    try:
        data = json.loads(output or "{}")
    except ValueError:
        return "failed", []
    findings = []
    for item in data.get("results", []):
        severity = str(item.get("issue_severity", "LOW")).lower()
        lines = item.get("line_range") or [item["line_number"]]
        findings.append(
            Finding(
                "bandit",
                item["test_id"],
                severity if severity in ("high", "medium", "low") else "low",  # type: ignore[arg-type]
                "tool_confirmed" if item.get("issue_confidence") == "HIGH" else "potential",
                item["issue_text"],
                _relative(item["filename"], root),
                item["line_number"],
                max(lines),
            )
        )
    return "ok", findings
