"""Read endpoints for an analyzed repository: files, source, graph and dependencies."""

from typing import Annotated, Literal

import networkx as nx
from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.api.dependencies import GraphsDep, SessionDep
from app.api.repositories import NOT_FOUND, load_repository
from app.errors import AppError
from app.graph import queries
from app.services.models import Repository, SourceFile

router = APIRouter(tags=["code"])
MAX_LINES = 2000
_SEARCH_TYPES = {"File", "Class", "Function", "Method"}


class FileEntry(BaseModel):
    path: str
    language: str
    lines: int
    symbols: int
    parse_error: str | None


class FileList(BaseModel):
    files: list[FileEntry]


class FileContent(BaseModel):
    path: str
    language: str
    start: int
    end: int
    total_lines: int
    content: str


class NodeInfo(BaseModel):
    id: str
    label: str
    type: str
    path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    line: int | None = None  # where the relation appears, in the file that contains it


class GraphNode(BaseModel):
    id: str
    label: str
    type: str
    path: str | None = None
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    signature: str | None = None
    doc: str | None = None
    score: int = 0


class GraphEdge(BaseModel):
    source: str
    target: str
    type: str


class GraphResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    hidden: int


class DependencyResponse(BaseModel):
    node: NodeInfo
    imports: list[NodeInfo]
    imported_by: list[NodeInfo]
    calls: list[NodeInfo]
    called_by: list[NodeInfo]
    related: list[NodeInfo]


class NodeSearchResponse(BaseModel):
    nodes: list[NodeInfo]


async def _ready(session: SessionDep, repository_id: str) -> Repository:
    repository = await load_repository(session, repository_id)
    if repository.commit_sha is None:
        raise AppError("repository_not_ready", "This repository has not finished analyzing.", 409)
    return repository


async def _graph(session: SessionDep, graphs: GraphsDep, repository_id: str) -> nx.MultiDiGraph:
    repository = await _ready(session, repository_id)
    return graphs.get(repository.id, repository.commit_sha or "")


def _info(graph: nx.MultiDiGraph, node: str, line: int | None = None) -> NodeInfo:
    data = graph.nodes[node]
    return NodeInfo(
        id=node,
        label=data.get("label", node),
        type=data.get("type", ""),
        path=data.get("path"),
        start_line=data.get("start_line"),
        end_line=data.get("end_line"),
        line=line,
    )


def _first_line(graph: nx.MultiDiGraph, sources: set[str], targets: set[str], kinds: set[str]):
    lines = [
        data.get("line")
        for source in sources
        for _, target, data in graph.out_edges(source, data=True)
        if target in targets and data["type"] in kinds and data.get("line")
    ]
    return min(lines) if lines else None


@router.get("/repositories/{repository_id}/files", responses=NOT_FOUND)
async def list_files(repository_id: str, session: SessionDep) -> FileList:
    await _ready(session, repository_id)
    rows = await session.execute(
        select(
            SourceFile.path,
            SourceFile.language,
            SourceFile.line_count,
            SourceFile.symbol_count,
            SourceFile.parse_error,
        )
        .where(SourceFile.repository_id == repository_id)
        .order_by(SourceFile.path)
    )
    return FileList(
        files=[
            FileEntry(path=p, language=lang, lines=n, symbols=s, parse_error=e)
            for p, lang, n, s, e in rows
        ]
    )


@router.get("/repositories/{repository_id}/files/content", responses=NOT_FOUND)
async def file_content(
    repository_id: str,
    session: SessionDep,
    path: Annotated[str, Query(max_length=1000)],
    start: Annotated[int, Query(ge=1)] = 1,
    end: Annotated[int | None, Query(ge=1)] = None,
) -> FileContent:
    """Only files stored at analysis time can be read: other paths do not exist here."""
    await _ready(session, repository_id)
    row = await session.scalar(
        select(SourceFile).where(SourceFile.repository_id == repository_id, SourceFile.path == path)
    )
    if row is None:
        raise AppError("file_not_found", "This file is not part of the analyzed repository.", 404)
    if end is not None and end < start:
        raise AppError("invalid_range", "The end line comes before the start line.", 422)
    lines = row.content.split("\n")
    if row.content.endswith("\n"):
        lines.pop()
    last = min(end or len(lines), len(lines), start + MAX_LINES - 1)
    first = min(start, max(last, 1))
    return FileContent(
        path=row.path,
        language=row.language,
        start=first,
        end=last,
        total_lines=len(lines),
        content="\n".join(lines[first - 1 : last]),
    )


@router.get("/repositories/{repository_id}/graph", responses=NOT_FOUND)
async def graph_view(
    repository_id: str,
    session: SessionDep,
    graphs: GraphsDep,
    level: Literal["file", "symbol"] = "file",
    focus: Annotated[str | None, Query(max_length=1000)] = None,
    directory: Annotated[str | None, Query(max_length=1000)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 300,
) -> GraphResponse:
    graph = await _graph(session, graphs, repository_id)
    view = queries.subgraph_for_view(graph, level, focus, limit, directory)
    nodes = []
    for node in view.nodes:
        data = graph.nodes[node]
        score = (
            queries.file_score(graph, node)
            if data["type"] == "File"
            else queries.usage_score(graph, node)
        )
        nodes.append(
            GraphNode(
                id=node,
                score=score,
                **{k: v for k, v in data.items() if k in GraphNode.model_fields},
            )
        )
    edges = [GraphEdge(source=s, target=t, type=k) for s, t, k in view.edges]
    return GraphResponse(nodes=nodes, edges=edges, hidden=view.hidden)


@router.get("/repositories/{repository_id}/dependencies", responses=NOT_FOUND)
async def dependencies(
    repository_id: str,
    session: SessionDep,
    graphs: GraphsDep,
    node: Annotated[str, Query(max_length=1000)],
) -> DependencyResponse:
    graph = await _graph(session, graphs, repository_id)
    if node not in graph or graph.nodes[node].get("type") in ("Repository", "Directory"):
        raise AppError("node_not_found", "This file or symbol is not in the code graph.", 404)
    is_file = graph.nodes[node]["type"] == "File"
    file_node = node if is_file else queries.file_of(graph, node)
    own = {node} | (queries.defined_in(graph, node) if is_file else set())

    def callers_and_callees(incoming: bool) -> list[NodeInfo]:
        found: dict[str, int | None] = {}
        for member in own:
            neighbors = (
                queries.callers(graph, member) if incoming else queries.callees(graph, member)
            )
            for other in neighbors:
                if other in own:
                    continue
                source, target = (other, member) if incoming else (member, other)
                line = _first_line(graph, {source}, {target}, {"CALLS"})
                found[other] = min(filter(None, [found.get(other), line]), default=None)
        return [_info(graph, n, line) for n, line in sorted(found.items())]

    imports = []
    if file_node:
        for target in queries.dependencies(graph, file_node):
            line = _first_line(
                graph,
                {file_node},
                {target} | queries.defined_in(graph, target),
                {"IMPORTS", "DEPENDS_ON"},
            )
            imports.append(_info(graph, target, line))
    imported_by = [
        _info(graph, source, _first_line(graph, {source}, own, {"IMPORTS", "DEPENDS_ON"}))
        for source in queries.dependents(graph, node)
    ]
    related = (
        [_info(graph, n) for n in queries.related_files(graph, file_node, 1)] if file_node else []
    )
    return DependencyResponse(
        node=_info(graph, node),
        imports=imports,
        imported_by=imported_by,
        calls=callers_and_callees(incoming=False),
        called_by=callers_and_callees(incoming=True),
        related=related,
    )


@router.get("/repositories/{repository_id}/nodes", responses=NOT_FOUND)
async def search_nodes(
    repository_id: str,
    session: SessionDep,
    graphs: GraphsDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> NodeSearchResponse:
    """Find files and symbols by name, for pickers."""
    graph = await _graph(session, graphs, repository_id)
    needle = q.strip().lower()
    ranked = []
    for node, data in graph.nodes(data=True):
        if data.get("type") not in _SEARCH_TYPES:
            continue
        label = data["label"].lower()
        name = label.rsplit(".", 1)[-1] if data["type"] != "File" else label
        if name == needle or label == needle:
            rank = 0
        elif name.startswith(needle):
            rank = 1
        elif needle in label or (data["type"] == "File" and needle in data["path"].lower()):
            rank = 2
        else:
            continue
        ranked.append((rank, len(label), label, node))
    ranked.sort()
    return NodeSearchResponse(nodes=[_info(graph, node) for *_, node in ranked[:limit]])
