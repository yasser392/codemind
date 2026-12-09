"""Strict parsing of public GitHub repository URLs."""

import re
from dataclasses import dataclass

from app.errors import AppError

_URL = re.compile(
    r"https://github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100})"
    r"(?:/tree/(?P<ref>[^?#]+?))?/?"
)
_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/+@-]{0,199}")


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    repo: str
    ref: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


def _check_ref(ref: str) -> str:
    if not _REF.fullmatch(ref) or ".." in ref or "//" in ref or ref.endswith("/"):
        raise AppError("invalid_ref", "This branch, tag or commit name is not valid.", 422)
    return ref


def parse_github_url(url: str, ref: str | None = None) -> GitHubRepo:
    """Everything after /tree/ is the ref, because branch names can contain slashes."""
    match = _URL.fullmatch(url.strip())
    repo = match["repo"].removesuffix(".git") if match else ""
    url_ref = match["ref"] if match else None
    if not match or repo in {"", ".", ".."} or (url_ref and ".." in url_ref):
        raise AppError(
            "invalid_url",
            "Enter a public repository address such as https://github.com/owner/repository.",
            422,
        )
    chosen = ref or url_ref
    return GitHubRepo(match["owner"], repo, _check_ref(chosen) if chosen else None)
