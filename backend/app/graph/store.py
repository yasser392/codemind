"""Graphs are stored as node-link JSON, one file per repository."""

import json
import os
import tempfile
from pathlib import Path

import networkx as nx


def save_graph(graph: nx.MultiDiGraph, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = nx.node_link_data(graph, edges="edges")
    with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as file:
        json.dump(data, file, separators=(",", ":"))
    os.replace(file.name, path)  # readers never see a half-written file


def load_graph(path: Path) -> nx.MultiDiGraph:
    data = json.loads(path.read_text())
    return nx.node_link_graph(data, directed=True, multigraph=True, edges="edges")
