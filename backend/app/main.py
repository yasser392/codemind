import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import __version__
from app.api import chat, code, health, insights, repositories, search
from app.config import Settings, get_settings
from app.errors import UnexpectedErrorMiddleware, register_error_handlers
from app.ingestion.github_client import GitHubClient
from app.logging_config import configure_logging
from app.retrieval.embeddings import EmbeddingService
from app.retrieval.vectors import VectorIndex
from app.security import HardeningMiddleware, LocalBoundaryMiddleware
from app.services.database import create_engine, prepare_database
from app.services.graphs import GraphStore
from app.services.jobs import MB, JobRunner


def create_app(
    settings: Settings | None = None,
    *,
    github_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.resolved_database_url)
        if await prepare_database(engine):
            # Saved graphs and vectors belong to the dropped tables.
            shutil.rmtree(settings.data_dir / "graphs", ignore_errors=True)
            shutil.rmtree(settings.data_dir / "qdrant", ignore_errors=True)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        token = settings.github_token
        app.state.github = GitHubClient(
            token=token.get_secret_value() if token else None,
            max_repo_mb=settings.max_repo_mb,
            max_archive_bytes=settings.max_archive_mb * MB,
            transport=github_transport,
        )
        app.state.graphs = GraphStore(settings.data_dir / "graphs")
        app.state.embeddings = EmbeddingService(
            settings.embedding_backend,
            settings.embedding_model,
            settings.model_cache_dir or settings.data_dir / "models",
        )
        app.state.vectors = VectorIndex(settings.data_dir / "qdrant", settings.qdrant_url)
        app.state.jobs = JobRunner(
            settings,
            app.state.sessions,
            app.state.github,
            app.state.graphs,
            app.state.embeddings,
            app.state.vectors,
        )
        await app.state.jobs.start()
        try:
            yield
        finally:
            await app.state.jobs.stop()
            await app.state.github.close()
            app.state.vectors.close()
            await engine.dispose()

    app = FastAPI(title="CodeMind AI", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    register_error_handlers(app)
    # Middleware added later runs earlier. Order of a request:
    # LocalBoundary -> CORS -> Hardening -> UnexpectedError -> routes.
    # CORS sits outside the layers that answer on their own (429, 413, 500), so the
    # browser can read those answers instead of reporting the backend as unreachable.
    app.add_middleware(UnexpectedErrorMiddleware)
    app.add_middleware(
        HardeningMiddleware,
        max_body_bytes=settings.max_request_kb * 1024,
        per_minute=settings.rate_limit_per_minute,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=[
            "Content-Type",
            "X-LLM-Provider",
            "X-LLM-Key",
            "X-LLM-Model",
            "X-LLM-Base-URL",
        ],
    )
    # Added last, so it runs first.
    app.add_middleware(
        LocalBoundaryMiddleware,
        allowed_hosts=settings.allowed_hosts,
        frontend_origins=settings.frontend_origins,
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(repositories.router, prefix="/api")
    app.include_router(code.router, prefix="/api")
    app.include_router(search.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(insights.router, prefix="/api")
    return app


app = create_app()
