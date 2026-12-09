import asyncio
import io
import tarfile
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.services.models import Job, JobStage

SHA_1, SHA_2 = "1" * 40, "2" * 40


def tarball(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(f"demo-sha/{name}")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class FakeGitHub:
    def __init__(self) -> None:
        self.sha = SHA_1
        self.files = {"a.py": b"x = 1\ny = 2\n", "README.md": b"# Demo\n", ".env": b"KEY=1"}
        self.downloads = 0
        self.gate = asyncio.Event()
        self.gate.set()
        self.archive: bytes | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "codeload.github.com":
            self.downloads += 1
            await self.gate.wait()
            return httpx.Response(200, stream=httpx.ByteStream(self.archive or tarball(self.files)))
        if "/commits/" in request.url.path:
            return httpx.Response(200, text=self.sha)
        if "missing" in request.url.path:
            return httpx.Response(404)
        name = request.url.path.removeprefix("/repos/")
        return httpx.Response(
            200, json={"full_name": name, "private": False, "size": 1, "default_branch": "main"}
        )


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def app(settings: Settings, github: FakeGitHub) -> FastAPI:
    return create_app(settings, github_transport=httpx.MockTransport(github))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        yield client


async def analyze(client: AsyncClient, url: str = "https://github.com/o/demo") -> dict:
    response = await client.post("/api/repositories/analyze", json={"url": url})
    assert response.status_code == 202, response.text
    return response.json()


async def wait_for_job(client: AsyncClient, job_id: str) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/jobs/{job_id}")).json()
        if job["stage"] in {"done", "failed"}:
            return job
        await asyncio.sleep(0.01)
    raise AssertionError(f"job did not finish: {job}")


async def test_analyze_stores_files_and_summary(client: AsyncClient, settings: Settings) -> None:
    started = await analyze(client)
    job = await wait_for_job(client, started["job_id"])
    assert (job["stage"], job["error"]) == ("done", None)

    repo = (await client.get(f"/api/repositories/{started['repository_id']}")).json()
    assert (repo["owner"], repo["name"], repo["ref"]) == ("o", "demo", "main")
    assert repo["commit_sha"] == SHA_1
    assert repo["status"] == "ready"
    assert repo["analyzed_at"].endswith("Z")
    assert repo["summary"]["files"] == 2
    assert repo["summary"]["lines"] == 3
    assert repo["summary"]["languages"] == {"markdown": 1, "python": 1}
    assert repo["summary"]["skipped"] == {"secret": 1}
    assert [r["id"] for r in (await client.get("/api/repositories")).json()] == [repo["id"]]
    assert list((settings.data_dir / "tmp").iterdir()) == []


async def test_invalid_url_and_missing_repository_fail_immediately(client: AsyncClient) -> None:
    for url, status, code in [
        ("https://evil.example/a/b", 422, "invalid_url"),
        ("https://github.com/o/missing", 404, "repository_not_found"),
    ]:
        response = await client.post("/api/repositories/analyze", json={"url": url})
        assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert (await client.get("/api/repositories")).json() == []


async def test_same_commit_is_not_analyzed_twice(client: AsyncClient, github: FakeGitHub) -> None:
    first = await analyze(client)
    await wait_for_job(client, first["job_id"])
    assert await analyze(client, "https://github.com/O/Demo.git") == first
    assert github.downloads == 1


async def test_new_commit_replaces_the_data(client: AsyncClient, github: FakeGitHub) -> None:
    first = await analyze(client)
    await wait_for_job(client, first["job_id"])
    github.sha, github.files = SHA_2, {"b.ts": b"export {}\n"}
    second = await analyze(client)
    assert second["repository_id"] == first["repository_id"]
    assert (await wait_for_job(client, second["job_id"]))["stage"] == "done"
    repo = (await client.get(f"/api/repositories/{first['repository_id']}")).json()
    assert repo["commit_sha"] == SHA_2
    assert repo["summary"]["languages"] == {"typescript": 1}


async def test_failed_update_keeps_the_previous_data(
    client: AsyncClient, github: FakeGitHub
) -> None:
    first = await analyze(client)
    await wait_for_job(client, first["job_id"])
    github.sha, github.archive = SHA_2, b"broken"
    job = await wait_for_job(client, (await analyze(client))["job_id"])
    assert job["stage"] == "failed"
    assert job["error"]["code"] == "invalid_archive"
    repo = (await client.get(f"/api/repositories/{first['repository_id']}")).json()
    assert (repo["status"], repo["commit_sha"], repo["summary"]["files"]) == ("ready", SHA_1, 2)


async def test_failed_first_analysis_can_be_retried(
    client: AsyncClient, github: FakeGitHub
) -> None:
    github.archive = b"broken"
    first = await analyze(client)
    assert (await wait_for_job(client, first["job_id"]))["stage"] == "failed"
    url = f"/api/repositories/{first['repository_id']}"
    assert (await client.get(url)).json()["status"] == "failed"
    github.archive = None
    assert (await wait_for_job(client, (await analyze(client))["job_id"]))["stage"] == "done"
    assert (await client.get(url)).json()["status"] == "ready"


async def test_only_one_analysis_per_repository(client: AsyncClient, github: FakeGitHub) -> None:
    github.gate.clear()
    results = await asyncio.gather(*(analyze(client) for _ in range(3)))
    assert len({r["job_id"] for r in results}) == 1
    repo = (await client.get(f"/api/repositories/{results[0]['repository_id']}")).json()
    assert (repo["status"], repo["summary"]) == ("analyzing", None)
    github.gate.set()
    await wait_for_job(client, results[0]["job_id"])
    assert github.downloads == 1


async def test_at_most_two_analyses_run_at_once(client: AsyncClient, github: FakeGitHub) -> None:
    github.gate.clear()
    jobs = [await analyze(client, f"https://github.com/o/r{i}") for i in range(3)]
    await asyncio.sleep(0.1)
    stages = [(await client.get(f"/api/jobs/{j['job_id']}")).json()["stage"] for j in jobs]
    assert sorted(stages) == ["fetching", "fetching", "queued"]
    github.gate.set()
    for job in jobs:
        assert (await wait_for_job(client, job["job_id"]))["stage"] == "done"


async def test_slow_job_times_out(settings: Settings, github: FakeGitHub) -> None:
    settings.job_timeout_s = 0.05
    github.gate.clear()
    app = create_app(settings, github_transport=httpx.MockTransport(github))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        job = await wait_for_job(client, (await analyze(client))["job_id"])
    assert job["error"]["code"] == "timeout"


async def test_interrupted_jobs_fail_at_startup(app: FastAPI) -> None:
    async with app.router.lifespan_context(app), app.state.sessions() as session:
        session.add(Job(id="old", repository_id="gone", stage=JobStage.EXTRACTING))
        await session.commit()
    async with app.router.lifespan_context(app), app.state.sessions() as session:
        job = (await session.scalars(select(Job).where(Job.id == "old"))).one()
        assert (job.stage, job.error_code) == (JobStage.FAILED, "interrupted")


async def test_unknown_ids_return_404(client: AsyncClient) -> None:
    assert (await client.get("/api/jobs/nope")).json()["error"]["code"] == "job_not_found"
    response = await client.get("/api/repositories/nope")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "repository_unknown")
