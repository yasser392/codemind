from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return uuid4().hex


def now() -> datetime:
    return datetime.now(UTC)


class JobStage(StrEnum):
    QUEUED = "queued"
    FETCHING = "fetching"
    EXTRACTING = "extracting"
    PARSING = "parsing"
    BUILDING_GRAPH = "building_graph"
    CHECKING = "checking"
    PREPARING_MODEL = "preparing_model"
    EMBEDDING = "embedding"
    DONE = "done"
    FAILED = "failed"

    @property
    def finished(self) -> bool:
        return self in (JobStage.DONE, JobStage.FAILED)


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite drops the timezone, so put it back when reading."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: object) -> datetime | None:
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UtcDateTime, dict[str, Any]: JSON}


class Repository(Base):
    """One branch or tag of a repository. commit_sha is set once an analysis succeeds."""

    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    key: Mapped[str] = mapped_column(String(400), unique=True)  # lowercase owner/name@ref
    owner: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    ref: Mapped[str] = mapped_column(String(200))
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    index_version: Mapped[int] = mapped_column(default=0)
    vector_collection: Mapped[str | None] = mapped_column(String(100))
    summary: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(default=now)
    analyzed_at: Mapped[datetime | None]


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    stage: Mapped[JobStage] = mapped_column(String(32), default=JobStage.QUEUED)
    progress_current: Mapped[int | None]
    progress_total: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class SourceFile(Base):
    """Text of an indexed file, kept because the extracted copy is deleted."""

    __tablename__ = "files"
    __table_args__ = (UniqueConstraint("repository_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    path: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(32))
    line_count: Mapped[int]
    symbol_count: Mapped[int] = mapped_column(default=0)
    parse_error: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)


class ChunkRow(Base):
    """A search chunk. Its text is also in the chunk_fts table for keyword search."""

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), primary_key=True)
    path: Mapped[str] = mapped_column(Text, index=True)
    language: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str | None] = mapped_column(Text)
    symbol_type: Mapped[str] = mapped_column(String(16))
    start_line: Mapped[int]
    end_line: Mapped[int]
    graph_node_id: Mapped[str | None] = mapped_column(Text, index=True)
    imports: Mapped[list[str]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text)


class ChatTurn(Base):
    """One question and its verified answer. Keys and prompts are not stored."""

    __tablename__ = "chat_turns"

    id: Mapped[int] = mapped_column(primary_key=True)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(32))
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)


class IssueRow(Base):
    """A static-analysis finding. Tools read the code; they never run it."""

    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), index=True)
    tool: Mapped[str] = mapped_column(String(32))
    rule: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(8))
    label: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    path: Mapped[str] = mapped_column(Text)
    line: Mapped[int]
    end_line: Mapped[int | None]
