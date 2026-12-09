"""Secret-like values in source files. The value itself is never repeated."""

import re

from app.checks.base import Finding

_NAMED = re.compile(
    r"""(?ix)\b([\w.-]*(?:api[_-]?key|secret|passw(?:or)?d|token|access[_-]?key|private[_-]?key)[\w.-]*)
    ["']?\s*[:=]\s*["']([^"'\s]{12,})["']"""
)
_KNOWN = re.compile(
    r"\b(sk_live_[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{30,}|AKIA[0-9A-Z]{16}|xox[bap]-[0-9A-Za-z-]{20,})"
)
_PLACEHOLDER = re.compile(r"(?i)x{4,}|<|\$\{|example|changeme|placeholder|your[_-]|dummy|test")


def find_secrets(path: str, text: str) -> list[Finding]:
    findings = []
    for number, line in enumerate(text.split("\n"), start=1):
        named = _NAMED.search(line)
        if named and not _PLACEHOLDER.search(named.group(2)):
            name = named.group(1)
        elif _KNOWN.search(line):
            name = None
        else:
            continue
        where = f" in `{name}`" if name else ""
        findings.append(
            Finding(
                "codemind",
                "hardcoded-secret",
                "high",
                "potential",
                f"Possible hardcoded secret{where} (value hidden). Move it to configuration.",
                path,
                number,
            )
        )
    return findings
