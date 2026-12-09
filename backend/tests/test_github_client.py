from pathlib import Path

import httpx
import pytest

from app.errors import AppError
from app.ingestion.github_client import GitHubClient
from app.ingestion.github_url import GitHubRepo

SHA = "a" * 40
REPO = GitHubRepo("pallets", "demo")
INFO = {"full_name": "pallets/demo", "private": False, "size": 100, "default_branch": "main"}


def client_for(handler, **options) -> GitHubClient:
    defaults = {"token": None, "max_repo_mb": 500, "max_archive_bytes": 1000}
    return GitHubClient(**(defaults | options), transport=httpx.MockTransport(handler))


def api(info: dict | None = None, sha: str = SHA):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commits/main"):
            return httpx.Response(200, text=sha)
        return httpx.Response(200, json=INFO | (info or {}))

    return handler


async def error_code(client: GitHubClient, repo: GitHubRepo = REPO) -> str:
    with pytest.raises(AppError) as error:
        await client.resolve(repo)
    return error.value.code


async def test_resolves_default_branch_to_a_commit() -> None:
    resolved = await client_for(api()).resolve(REPO)
    assert (resolved.owner, resolved.name) == ("pallets", "demo")
    assert (resolved.ref, resolved.commit_sha) == ("main", SHA)


async def test_rejects_private_and_oversized_repositories() -> None:
    assert await error_code(client_for(api({"private": True}))) == "repository_not_found"
    assert await error_code(client_for(api({"size": 501 * 1024}))) == "repository_too_large"


async def test_missing_repository_and_missing_ref_differ() -> None:
    assert await error_code(client_for(lambda _: httpx.Response(404))) == "repository_not_found"

    def no_ref(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422) if "/commits/" in request.url.path else api()(request)

    assert (
        await error_code(client_for(no_ref), GitHubRepo("pallets", "demo", "x")) == "ref_not_found"
    )


async def test_rate_limit_is_explained() -> None:
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1900000000"}
    client = client_for(lambda _: httpx.Response(403, headers=headers))
    with pytest.raises(AppError) as error:
        await client.resolve(REPO)
    assert error.value.code == "github_rate_limited"
    assert "GITHUB_TOKEN" in error.value.message


async def test_network_failure_is_explained() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    assert await error_code(client_for(fail)) == "github_unreachable"


async def test_follows_renames_but_never_leaves_the_api_host() -> None:
    def renamed(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/pallets/demo":
            return httpx.Response(
                301, headers={"location": "https://api.github.com/repositories/7"}
            )
        return api({"full_name": "pallets/new-name"})(request)

    assert (await client_for(renamed).resolve(REPO)).name == "new-name"

    seen: list[str] = []

    def hostile(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})

    assert await error_code(client_for(hostile)) == "github_error"
    assert seen == ["api.github.com"]


async def test_rejects_an_unexpected_commit_id() -> None:
    assert await error_code(client_for(api(sha="../../evil"))) == "github_error"


async def test_download_streams_to_disk_without_the_token(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return (
            httpx.Response(200, stream=httpx.ByteStream(b"x" * 1000))
            if "codeload" in request.url.host
            else api()(request)
        )

    client = client_for(handler, token="ghp_example")
    resolved = await client.resolve(REPO)
    await client.download(resolved, tmp_path / "a.tar.gz")
    assert (tmp_path / "a.tar.gz").stat().st_size == 1000
    assert str(requests[-1].url) == f"https://codeload.github.com/pallets/demo/tar.gz/{SHA}"
    assert requests[0].headers["authorization"] == "Bearer ghp_example"
    assert "authorization" not in requests[-1].headers


async def test_download_stops_at_the_byte_limit(tmp_path: Path) -> None:
    async def endless():
        while True:
            yield b"x" * 600

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "codeload.github.com":
            return httpx.Response(200, content=endless())
        return api()(request)

    client = client_for(handler)
    with pytest.raises(AppError) as error:
        await client.download(await client.resolve(REPO), tmp_path / "a.tar.gz")
    assert error.value.code == "repository_too_large"
