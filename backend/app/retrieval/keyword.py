"""Keyword search with SQLite FTS5 (BM25). PostgreSQL would need another implementation."""

import math
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.chunking import Chunk
from app.retrieval.text import fold, identifier_terms

# BM25 column weights: chunk_id, repository_id, name, path, body.
_WEIGHTS = "0, 0, 10.0, 3.0, 1.0"


def _expand(value: str) -> str:
    """Original text plus split identifiers, so `round_price` also matches `round price`."""
    return f"{value}\n{' '.join(identifier_terms(value))}"


async def replace_chunks(session: AsyncSession, repository_id: str, chunks: list[Chunk]) -> None:
    await session.execute(
        text("DELETE FROM chunk_fts WHERE repository_id = :repo"), {"repo": repository_id}
    )
    rows = [
        {
            "chunk": chunk.id,
            "repo": repository_id,
            "name": _expand(chunk.symbol or ""),
            "path": _expand(chunk.path.replace("/", " ")),
            "body": _expand(chunk.text),
        }
        for chunk in chunks
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO chunk_fts (chunk_id, repository_id, name, path, body) "
                "VALUES (:chunk, :repo, :name, :path, :body)"
            ),
            rows,
        )


async def delete_chunks(session: AsyncSession, repository_id: str) -> None:
    await session.execute(
        text("DELETE FROM chunk_fts WHERE repository_id = :repo"), {"repo": repository_id}
    )


async def keyword_search(
    session: AsyncSession, repository_id: str, terms: list[str], limit: int = 20
) -> list[tuple[str, float]]:
    """Chunks containing any of the terms, best BM25 score first."""
    words = [w for w in dict.fromkeys(fold(t) for t in terms) if re.fullmatch(r"\w+", w)]
    if not words:
        return []
    query = " OR ".join(f'"{word}"' for word in words)
    rows = await session.execute(
        text(
            f"SELECT chunk_id, bm25(chunk_fts, {_WEIGHTS}) AS rank FROM chunk_fts "  # noqa: S608
            "WHERE chunk_fts MATCH :query AND repository_id = :repo ORDER BY rank LIMIT :limit"
        ),
        {"query": query, "repo": repository_id, "limit": limit},
    )
    return [(chunk_id, -float(rank)) for chunk_id, rank in rows]


async def term_rarity(
    session: AsyncSession, repository_id: str, terms: list[str]
) -> dict[str, float]:
    """Inverse document frequency of each term among the repository's chunks. Terms that
    appear nowhere get the highest weight: a question about them cannot be answered here."""
    total = await session.scalar(
        text("SELECT count(*) FROM chunk_fts WHERE repository_id = :repo"), {"repo": repository_id}
    )
    if not total:
        return {}
    rarity: dict[str, float] = {}
    for term in dict.fromkeys(fold(t) for t in terms):
        if not re.fullmatch(r"\w+", term):
            continue
        count = await session.scalar(
            text(
                "SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH :query "
                "AND repository_id = :repo"
            ),
            {"query": f'"{term}"', "repo": repository_id},
        )
        rarity[term] = math.log((total + 1) / ((count or 0) + 0.5))
    return rarity


async def terms_found(
    session: AsyncSession, repository_id: str, chunk_ids: list[str], terms: list[str]
) -> set[str]:
    """Which terms occur in the given chunks, with the same stemming as the search."""
    if not chunk_ids:
        return set()
    found = set()
    placeholders = ", ".join(f":c{i}" for i in range(len(chunk_ids)))
    ids = {f"c{i}": chunk_id for i, chunk_id in enumerate(chunk_ids)}
    for term in dict.fromkeys(fold(t) for t in terms):
        if not re.fullmatch(r"\w+", term):
            continue
        hit = await session.scalar(
            text(
                "SELECT 1 FROM chunk_fts WHERE chunk_fts MATCH :query AND repository_id = :repo "  # noqa: S608 (placeholders only)
                f"AND chunk_id IN ({placeholders}) LIMIT 1"
            ),
            {"query": f'"{term}"', "repo": repository_id, **ids},
        )
        if hit:
            found.add(term)
    return found
