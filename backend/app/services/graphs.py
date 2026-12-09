"""Loads stored graphs, keeping a few in memory."""

from collections import OrderedDict
from pathlib import Path

import networkx as nx

from app.errors import AppError
from app.graph.store import load_graph, save_graph


class GraphStore:
    def __init__(self, folder: Path, capacity: int = 4) -> None:
        self.folder = folder
        self.capacity = capacity
        self._cache: OrderedDict[tuple[str, str], nx.MultiDiGraph] = OrderedDict()

    def path(self, repository_id: str) -> Path:
        return self.folder / f"{repository_id}.json"

    def save(self, repository_id: str, commit_sha: str, graph: nx.MultiDiGraph) -> None:
        graph.graph["commit_sha"] = commit_sha
        save_graph(graph, self.path(repository_id))
        self._cache[(repository_id, commit_sha)] = graph
        self._trim()

    def get(self, repository_id: str, commit_sha: str) -> nx.MultiDiGraph:
        key = (repository_id, commit_sha)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        path = self.path(repository_id)
        graph = load_graph(path) if path.exists() else None
        if graph is None or graph.graph.get("commit_sha") != commit_sha:
            raise AppError(
                "graph_missing", "The code graph is missing. Analyze the repository again.", 409
            )
        self._cache[key] = graph
        self._trim()
        return graph

    def delete(self, repository_id: str) -> None:
        for key in [k for k in self._cache if k[0] == repository_id]:
            del self._cache[key]
        self.path(repository_id).unlink(missing_ok=True)

    def _trim(self) -> None:
        while len(self._cache) > self.capacity:
            self._cache.popitem(last=False)
