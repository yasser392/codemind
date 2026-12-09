from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # The fake embedder keeps tests offline and fast.
    # Static checks (ruff, bandit) are slow to start; tests that need them turn them on.
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        embedding_backend="fake",
        run_static_checks=False,
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://localhost:8000") as client:
        yield client
