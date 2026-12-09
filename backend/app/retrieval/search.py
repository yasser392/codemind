"""Hybrid retrieval: named symbols, vectors, keywords and graph neighbors, fused by rank."""

import asyncio
import difflib
from dataclasses import dataclass, field

import networkx as nx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph import queries
from app.retrieval.embeddings import Embedder
from app.retrieval.keyword import keyword_search, term_rarity, terms_found
from app.retrieval.text import (
    STOPWORDS,
    code_tokens,
    expand_terms,
    fold,
    identifier_terms,
    is_code_like,
    is_test_path,
    query_terms,
)
from app.retrieval.vectors import VectorIndex
from app.services.models import ChunkRow, SourceFile

_RRF_K = 60
# Without vectors, keywords alone must cover most of the question.
KEYWORD_ONLY_COVERAGE = 0.75
_WEIGHTS = {"symbol": 1.0, "word": 0.5, "vector": 1.0, "keyword": 1.0, "graph": 0.5}
_DIRECT_BONUS = 1.0  # symbols named in code form always rank first
_TEST_FACTOR = 0.5  # tests rank lower unless the question is about tests
_TEST_WORDS = {"test", "tests", "spec", "specs", "testing"}
_SYMBOL_TYPES = {"Class", "Function", "Method"}


@dataclass
class Hit:
    chunk: ChunkRow
    score: float = 0.0
    sources: list[str] = field(default_factory=list)
    content: str = ""


@dataclass
class SearchOutcome:
    hits: list[Hit]
    evidence: bool
    reason: str
    identifiers: list[str]
    closest_files: list[str]
    vector_search: bool
    top_cosine: float | None = None
    keyword_coverage: float = 0.0


def _symbol_index(graph: nx.MultiDiGraph) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Lowercase qualified names and short names, each to their graph nodes."""
    qualified: dict[str, list[str]] = {}
    short: dict[str, list[str]] = {}
    for node, data in graph.nodes(data=True):
        kind = data.get("type")
        if kind in _SYMBOL_TYPES:
            label = data["label"].split("#")[0]
            qualified.setdefault(label.lower(), []).append(node)
            short.setdefault(label.rsplit(".", 1)[-1].lower(), []).append(node)
        elif kind == "File":
            short.setdefault(data["label"].lower(), []).append(node)
    return qualified, short


def find_symbols(graph: nx.MultiDiGraph, question: str) -> tuple[list[str], list[str], list[str]]:
    """Graph nodes named in the question in code form (`load_data`, `Ky.create`), nodes whose
    name is a plain word of the question (`delay`), and the tokens that named them."""
    qualified, short = _symbol_index(graph)
    matched: dict[str, None] = {}
    words: dict[str, None] = {}
    named: list[str] = []
    for token in code_tokens(question.replace("`", " ")):
        key = token.lower()
        code_like = is_code_like(token)
        if not code_like and (len(key) < 4 or key in STOPWORDS):
            continue
        nodes = qualified.get(key) or short.get(key)
        if nodes is None and "." in key:
            nodes = short.get(key)  # file names such as pricing.py
        if nodes is None and code_like:
            close = difflib.get_close_matches(key, list(short), n=1, cutoff=0.85)
            nodes = short.get(close[0]) if close else None
        if nodes:
            named.append(token)
            target = matched if code_like or len(question.split()) == 1 else words
            for node in nodes:
                target.setdefault(node, None)
    return list(matched), [n for n in words if n not in matched], named


def _rrf(ranked: list[str], weight: float, scores: dict[str, float]) -> None:
    for rank, chunk_id in enumerate(ranked, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (_RRF_K + rank)


def _overlaps(a: ChunkRow, b: ChunkRow) -> bool:
    return a.path == b.path and a.start_line <= b.end_line and b.start_line <= a.end_line


class HybridSearcher:
    def __init__(
        self,
        session: AsyncSession,
        repository_id: str,
        graph: nx.MultiDiGraph,
        vectors: VectorIndex,
        embedder: Embedder | None,
        collection: str | None,
    ) -> None:
        self.session = session
        self.repository_id = repository_id
        self.graph = graph
        self.vectors = vectors
        self.embedder = embedder
        self.collection = collection

    async def _chunks_for_nodes(self, nodes: list[str]) -> list[str]:
        """Chunk ids for graph nodes, in node order. Nested symbols map to their parent."""
        if not nodes:
            return []
        candidates: dict[str, list[str]] = {}
        for node in nodes:
            names = [node]
            if node.startswith("sym:"):
                path, qualname = node.split("::", 1)
                parts = qualname.split(".")
                names += [f"{path}::{'.'.join(parts[:i])}" for i in range(len(parts) - 1, 0, -1)]
            candidates[node] = names
        wanted = {n for names in candidates.values() for n in names}
        files = [n.removeprefix("file:") for n in nodes if n.startswith("file:")]
        rows = await self.session.execute(
            select(ChunkRow.id, ChunkRow.graph_node_id, ChunkRow.path, ChunkRow.start_line).where(
                ChunkRow.repository_id == self.repository_id,
                (ChunkRow.graph_node_id.in_(wanted)) | (ChunkRow.path.in_(files)),
            )
        )
        by_node: dict[str, list[tuple[int, str]]] = {}
        for chunk_id, node_id, path, start in rows:
            by_node.setdefault(node_id or f"file:{path}", []).append((start, chunk_id))
            if node_id:
                by_node.setdefault(f"file:{path}", []).append((start, chunk_id))
        ordered: dict[str, None] = {}
        for node in nodes:
            for name in candidates[node]:
                if name in by_node:
                    for _, chunk_id in sorted(by_node[name])[
                        : 5 if node.startswith("file:") else 3
                    ]:
                        ordered.setdefault(chunk_id, None)
                    break
        return list(ordered)

    def _neighbors(self, nodes: list[str]) -> list[str]:
        found: dict[str, None] = {}
        for node in nodes:
            if not node.startswith("sym:"):
                continue
            related = queries.callers(self.graph, node) + queries.callees(self.graph, node)
            related += [t for _, t, k in self.graph.out_edges(node, data="type") if k == "INHERITS"]
            related += [
                s
                for s, _, k in self.graph.in_edges(node, data="type")
                if k == "DEFINES" and s.startswith("sym:")
            ]
            for other in related:
                if other not in nodes and other.startswith("sym:"):
                    found.setdefault(other, None)
        return list(found)[:20]

    async def search(self, question: str, limit: int = 10) -> SearchOutcome:
        matched, word_matches, named = find_symbols(self.graph, question)
        terms = query_terms(question)
        keyword_terms = expand_terms(
            list(dict.fromkeys([*terms, *identifier_terms(" ".join(named))]))
        )

        symbol_ids = await self._chunks_for_nodes(matched)
        word_ids = await self._chunks_for_nodes(word_matches)
        graph_ids = await self._chunks_for_nodes(self._neighbors(matched))
        keyword_hits = await keyword_search(self.session, self.repository_id, keyword_terms)
        vector_hits: list[tuple[str, float]] = []
        if self.embedder is not None and self.collection:
            vector = await asyncio.to_thread(self.embedder.embed_query, question)
            vector_hits = await asyncio.to_thread(self.vectors.search, self.collection, vector, 20)

        scores: dict[str, float] = {}
        sources: dict[str, list[str]] = {}
        for name, ranked in (
            ("symbol", symbol_ids),
            ("word", word_ids),
            ("vector", [i for i, _ in vector_hits]),
            ("keyword", [i for i, _ in keyword_hits]),
            ("graph", graph_ids),
        ):
            _rrf(ranked, _WEIGHTS[name], scores)
            for chunk_id in ranked:
                sources.setdefault(chunk_id, []).append(name)
        for rank, chunk_id in enumerate(symbol_ids):
            scores[chunk_id] += _DIRECT_BONUS - rank * 1e-3

        rows = {
            row.id: row
            for row in await self.session.scalars(
                select(ChunkRow).where(
                    ChunkRow.repository_id == self.repository_id, ChunkRow.id.in_(list(scores))
                )
            )
        }
        if not _TEST_WORDS & {fold(t) for t in terms}:
            for chunk_id, row in rows.items():
                if is_test_path(row.path):
                    scores[chunk_id] *= _TEST_FACTOR
        ordered = sorted((i for i in scores if i in rows), key=lambda i: -scores[i])

        # Evidence is decided on raw signals, never on fused scores.
        top_cosine = max((s for _, s in vector_hits), default=None)
        coverage = await self._coverage(terms, [i for i, _ in keyword_hits[:3]])
        thresholds = self.embedder.thresholds if self.embedder else None
        if matched:
            evidence, reason = True, "named_symbol"
        elif thresholds and top_cosine is not None and top_cosine >= thresholds.strong_cosine:
            evidence, reason = True, "similar_code"
        elif (
            thresholds
            and top_cosine is not None
            and top_cosine >= thresholds.cosine_with_keywords
            and coverage >= thresholds.coverage
        ):
            evidence, reason = True, "similar_code_and_keywords"
        elif coverage >= KEYWORD_ONLY_COVERAGE:
            evidence, reason = True, "keywords"
        else:
            evidence, reason = False, "no_match"

        closest = list(dict.fromkeys(rows[i].path for i in ordered))[:3]
        if not closest:
            closest = [
                self.graph.nodes[n]["path"]
                for n, _ in queries.central_nodes(self.graph, 3, types={"File"})
            ]
        hits: list[Hit] = []
        if evidence:
            for chunk_id in ordered:
                row = rows[chunk_id]
                if any(_overlaps(row, kept.chunk) for kept in hits):
                    continue
                hits.append(Hit(row, round(scores[chunk_id], 6), sources[chunk_id]))
                if len(hits) >= limit:
                    break
            await self._attach_content(hits)
        return SearchOutcome(
            hits=hits,
            evidence=evidence,
            reason=reason,
            identifiers=named,
            closest_files=closest,
            vector_search=self.collection is not None and self.embedder is not None,
            top_cosine=top_cosine,
            keyword_coverage=round(coverage, 3),
        )

    async def _coverage(self, terms: list[str], chunk_ids: list[str]) -> float:
        """Share of the question's meaning found in the best keyword matches. Each question
        word counts by its rarity in the repository, so a missing rare word weighs most. A
        French word counts as found when one of its English equivalents is."""
        if not terms:
            return 0.0
        variants = {term: {fold(v) for v in expand_terms([term])} for term in terms}
        every = [v for group in variants.values() for v in group]
        rarity = await term_rarity(self.session, self.repository_id, every)
        found = await terms_found(self.session, self.repository_id, chunk_ids, every)
        total = matched = 0.0
        for group in variants.values():
            weight = max((rarity.get(v, 0.0) for v in group), default=0.0)
            total += weight
            if group & found:
                matched += weight
        return matched / total if total else 0.0

    async def _attach_content(self, hits: list[Hit]) -> None:
        paths = {hit.chunk.path for hit in hits}
        if not paths:
            return
        contents = dict(
            (
                await self.session.execute(
                    select(SourceFile.path, SourceFile.content).where(
                        SourceFile.repository_id == self.repository_id,
                        SourceFile.path.in_(paths),
                    )
                )
            ).all()
        )
        for hit in hits:
            lines = contents.get(hit.chunk.path, "").split("\n")
            hit.content = "\n".join(lines[hit.chunk.start_line - 1 : hit.chunk.end_line])
