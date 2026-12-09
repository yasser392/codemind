"""Collects and packs the sources an answer may use."""

from collections import Counter
from dataclasses import dataclass, field

import networkx as nx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.citations import Source
from app.agents.prompts import NO_FINDINGS
from app.graph import queries
from app.retrieval.search import Hit, HybridSearcher, find_symbols
from app.services.models import ChunkRow, IssueRow, SourceFile

MAX_SOURCE_CHARS = 4000
CHARS_PER_TOKEN = 3.5


@dataclass
class Gathered:
    evidence: bool
    sources: list[Source] = field(default_factory=list)
    closest_files: list[str] = field(default_factory=list)
    repository_map: str | None = None  # extra text given with the sources
    map_title: str = "Repository map (derived from the code graph)"
    empty_answer: dict[str, str] | None = None  # replaces the no-evidence message


def pack(
    candidates: list[tuple[str, int, int, str, str | None]], budget_tokens: int
) -> list[Source]:
    """Number sources S1, S2... in rank order until the token budget is spent."""
    sources: list[Source] = []
    remaining = budget_tokens * CHARS_PER_TOKEN
    for path, start, end, content, symbol in candidates:
        text = content[:MAX_SOURCE_CHARS]
        if len(text) > remaining and sources:
            break
        remaining -= len(text) + 80
        sources.append(Source(f"S{len(sources) + 1}", path, start, end, text, symbol))
    return sources


def _from_hits(hits: list[Hit]) -> list[tuple[str, int, int, str, str | None]]:
    return [
        (h.chunk.path, h.chunk.start_line, h.chunk.end_line, h.content, h.chunk.symbol)
        for h in hits
    ]


async def explain_context(searcher: HybridSearcher, query: str, budget_tokens: int) -> Gathered:
    outcome = await searcher.search(query, limit=12)
    if not outcome.evidence:
        return Gathered(False, closest_files=outcome.closest_files)
    return Gathered(True, pack(_from_hits(outcome.hits), budget_tokens), outcome.closest_files)


def repository_map(graph: nx.MultiDiGraph, files: list[tuple[str, str]]) -> str:
    """A short text map: folders, most used components, main file dependencies."""
    folders: Counter[str] = Counter()
    for path, _ in files:
        parts = path.split("/")
        folders[
            "/".join(parts[:2]) + "/"
            if len(parts) > 2
            else (parts[0] + "/" if len(parts) > 1 else "(root)")
        ] += 1
    languages = Counter(language for _, language in files)
    lines = ["Folders (files):"]
    lines += [f"- {folder} ({count})" for folder, count in folders.most_common(20)]
    lines.append("Languages: " + ", ".join(f"{lang} ({n})" for lang, n in languages.most_common()))
    central = queries.central_nodes(graph, 10)
    if central:
        lines.append("Most used components (uses):")
        lines += [
            f"- {graph.nodes[n]['label']} in {graph.nodes[n].get('path')} ({score})"
            for n, score in central
        ]
    edges = sorted(
        {(s, t) for s, t, k in graph.edges(data="type") if k == "DEPENDS_ON"},
        key=lambda edge: -queries.file_score(graph, edge[1]),
    )[:20]
    if edges:
        lines.append("Main file dependencies:")
        lines += [f"- {s.removeprefix('file:')} -> {t.removeprefix('file:')}" for s, t in edges]
    return "\n".join(lines)


async def architecture_context(
    session: AsyncSession,
    repository_id: str,
    graph: nx.MultiDiGraph,
    searcher: HybridSearcher,
    query: str,
    budget_tokens: int,
) -> Gathered:
    files = list(
        await session.execute(
            select(SourceFile.path, SourceFile.language).where(
                SourceFile.repository_id == repository_id
            )
        )
    )
    if not files:
        return Gathered(False)
    central_ids = [node for node, _ in queries.central_nodes(graph, 5)]
    rows = list(
        await session.scalars(
            select(ChunkRow).where(
                ChunkRow.repository_id == repository_id,
                (ChunkRow.graph_node_id.in_(central_ids))
                | ((ChunkRow.symbol_type == "doc") & ChunkRow.path.ilike("%readme%")),
            )
        )
    )
    contents = dict(
        list(
            await session.execute(
                select(SourceFile.path, SourceFile.content).where(
                    SourceFile.repository_id == repository_id,
                    SourceFile.path.in_({row.path for row in rows}),
                )
            )
        )
    )
    readme = sorted(
        (r for r in rows if r.symbol_type == "doc"), key=lambda r: (r.path.count("/"), r.start_line)
    )[:2]
    central = sorted(
        (r for r in rows if r.graph_node_id in central_ids),
        key=lambda r: central_ids.index(r.graph_node_id),
    )
    candidates = []
    for row in [*readme, *central]:
        lines = contents.get(row.path, "").split("\n")
        candidates.append(
            (
                row.path,
                row.start_line,
                row.end_line,
                "\n".join(lines[row.start_line - 1 : row.end_line]),
                row.symbol,
            )
        )
    outcome = await searcher.search(query, limit=6)
    seen = {(c[0], c[1]) for c in candidates}
    candidates += [c for c in _from_hits(outcome.hits) if (c[0], c[1]) not in seen]
    sources = pack(candidates, budget_tokens)
    return Gathered(True, sources, outcome.closest_files, repository_map(graph, files))


async def _file_lines(
    session: AsyncSession, repository_id: str, paths: set[str]
) -> dict[str, list[str]]:
    rows = await session.execute(
        select(SourceFile.path, SourceFile.content).where(
            SourceFile.repository_id == repository_id, SourceFile.path.in_(paths)
        )
    )
    return {path: content.split("\n") for path, content in rows}


LABELS = {"tool_confirmed": "Tool-confirmed", "potential": "Potential"}


async def issues_context(session: AsyncSession, repository_id: str, budget_tokens: int) -> Gathered:
    """The most severe findings, each with a few lines of code as its source."""
    findings = list(
        await session.scalars(
            select(IssueRow)
            .where(IssueRow.repository_id == repository_id)
            .order_by(IssueRow.id)
            .limit(15)
        )
    )
    if not findings:
        return Gathered(False, empty_answer=NO_FINDINGS)
    lines = await _file_lines(session, repository_id, {f.path for f in findings})
    candidates = []
    for finding in findings:
        text = lines.get(finding.path, [])
        start = max(1, finding.line - 3)
        end = min(len(text), (finding.end_line or finding.line) + 3)
        candidates.append((finding.path, start, end, "\n".join(text[start - 1 : end]), None))
    sources = pack(candidates, budget_tokens)
    listing = [
        f"- [{source.id}] {LABELS[f.label]}, {f.severity}, {f.tool} {f.rule}: {f.message} "
        f"({f.path}:{f.line})"
        for f, source in zip(findings, sources, strict=False)
    ]
    return Gathered(
        True, sources, repository_map="\n".join(listing), map_title="Static analysis findings"
    )


async def impact_context(
    session: AsyncSession,
    repository_id: str,
    graph: nx.MultiDiGraph,
    searcher: HybridSearcher,
    question: str,
    budget_tokens: int,
) -> Gathered:
    """What uses the named symbol or file, directly and one step further."""
    matched, words, _ = find_symbols(graph, question)
    targets = [n for n in [*matched, *words] if n.startswith(("sym:", "file:"))]
    if not targets:
        return await explain_context(searcher, question, budget_tokens)
    target = targets[0]
    label = graph.nodes[target]["label"]

    def where(node: str) -> str:
        data = graph.nodes[node]
        line = data.get("start_line")
        return f"{data['label']} ({data.get('path')}{f':{line}' if line else ''})"

    callers = queries.callers(graph, target)
    indirect = sorted(
        {c for caller in callers for c in queries.callers(graph, caller)} - set(callers) - {target}
    )
    importers = queries.dependents(graph, target)
    summary = [f"Impact of changing {label}:"]
    summary.append("- Called by: " + (", ".join(where(c) for c in callers) or "no linked callers"))
    summary.append(
        "- Imported by files: " + (", ".join(i.removeprefix("file:") for i in importers) or "none")
    )
    if indirect:
        summary.append(
            "- Called indirectly (two steps) by: " + ", ".join(where(c) for c in indirect[:15])
        )
    nodes = [target, *callers, *indirect[:5]]
    rows = list(
        await session.scalars(
            select(ChunkRow).where(
                ChunkRow.repository_id == repository_id, ChunkRow.graph_node_id.in_(nodes)
            )
        )
    )
    rows.sort(key=lambda r: (nodes.index(r.graph_node_id), r.start_line))
    lines = await _file_lines(session, repository_id, {r.path for r in rows})
    candidates = [
        (
            r.path,
            r.start_line,
            r.end_line,
            "\n".join(lines.get(r.path, [])[r.start_line - 1 : r.end_line]),
            r.symbol,
        )
        for r in rows
    ]
    return Gathered(
        True,
        pack(candidates, budget_tokens),
        repository_map="\n".join(summary),
        map_title="Impact summary",
    )


async def module_context(
    session: AsyncSession, repository_id: str, graph: nx.MultiDiGraph, path: str, budget_tokens: int
) -> Gathered:
    rows = list(
        await session.scalars(
            select(ChunkRow)
            .where(ChunkRow.repository_id == repository_id, ChunkRow.path == path)
            .order_by(ChunkRow.start_line)
        )
    )
    lines = (await _file_lines(session, repository_id, {path})).get(path, [])
    candidates = [
        (
            r.path,
            r.start_line,
            r.end_line,
            "\n".join(lines[r.start_line - 1 : r.end_line]),
            r.symbol,
        )
        for r in rows
    ]
    node = f"file:{path}"
    notes = [f"Module {path}"]
    if node in graph:
        notes.append(
            "Depends on: "
            + (
                ", ".join(n.split(":", 1)[1] for n in queries.dependencies(graph, node))
                or "nothing found"
            )
        )
        notes.append(
            "Used by: "
            + (
                ", ".join(n.removeprefix("file:") for n in queries.dependents(graph, node))
                or "no file found"
            )
        )
    return Gathered(
        bool(candidates),
        pack(candidates, budget_tokens),
        repository_map="\n".join(notes),
        map_title="Module facts",
    )
