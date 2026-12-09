import asyncio
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import delete

from app.api.code import _graph
from app.api.dependencies import EmbeddingsDep, GraphsDep, JobsDep, SessionDep, VectorsDep
from app.api.repositories import NOT_FOUND, load_repository
from app.errors import AppError
from app.retrieval.keyword import delete_chunks
from app.retrieval.search import HybridSearcher
from app.services.models import ChatTurn, ChunkRow, IssueRow, Job, Repository, SourceFile

router = APIRouter(tags=["search"])


class SearchHit(BaseModel):
    chunk_id: str
    path: str
    start_line: int
    end_line: int
    symbol: str | None
    symbol_type: str
    language: str
    score: float
    sources: list[str]
    content: str


class SearchSignals(BaseModel):
    """The raw signals behind the evidence decision, for transparency and calibration."""

    top_cosine: float | None
    keyword_coverage: float


class SearchResponse(BaseModel):
    query: str
    evidence: bool
    reason: str
    identifiers: list[str]
    results: list[SearchHit]
    closest_files: list[str]
    vector_search: bool
    signals: SearchSignals


@router.get("/repositories/{repository_id}/search", responses=NOT_FOUND)
async def search(
    repository_id: str,
    session: SessionDep,
    graphs: GraphsDep,
    vectors: VectorsDep,
    embeddings: EmbeddingsDep,
    q: Annotated[str, Query(min_length=1, max_length=1000)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SearchResponse:
    """Hybrid search. Works without any LLM key."""
    graph = await _graph(session, graphs, repository_id)
    repository = await load_repository(session, repository_id)
    embedder = await asyncio.to_thread(embeddings.load) if repository.vector_collection else None
    searcher = HybridSearcher(
        session, repository_id, graph, vectors, embedder, repository.vector_collection
    )
    outcome = await searcher.search(q, limit)
    return SearchResponse(
        query=q,
        evidence=outcome.evidence,
        reason=outcome.reason,
        identifiers=outcome.identifiers,
        results=[
            SearchHit(
                chunk_id=hit.chunk.id,
                path=hit.chunk.path,
                start_line=hit.chunk.start_line,
                end_line=hit.chunk.end_line,
                symbol=hit.chunk.symbol,
                symbol_type=hit.chunk.symbol_type,
                language=hit.chunk.language,
                score=hit.score,
                sources=hit.sources,
                content=hit.content,
            )
            for hit in outcome.hits
        ],
        closest_files=outcome.closest_files,
        vector_search=outcome.vector_search,
        signals=SearchSignals(
            top_cosine=outcome.top_cosine, keyword_coverage=outcome.keyword_coverage
        ),
    )


@router.delete(
    "/repositories/{repository_id}", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND
)
async def delete_repository(
    repository_id: str,
    session: SessionDep,
    graphs: GraphsDep,
    vectors: VectorsDep,
    jobs: JobsDep,
) -> Response:
    """Delete everything stored for a repository."""
    repository = await load_repository(session, repository_id)
    if await jobs.is_running(repository_id):
        raise AppError("analysis_running", "Wait for the running analysis to finish.", 409)
    collection = repository.vector_collection
    for model in (ChunkRow, SourceFile, Job, ChatTurn, IssueRow):
        await session.execute(delete(model).where(model.repository_id == repository_id))
    await delete_chunks(session, repository_id)
    await session.execute(delete(Repository).where(Repository.id == repository_id))
    await session.commit()
    graphs.delete(repository_id)
    if collection:
        await asyncio.to_thread(vectors.drop, collection)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
