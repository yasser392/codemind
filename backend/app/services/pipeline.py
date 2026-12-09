"""Turns an extracted folder into stored data."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.checks.base import Finding
from app.graph import queries
from app.graph.builder import GraphResult, summarize_graph
from app.ingestion.filters import language_for
from app.parsing.base import ParsedFile
from app.retrieval.chunking import Chunk, chunk_file
from app.retrieval.keyword import replace_chunks
from app.services.models import ChunkRow, IssueRow, SourceFile

# Increase when stored data changes, so that repositories are analyzed again.
INDEX_VERSION = 4


@dataclass(frozen=True)
class LoadedFile:
    path: str
    language: str
    content: str

    @property
    def line_count(self) -> int:
        return self.content.count("\n") + bool(self.content and not self.content.endswith("\n"))


def load_files(root: Path, paths: list[str]) -> list[LoadedFile]:
    files = []
    for path in paths:
        text = (root / path).read_bytes().decode("utf-8-sig", errors="replace")
        # One newline style, so that line numbers agree everywhere.
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        files.append(LoadedFile(path, language_for(path) or "text", text))
    return files


def node_summary(graph: nx.MultiDiGraph, node: str, score: int) -> dict[str, Any]:
    data = graph.nodes[node]
    return {
        "id": node,
        "label": data["label"],
        "type": data["type"],
        "path": data.get("path"),
        "score": score,
    }


def summarize(
    files: list[LoadedFile], skipped: dict[str, int], graph: GraphResult
) -> dict[str, Any]:
    central = queries.central_nodes(graph.graph, 8)
    return {
        "files": len(files),
        "lines": sum(file.line_count for file in files),
        "languages": dict(sorted(Counter(file.language for file in files).items())),
        "skipped": {str(reason): count for reason, count in sorted(skipped.items())},
        **summarize_graph(graph),
        "central": [node_summary(graph.graph, node, score) for node, score in central],
    }


async def replace_files(
    session: AsyncSession,
    repository_id: str,
    files: list[LoadedFile],
    parsed: dict[str, ParsedFile],
) -> None:
    await session.execute(delete(SourceFile).where(SourceFile.repository_id == repository_id))
    rows = []
    for file in files:
        result = parsed.get(file.path)
        rows.append(
            {
                "repository_id": repository_id,
                "path": file.path,
                "language": file.language,
                "line_count": file.line_count,
                "symbol_count": len(result.symbols) if result else 0,
                "parse_error": result.error if result else None,
                "content": file.content,
            }
        )
    if rows:
        await session.execute(insert(SourceFile), rows)


def build_chunks(
    files: list[LoadedFile],
    parsed: dict[str, ParsedFile],
    graph: nx.MultiDiGraph,
    *,
    max_chunks: int,
    max_lines: int,
    overlap: int,
) -> tuple[list[Chunk], int]:
    """Chunks for all files. Over the cap, the most connected files are kept first."""
    chunks: list[Chunk] = []
    for file in files:
        result = parsed.get(file.path) or ParsedFile(file.path, file.language)
        chunks += chunk_file(file.path, file.content, result, max_lines=max_lines, overlap=overlap)
    if len(chunks) <= max_chunks:
        return chunks, 0
    rank = {
        file.path: queries.file_score(graph, f"file:{file.path}")
        if f"file:{file.path}" in graph
        else 0
        for file in files
    }
    kept = sorted(chunks, key=lambda c: (-rank.get(c.path, 0), c.path, c.start_line))[:max_chunks]
    return sorted(kept, key=lambda c: (c.path, c.start_line)), len(chunks) - max_chunks


async def store_chunks(session: AsyncSession, repository_id: str, chunks: list[Chunk]) -> None:
    await session.execute(delete(ChunkRow).where(ChunkRow.repository_id == repository_id))
    rows = [
        {
            "id": c.id,
            "repository_id": repository_id,
            "path": c.path,
            "language": c.language,
            "symbol": c.symbol,
            "symbol_type": c.symbol_type,
            "start_line": c.start_line,
            "end_line": c.end_line,
            "graph_node_id": c.graph_node_id,
            "imports": c.imports,
            "text": c.text,
        }
        for c in chunks
    ]
    for start in range(0, len(rows), 2000):
        await session.execute(insert(ChunkRow), rows[start : start + 2000])
    await replace_chunks(session, repository_id, chunks)


async def store_issues(session: AsyncSession, repository_id: str, findings: list[Finding]) -> None:
    await session.execute(delete(IssueRow).where(IssueRow.repository_id == repository_id))
    rows = [
        {
            "repository_id": repository_id,
            "tool": f.tool,
            "rule": f.rule,
            "severity": f.severity,
            "label": f.label,
            "message": f.message[:1000],
            "path": f.path,
            "line": f.line,
            "end_line": f.end_line,
        }
        for f in findings
    ]
    if rows:
        await session.execute(insert(IssueRow), rows)
