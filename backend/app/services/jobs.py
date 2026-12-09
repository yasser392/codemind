"""Runs repository analyses in the background of the single backend process."""

import asyncio
import logging
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from sqlalchemy import select, update

from app.checks.runner import run_checks
from app.config import Settings
from app.errors import AppError
from app.graph.builder import build_graph
from app.ingestion.extraction import ExtractionLimits, ExtractionResult, extract_archive
from app.ingestion.filters import SOURCE_LANGUAGES, FileFilter
from app.ingestion.github_client import GitHubClient, ResolvedRepo
from app.parsing.workers import parse_files
from app.retrieval.embeddings import EmbeddingService
from app.retrieval.vectors import VectorIndex
from app.services.database import Sessions
from app.services.graphs import GraphStore
from app.services.models import Job, JobStage, Repository, now
from app.services.pipeline import (
    INDEX_VERSION,
    build_chunks,
    load_files,
    replace_files,
    store_chunks,
    store_issues,
    summarize,
)

logger = logging.getLogger(__name__)

MB = 1024 * 1024
T = TypeVar("T")


class JobRunner:
    def __init__(
        self,
        settings: Settings,
        sessions: Sessions,
        github: GitHubClient,
        graphs: GraphStore,
        embeddings: EmbeddingService,
        vectors: VectorIndex,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._github = github
        self._graphs = graphs
        self._embeddings = embeddings
        self._vectors = vectors
        self._slots = asyncio.Semaphore(settings.max_concurrent_jobs)
        self._submit_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._tmp = settings.data_dir / "tmp"

    async def start(self) -> None:
        """Clean up after a previous process that stopped in the middle of a job."""
        shutil.rmtree(self._tmp, ignore_errors=True)
        self._tmp.mkdir(parents=True, exist_ok=True)
        async with self._sessions.begin() as session:
            await session.execute(
                update(Job)
                .where(Job.stage.not_in([JobStage.DONE, JobStage.FAILED]))
                .values(
                    stage=JobStage.FAILED,
                    error_code="interrupted",
                    error_message="The backend stopped during this analysis. Start it again.",
                )
            )

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def submit(self, repo: ResolvedRepo, *, start: bool = True) -> Job:
        """Start an analysis, or return the job that already covers this commit."""
        key = f"{repo.owner}/{repo.name}".lower() + f"@{repo.ref}"
        async with self._submit_lock, self._sessions.begin() as session:
            repository = await session.scalar(select(Repository).where(Repository.key == key))
            if repository is None:
                repository = Repository(key=key, owner=repo.owner, name=repo.name, ref=repo.ref)
                session.add(repository)
                await session.flush()
            else:
                latest = await session.scalar(latest_job(repository.id))
                up_to_date = (
                    repository.commit_sha == repo.commit_sha
                    and repository.index_version == INDEX_VERSION
                )
                if latest and (not JobStage(latest.stage).finished or up_to_date):
                    return latest
            job = Job(repository_id=repository.id)
            session.add(job)
        if not start:
            return job
        task = asyncio.create_task(self._run(job.id, repository.id, repo))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def is_running(self, repository_id: str) -> bool:
        async with self._sessions() as session:
            job = await session.scalar(latest_job(repository_id))
        return job is not None and not JobStage(job.stage).finished

    async def _set(self, job_id: str, **values: object) -> None:
        async with self._sessions.begin() as session:
            await session.execute(update(Job).where(Job.id == job_id).values(**values))

    async def _stage(self, job_id: str, stage: JobStage, total: int | None = None) -> None:
        current = None if total is None else 0
        await self._set(job_id, stage=stage, progress_current=current, progress_total=total)

    async def _run(self, job_id: str, repository_id: str, repo: ResolvedRepo) -> None:
        async with self._slots:
            work_dir = Path(tempfile.mkdtemp(dir=self._tmp))
            try:
                async with asyncio.timeout(self._settings.job_timeout_s):
                    await self._analyze(job_id, repository_id, repo, work_dir)
            except AppError as error:
                await self._fail(job_id, error.code, error.message)
            except TimeoutError:
                limit = f"{self._settings.job_timeout_s:g}"
                await self._fail(job_id, "timeout", f"The analysis took longer than {limit} s.")
            except Exception:
                logger.exception("Analysis failed for job %s", job_id)
                await self._fail(job_id, "internal_error", "The analysis failed unexpectedly.")
            finally:
                await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)

    async def _fail(self, job_id: str, code: str, message: str) -> None:
        await self._set(job_id, stage=JobStage.FAILED, error_code=code, error_message=message)

    async def _analyze(
        self, job_id: str, repository_id: str, repo: ResolvedRepo, work_dir: Path
    ) -> None:
        settings = self._settings
        await self._stage(job_id, JobStage.FETCHING)
        archive = work_dir / "archive.tar.gz"
        await self._github.download(repo, archive)

        await self._stage(job_id, JobStage.EXTRACTING)
        extracted = await asyncio.to_thread(
            extract_archive,
            archive,
            work_dir / "source",
            FileFilter(
                max_file_bytes=settings.max_file_kb * 1024,
                extra_ignores=settings.extra_ignore_patterns,
            ),
            ExtractionLimits(
                max_files=settings.max_files, max_total_bytes=settings.max_extracted_mb * MB
            ),
        )
        await self._process(job_id, repository_id, repo, work_dir / "source", extracted)

    async def _process(
        self,
        job_id: str,
        repository_id: str,
        repo: ResolvedRepo,
        root: Path,
        extracted: ExtractionResult,
    ) -> None:
        files = await asyncio.to_thread(load_files, root, extracted.files)
        sources = [f for f in files if Path(f.path).suffix.lower() in SOURCE_LANGUAGES]

        await self._stage(job_id, JobStage.PARSING, total=len(sources))
        parsed_list = await self._tracked(
            job_id,
            lambda report, cancel: parse_files(
                [(f.path, f.content) for f in sources],
                timeout=self._settings.parse_timeout_per_file_s,
                max_workers=self._settings.parse_workers,
                on_progress=report,
                cancel=cancel,
            ),
        )
        parsed = {result.path: result for result in parsed_list}

        await self._stage(job_id, JobStage.BUILDING_GRAPH)
        texts = {f.path: f.content for f in files}
        full_name = f"{repo.owner}/{repo.name}"
        graph = await asyncio.to_thread(build_graph, full_name, parsed_list, texts)
        chunks, dropped = await asyncio.to_thread(
            build_chunks,
            files,
            parsed,
            graph.graph,
            max_chunks=self._settings.max_chunks,
            max_lines=self._settings.chunk_max_lines,
            overlap=self._settings.chunk_overlap_lines,
        )
        summary = summarize(files, extracted.skipped, graph)
        summary.update(chunks=len(chunks), chunks_dropped=dropped)

        findings, tool_status = [], {"ruff": "off", "bandit": "off", "codemind": "off"}
        if self._settings.run_static_checks:
            await self._stage(job_id, JobStage.CHECKING)
            check_dir = Path(tempfile.mkdtemp(dir=self._tmp))
            try:
                findings, tool_status = await asyncio.to_thread(
                    run_checks,
                    [(f.path, f.language, f.content) for f in files],
                    check_dir,
                    self._settings.check_timeout_s,
                )
            finally:
                await asyncio.to_thread(shutil.rmtree, check_dir, ignore_errors=True)
        summary["issues"] = {
            "total": len(findings),
            "by_severity": {
                s: sum(f.severity == s for f in findings) for s in ("high", "medium", "low")
            },
            "tools": tool_status,
        }

        collection = await self._embed(job_id, chunks)
        summary["vector_search"] = collection is not None
        summary["vector_error"] = None if collection else self._embeddings.error

        # Old data is replaced only here, once everything has succeeded.
        try:
            async with self._sessions.begin() as session:
                previous = await session.scalar(
                    select(Repository.vector_collection).where(Repository.id == repository_id)
                )
                await replace_files(session, repository_id, files, parsed)
                await store_chunks(session, repository_id, chunks)
                await store_issues(session, repository_id, findings)
                await asyncio.to_thread(
                    self._graphs.save, repository_id, repo.commit_sha, graph.graph
                )
                await session.execute(
                    update(Repository)
                    .where(Repository.id == repository_id)
                    .values(
                        owner=repo.owner,
                        name=repo.name,
                        commit_sha=repo.commit_sha,
                        index_version=INDEX_VERSION,
                        vector_collection=collection,
                        summary=summary,
                        analyzed_at=now(),
                    )
                )
                await session.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(stage=JobStage.DONE, progress_current=None, progress_total=None)
                )
        except BaseException:
            if collection:
                await asyncio.to_thread(self._vectors.drop, collection)
            raise
        if previous and previous != collection:
            await asyncio.to_thread(self._vectors.drop, previous)

    async def _embed(self, job_id: str, chunks: list) -> str | None:
        """Embed chunks into a new collection. None when the model is unavailable."""
        if not chunks:
            return None
        if not self._embeddings.loaded:
            await self._stage(job_id, JobStage.PREPARING_MODEL)
        embedder = await asyncio.to_thread(self._embeddings.load)
        if embedder is None:
            return None
        collection = f"c{job_id}"
        await self._stage(job_id, JobStage.EMBEDDING, total=len(chunks))
        # Similar lengths per batch waste less padding.
        order = sorted(range(len(chunks)), key=lambda i: len(chunks[i].text))

        def embed(report, cancel) -> None:
            self._vectors.create(collection, embedder.dimension)
            for start in range(0, len(order), 256):
                if cancel.is_set():
                    return
                batch = [chunks[i] for i in order[start : start + 256]]
                vectors = embedder.embed([c.text for c in batch])
                self._vectors.add(collection, [c.id for c in batch], vectors)
                report(min(start + 256, len(order)))

        try:
            await self._tracked(job_id, embed)
        except BaseException:
            await asyncio.to_thread(self._vectors.drop, collection)
            raise
        return collection

    async def _tracked(
        self,
        job_id: str,
        work: Callable[[Callable[[int], None], threading.Event], T],
    ) -> T:
        """Run blocking work in a thread, saving its progress and stopping it on cancel."""
        cancel = threading.Event()
        state = {"current": 0}

        async def save_progress() -> None:
            saved = 0
            while True:
                await asyncio.sleep(0.5)
                if state["current"] != saved:
                    saved = state["current"]
                    await self._set(job_id, progress_current=saved)

        reporter = asyncio.create_task(save_progress())
        try:
            return await asyncio.to_thread(work, lambda n: state.__setitem__("current", n), cancel)
        finally:
            cancel.set()
            reporter.cancel()

    async def analyze_directory(self, owner: str, name: str, root: Path) -> str:
        """Analyze a folder on disk without GitHub. Used by tests and evaluation."""
        repo = ResolvedRepo(owner, name, "local", "0" * 40)
        file_filter = FileFilter(max_file_bytes=self._settings.max_file_kb * 1024)

        def scan() -> ExtractionResult:
            extracted = ExtractionResult()
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                relative = path.relative_to(root).as_posix()
                reason = file_filter.check_path(relative) or file_filter.check_size(
                    path.stat().st_size
                )
                if reason is None:
                    extracted.files.append(relative)
                elif "__pycache__" not in relative:
                    extracted.skipped[reason] += 1
            return extracted

        extracted = await asyncio.to_thread(scan)
        job = await self.submit(repo, start=False)
        await self._process(job.id, job.repository_id, repo, root, extracted)
        return job.repository_id


def latest_job(repository_id: str):
    return (
        select(Job)
        .where(Job.repository_id == repository_id)
        .order_by(Job.created_at.desc(), Job.id)
        .limit(1)
    )
