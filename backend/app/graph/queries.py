"""Read-only questions about a code graph. Pure functions, results sorted."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

import networkx as nx

SYMBOL_TYPES = frozenset({"Class", "Function", "Method"})
_USES = frozenset({"CALLS", "IMPORTS", "INHERITS"})


def _neighbors(
    graph: nx.MultiDiGraph, node: str, kinds: Iterable[str], incoming: bool
) -> list[str]:
    if node not in graph:
        return []
    kinds = set(kinds)
    edges = graph.in_edges(node, data="type") if incoming else graph.out_edges(node, data="type")
    found = {source if incoming else target for source, target, kind in edges if kind in kinds}
    found.discard(node)
    return sorted(found)


def callers(graph: nx.MultiDiGraph, node: str) -> list[str]:
    return _neighbors(graph, node, {"CALLS"}, incoming=True)


def callees(graph: nx.MultiDiGraph, node: str) -> list[str]:
    return _neighbors(graph, node, {"CALLS"}, incoming=False)


def file_of(graph: nx.MultiDiGraph, node: str) -> str | None:
    path = graph.nodes[node].get("path") if node in graph else None
    return f"file:{path}" if path and f"file:{path}" in graph else None


def dependencies(graph: nx.MultiDiGraph, node: str) -> list[str]:
    """Files and packages that a file, or a symbol's file, depends on."""
    source = node if graph.nodes.get(node, {}).get("type") == "File" else file_of(graph, node)
    if source is None:
        return []
    files = _neighbors(graph, source, {"DEPENDS_ON"}, incoming=False)
    packages = [
        n for n in _neighbors(graph, source, {"IMPORTS"}, incoming=False) if n.startswith("pkg:")
    ]
    return sorted({*files, *packages})


def dependents(graph: nx.MultiDiGraph, node: str) -> list[str]:
    """Files that import this file or symbol (or, for a file, any of its symbols)."""
    if node not in graph:
        return []
    targets = {node}
    if graph.nodes[node].get("type") == "File":
        targets |= defined_in(graph, node)
    found: set[str] = set()
    for target in targets:
        for source, _, kind in graph.in_edges(target, data="type"):
            if kind in ("IMPORTS", "DEPENDS_ON") and source.startswith("file:"):
                found.add(source)
    found.discard(node)
    return sorted(found)


def defined_in(graph: nx.MultiDiGraph, node: str) -> set[str]:
    """Symbols defined in a file or class, at any depth."""
    found: set[str] = set()
    stack = [node]
    while stack:
        for _, child, kind in graph.out_edges(stack.pop(), data="type"):
            if kind == "DEFINES" and child not in found:
                found.add(child)
                stack.append(child)
    return found


def importers(graph: nx.MultiDiGraph, node: str) -> list[str]:
    return [n for n in _neighbors(graph, node, {"IMPORTS"}, incoming=True) if n.startswith("file:")]


def related_files(graph: nx.MultiDiGraph, file: str, depth: int = 1) -> list[str]:
    """Files within `depth` file-to-file dependency steps, in either direction."""
    seen = {file}
    frontier = [file]
    for _ in range(depth):
        next_frontier = []
        for current in frontier:
            for neighbor in _neighbors(graph, current, {"DEPENDS_ON"}, incoming=False) + _neighbors(
                graph, current, {"DEPENDS_ON"}, incoming=True
            ):
                if neighbor not in seen:
                    seen.add(neighbor)
                    next_frontier.append(neighbor)
        frontier = next_frontier
    seen.discard(file)
    return sorted(seen)


def paths_between(
    graph: nx.MultiDiGraph, source: str, target: str, max_len: int = 4
) -> list[list[str]]:
    """Shortest call paths from source to target, at most max_len calls long."""
    if source not in graph or target not in graph:
        return []
    parents: dict[str, list[str]] = {source: []}
    queue: deque[tuple[str, int]] = deque([(source, 0)])
    distance = {source: 0}
    while queue:
        node, steps = queue.popleft()
        if steps >= max_len or node == target:
            continue
        for neighbor in callees(graph, node):
            if neighbor not in distance:
                distance[neighbor] = steps + 1
                parents[neighbor] = [node]
                queue.append((neighbor, steps + 1))
            elif distance[neighbor] == steps + 1:
                parents[neighbor].append(node)
    if target not in parents:
        return []

    def unwind(node: str) -> list[list[str]]:
        if node == source:
            return [[source]]
        return [path + [node] for parent in parents[node] for path in unwind(parent)]

    return sorted(unwind(target))[:20]


def usage_score(graph: nx.MultiDiGraph, node: str) -> int:
    """Distinct nodes that call, import or inherit from this node."""
    return len(
        {s for s, _, kind in graph.in_edges(node, data="type") if kind in _USES and s != node}
    )


def central_nodes(
    graph: nx.MultiDiGraph, k: int, types: Iterable[str] = SYMBOL_TYPES
) -> list[tuple[str, int]]:
    allowed = set(types)
    scored = [
        (node, usage_score(graph, node))
        for node, data in graph.nodes(data=True)
        if data.get("type") in allowed
    ]
    scored = [item for item in scored if item[1] > 0]
    return sorted(scored, key=lambda item: (-item[1], item[0]))[:k]


def file_score(graph: nx.MultiDiGraph, node: str) -> int:
    return len(dependents(graph, node)) + len(
        _neighbors(graph, node, {"DEPENDS_ON"}, incoming=False)
    )


@dataclass
class GraphView:
    nodes: list[str] = field(default_factory=list)
    edges: list[tuple[str, str, str]] = field(default_factory=list)
    hidden: int = 0


def _edges_within(
    graph: nx.MultiDiGraph, nodes: set[str], kinds: set[str]
) -> list[tuple[str, str, str]]:
    return sorted(
        {
            (s, t, k)
            for s, t, k in graph.edges(data="type")
            if k in kinds and s in nodes and t in nodes and s != t
        }
    )


def subgraph_for_view(
    graph: nx.MultiDiGraph,
    level: str,
    focus: str | None = None,
    limit: int = 300,
    directory: str | None = None,
) -> GraphView:
    """Nodes and edges for display, most connected first, capped at `limit`."""
    if level == "file":
        candidates = [
            n
            for n, data in graph.nodes(data=True)
            if data.get("type") == "File"
            and data.get("source")
            and (directory is None or data["path"].startswith(directory.rstrip("/") + "/"))
        ]
        if focus is not None and focus in graph:
            near = set(related_files(graph, focus, 1)) | {focus}
            candidates = [n for n in candidates if n in near]
        ranked = sorted(candidates, key=lambda n: (-file_score(graph, n), n))
        chosen = set(ranked[:limit])
        return GraphView(
            sorted(chosen), _edges_within(graph, chosen, {"DEPENDS_ON"}), len(ranked) - len(chosen)
        )

    kinds = {"CALLS", "INHERITS"}
    if focus is not None and focus in graph:
        own = sorted(defined_in(graph, focus)) if focus.startswith("file:") else [focus]
        links = {
            node: _neighbors(graph, node, kinds, True) + _neighbors(graph, node, kinds, False)
            for node in own
        }
        # Symbols without links would only add clutter: they are counted as hidden.
        linked = [node for node in own if links[node]]
        unlinked = len(own) - len(linked)
        neighbors = {other for node in linked for other in links[node]} - set(own)
        ranked = sorted(linked, key=lambda n: (-usage_score(graph, n), n)) + sorted(
            neighbors, key=lambda n: (-usage_score(graph, n), n)
        )
    else:
        ranked = [n for n, _ in central_nodes(graph, len(graph))]
        unlinked = 0
    chosen = set(ranked[:limit])
    hidden = len(ranked) - len(chosen) + unlinked
    return GraphView(sorted(chosen), _edges_within(graph, chosen, kinds), hidden)
