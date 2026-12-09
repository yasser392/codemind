import pytest

from app.errors import AppError
from app.ingestion.github_url import parse_github_url


@pytest.mark.parametrize(
    ("url", "owner", "repo", "ref"),
    [
        ("https://github.com/pallets/itsdangerous", "pallets", "itsdangerous", None),
        ("https://github.com/pallets/itsdangerous/", "pallets", "itsdangerous", None),
        ("https://github.com/pallets/itsdangerous.git", "pallets", "itsdangerous", None),
        ("  https://github.com/a/b  ", "a", "b", None),
        ("https://github.com/vercel/next.js", "vercel", "next.js", None),
        ("https://github.com/a/b/tree/main", "a", "b", "main"),
        ("https://github.com/a/b/tree/feature/new-ui", "a", "b", "feature/new-ui"),
    ],
)
def test_accepts_public_repository_urls(url: str, owner: str, repo: str, ref: str | None) -> None:
    parsed = parse_github_url(url)
    assert (parsed.owner, parsed.repo, parsed.ref) == (owner, repo, ref)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "pallets/itsdangerous",
        "http://github.com/a/b",
        "ssh://git@github.com/a/b",
        "git@github.com:a/b.git",
        "file:///etc/passwd",
        "https://gitlab.com/a/b",
        "https://github.com.evil.example/a/b",
        "https://evil.example/github.com/a/b",
        "https://user:pass@github.com/a/b",
        "https://github.com@evil.example/a/b",
        "https://github.com:8443/a/b",
        "https://github.com/a",
        "https://github.com/a/b?tab=readme",
        "https://github.com/a/b#readme",
        "https://github.com/a/..",
        "https://github.com/a/.",
        "https://github.com/a/.git",
        "https://github.com/-a/b",
        "https://github.com/a/b/blob/main/x.py",
        "https://github.com/a/b/tree/../../x",
        "https://github.com/a/b/tree/",
        "https://github.com/a/b%2f..",
        "https://github.com/a/b\nHost: evil.example",
        "https://github.com/а/b",
        "https://github.com/a/" + "b" * 101,
    ],
)
def test_rejects_everything_else(url: str) -> None:
    with pytest.raises(AppError) as error:
        parse_github_url(url)
    assert error.value.code == "invalid_url"


@pytest.mark.parametrize("ref", ["../x", "a..b", "-rf", "a b", "/main", "main/", "a//b", "x" * 201])
def test_rejects_unsafe_explicit_refs(ref: str) -> None:
    with pytest.raises(AppError) as error:
        parse_github_url("https://github.com/a/b", ref=ref)
    assert error.value.code == "invalid_ref"


def test_explicit_ref_replaces_the_one_in_the_url() -> None:
    assert parse_github_url("https://github.com/a/b/tree/main", ref="v1.0").ref == "v1.0"
