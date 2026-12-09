"""Application settings, read from environment variables or a .env file."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    frontend_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1"]
    log_level: str = "INFO"
    max_request_kb: int = 64
    rate_limit_per_minute: int = 20  # per client, on analyze, chat, issues, docs, validate
    database_url: str | None = None
    github_token: SecretStr | None = None

    max_repo_mb: int = 500
    max_archive_mb: int = 50
    max_extracted_mb: int = 300
    max_files: int = 3000
    max_file_kb: int = 500
    job_timeout_s: float = 600
    parse_timeout_per_file_s: float = 5
    check_timeout_s: float = 120
    run_static_checks: bool = True
    parse_workers: int = min(4, os.cpu_count() or 1)
    max_concurrent_jobs: int = 2
    extra_ignore_patterns: Annotated[list[str], NoDecode] = []

    # Lets a provider URL point to this machine or local network (Ollama). Local use only.
    allow_local_providers: bool = True
    context_tokens: int = 6000
    answer_max_tokens: int = 1500

    embedding_backend: Literal["fastembed", "fake"] = "fastembed"
    embedding_model: str = "minishlab/potion-multilingual-128M"
    model_cache_dir: Path | None = None  # default: DATA_DIR/models
    qdrant_url: str | None = None  # a Qdrant server instead of the embedded store
    max_chunks: int = 20000
    chunk_max_lines: int = 60
    chunk_overlap_lines: int = 10

    @field_validator("allowed_hosts", "frontend_origins", "extra_ignore_patterns", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
        return value

    @field_validator("data_dir")
    @classmethod
    def absolute_data_dir(cls, value: Path) -> Path:
        # Relative paths are relative to the project, not to the current directory.
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite+aiosqlite:///{self.data_dir / 'codemind.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
