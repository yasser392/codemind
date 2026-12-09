from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import GitHubDep, JobsDep, SessionDep
from app.errors import AppError, ErrorBody, ErrorResponse
from app.ingestion.github_url import parse_github_url
from app.services.jobs import latest_job
from app.services.models import Job, JobStage, Repository

router = APIRouter(tags=["repositories"])
NOT_FOUND = {404: {"model": ErrorResponse}}


class AnalyzeRequest(BaseModel):
    url: str = Field(max_length=500, examples=["https://github.com/pallets/itsdangerous"])
    ref: str | None = Field(default=None, max_length=200, description="Branch, tag or commit")


class AnalyzeResponse(BaseModel):
    repository_id: str
    job_id: str


class CallCounts(BaseModel):
    resolved: int
    external: int
    unresolved: int


class CentralNode(BaseModel):
    id: str
    label: str
    type: str
    path: str | None
    score: int


class RepositorySummary(BaseModel):
    files: int
    lines: int
    languages: dict[str, int]
    skipped: dict[str, int]
    symbols: int = 0
    classes: int = 0
    functions: int = 0
    packages: int = 0
    calls: CallCounts | None = None
    parse_errors: int = 0
    central: list[CentralNode] = []
    chunks: int = 0
    chunks_dropped: int = 0
    vector_search: bool = False
    vector_error: str | None = None
    issues: dict[str, Any] | None = None


class RepositoryResponse(BaseModel):
    id: str
    owner: str
    name: str
    ref: str
    commit_sha: str | None
    status: Literal["analyzing", "ready", "failed"]
    latest_job_id: str | None
    summary: RepositorySummary | None
    analyzed_at: datetime | None


class JobResponse(BaseModel):
    id: str
    repository_id: str
    stage: JobStage
    progress_current: int | None
    progress_total: int | None
    error: ErrorBody | None


async def load_repository(session: AsyncSession, repository_id: str) -> Repository:
    repository = await session.get(Repository, repository_id)
    if repository is None:
        raise AppError("repository_unknown", "This repository has not been analyzed.", 404)
    return repository


async def to_response(session: AsyncSession, repository: Repository) -> RepositoryResponse:
    job = await session.scalar(latest_job(repository.id))
    if repository.commit_sha:
        state = "ready"
    else:
        state = "failed" if job is None or job.stage == JobStage.FAILED else "analyzing"
    return RepositoryResponse(
        id=repository.id,
        owner=repository.owner,
        name=repository.name,
        ref=repository.ref,
        commit_sha=repository.commit_sha,
        status=state,
        latest_job_id=job.id if job else None,
        summary=RepositorySummary(**repository.summary) if repository.summary else None,
        analyzed_at=repository.analyzed_at,
    )


@router.post("/repositories/analyze", status_code=status.HTTP_202_ACCEPTED)
async def analyze(body: AnalyzeRequest, github: GitHubDep, jobs: JobsDep) -> AnalyzeResponse:
    """Start an analysis. The same commit is not analyzed twice."""
    resolved = await github.resolve(parse_github_url(body.url, body.ref))
    job = await jobs.submit(resolved)
    return AnalyzeResponse(repository_id=job.repository_id, job_id=job.id)


@router.get("/repositories")
async def list_repositories(session: SessionDep) -> list[RepositoryResponse]:
    rows = await session.scalars(select(Repository).order_by(Repository.created_at.desc()))
    return [await to_response(session, repository) for repository in rows.all()]


@router.get("/repositories/{repository_id}", responses=NOT_FOUND)
async def get_repository(repository_id: str, session: SessionDep) -> RepositoryResponse:
    return await to_response(session, await load_repository(session, repository_id))


@router.get("/jobs/{job_id}", responses=NOT_FOUND)
async def get_job(job_id: str, session: SessionDep) -> JobResponse:
    job = await session.get(Job, job_id)
    if job is None:
        raise AppError("job_not_found", "This analysis job does not exist.", 404)
    error = (
        ErrorBody(code=job.error_code, message=job.error_message or "") if job.error_code else None
    )
    return JobResponse(
        id=job.id,
        repository_id=job.repository_id,
        stage=JobStage(job.stage),
        progress_current=job.progress_current,
        progress_total=job.progress_total,
        error=error,
    )
