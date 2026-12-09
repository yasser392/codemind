from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.github_client import GitHubClient
from app.retrieval.embeddings import EmbeddingService
from app.retrieval.vectors import VectorIndex
from app.services.graphs import GraphStore
from app.services.jobs import JobRunner


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


def get_jobs(request: Request) -> JobRunner:
    return request.app.state.jobs


def get_github(request: Request) -> GitHubClient:
    return request.app.state.github


def get_graphs(request: Request) -> GraphStore:
    return request.app.state.graphs


def get_embeddings(request: Request) -> EmbeddingService:
    return request.app.state.embeddings


def get_vectors(request: Request) -> VectorIndex:
    return request.app.state.vectors


SessionDep = Annotated[AsyncSession, Depends(get_session)]
JobsDep = Annotated[JobRunner, Depends(get_jobs)]
GitHubDep = Annotated[GitHubClient, Depends(get_github)]
GraphsDep = Annotated[GraphStore, Depends(get_graphs)]
EmbeddingsDep = Annotated[EmbeddingService, Depends(get_embeddings)]
VectorsDep = Annotated[VectorIndex, Depends(get_vectors)]
