from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.services.models import Base

Sessions = async_sessionmaker[AsyncSession]


def create_engine(url: str) -> AsyncEngine:
    parsed = make_url(url)
    # Parameters can hold whole source files: keep them out of error messages and logs.
    engine = create_async_engine(parsed, hide_parameters=True)
    if parsed.get_backend_name() == "sqlite":
        if parsed.database and parsed.database != ":memory:":
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)

        @event.listens_for(engine.sync_engine, "connect")
        def configure_sqlite(connection, _) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()

    return engine


FTS_TABLE = """
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
    chunk_id UNINDEXED, repository_id UNINDEXED, name, path, body,
    tokenize = "unicode61 remove_diacritics 2"
)
"""

# Increase when tables change. Stored data is rebuilt by analyzing again, so no migrations.
SCHEMA_VERSION = 8


async def prepare_database(engine: AsyncEngine) -> bool:
    """Create tables. Returns True when an outdated schema was dropped."""
    async with engine.begin() as connection:
        sqlite = engine.dialect.name == "sqlite"
        version = (await connection.execute(text("PRAGMA user_version"))).scalar() if sqlite else 0
        tables = await connection.run_sync(lambda sync: sync.dialect.get_table_names(sync))
        outdated = sqlite and bool(tables) and version != SCHEMA_VERSION
        if outdated:
            # The FTS table first: dropping it removes its shadow tables.
            for table in sorted(tables, key=lambda name: name != "chunk_fts"):
                await connection.execute(text(f'DROP TABLE IF EXISTS "{table}"'))
        await connection.run_sync(Base.metadata.create_all)
        if sqlite:
            await connection.execute(text(FTS_TABLE))
        if sqlite:
            await connection.execute(text(f"PRAGMA user_version = {SCHEMA_VERSION}"))
    return outdated
