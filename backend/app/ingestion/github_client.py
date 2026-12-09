"""Talks to api.github.com and codeload.github.com, and to nothing else."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from app.errors import AppError
from app.ingestion.github_url import GitHubRepo

_API_HOST = "api.github.com"
_SHA = re.compile(r"[0-9a-f]{40}")
_MAX_REDIRECTS = 3


@dataclass(frozen=True)
class ResolvedRepo:
    owner: str
    name: str
    ref: str
    commit_sha: str


def _github_error(status: int | None = None) -> AppError:
    detail = f" (status {status})" if status else ""
    return AppError("github_error", f"GitHub returned an unexpected response{detail}.", 502)


def _check_rate_limit(response: httpx.Response) -> None:
    limited = response.status_code == 429 or (
        response.status_code == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
        )
    )
    if not limited:
        return
    reset = response.headers.get("x-ratelimit-reset", "")
    when = f" after {datetime.fromtimestamp(int(reset), UTC):%H:%M} UTC" if reset.isdigit() else ""
    raise AppError(
        "github_rate_limited",
        f"GitHub's request limit is reached. Try again{when or ' later'}, "
        "or set GITHUB_TOKEN for a higher limit.",
        429,
    )


class GitHubClient:
    def __init__(
        self,
        *,
        token: str | None,
        max_repo_mb: int,
        max_archive_bytes: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._token = token
        self._max_repo_mb = max_repo_mb
        self._max_archive_bytes = max_archive_bytes
        self._http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(30, connect=10),
            follow_redirects=False,
            headers={"User-Agent": "codemind"},
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _api(self, path: str, accept: str) -> httpx.Response:
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        url = httpx.URL(f"https://{_API_HOST}{path}")
        for _ in range(_MAX_REDIRECTS + 1):
            try:
                response = await self._http.get(url, headers=headers)
            except httpx.HTTPError as error:
                raise AppError(
                    "github_unreachable", "GitHub is not reachable. Check your connection.", 502
                ) from error
            if not response.has_redirect_location:
                _check_rate_limit(response)
                return response
            # Renamed repositories redirect within the API host.
            url = url.join(response.headers["location"])
            if (url.scheme, url.host, url.port) != ("https", _API_HOST, None):
                break
        raise _github_error()

    async def resolve(self, repo: GitHubRepo) -> ResolvedRepo:
        """Check that the repository is public and pin the ref to a commit."""
        response = await self._api(f"/repos/{repo.full_name}", "application/vnd.github+json")
        not_found = AppError(
            "repository_not_found",
            f"{repo.full_name} does not exist or is not public.",
            404,
        )
        if response.status_code in (404, 451):
            raise not_found
        if response.status_code == 401:
            raise AppError("github_token_invalid", "GitHub rejected GITHUB_TOKEN.", 502)
        if response.status_code != 200:
            raise _github_error(response.status_code)
        info = response.json()
        if info.get("private", True):
            raise not_found
        if info.get("size", 0) > self._max_repo_mb * 1024:
            raise AppError(
                "repository_too_large",
                f"This repository is larger than the {self._max_repo_mb} MB limit.",
                413,
            )
        owner, _, name = info["full_name"].partition("/")
        ref = repo.ref or info["default_branch"]

        response = await self._api(
            f"/repos/{quote(owner)}/{quote(name)}/commits/{quote(ref)}",
            "application/vnd.github.sha",
        )
        if response.status_code == 409:
            raise AppError("repository_empty", "This repository has no commits.", 422)
        if response.status_code in (404, 422):
            raise AppError("ref_not_found", f"No branch, tag or commit is named {ref}.", 404)
        sha = response.text.strip()
        if response.status_code != 200 or not _SHA.fullmatch(sha):
            raise _github_error(response.status_code)
        return ResolvedRepo(owner, name, ref, sha)

    async def download(self, repo: ResolvedRepo, destination: Path) -> None:
        url = f"https://codeload.github.com/{quote(repo.owner)}/{quote(repo.name)}/tar.gz/{repo.commit_sha}"
        size = 0
        try:
            async with self._http.stream("GET", url) as response:
                if response.status_code != 200:
                    raise _github_error(response.status_code)
                with destination.open("wb") as file:  # noqa: ASYNC230 (small buffered writes)
                    async for block in response.aiter_raw():
                        size += len(block)
                        if size > self._max_archive_bytes:
                            limit = self._max_archive_bytes // (1024 * 1024)
                            raise AppError(
                                "repository_too_large",
                                f"The repository download is larger than the {limit} MB limit.",
                                413,
                            )
                        file.write(block)
        except httpx.HTTPError as error:
            raise AppError("github_unreachable", "The download from GitHub failed.", 502) from error
