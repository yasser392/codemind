from pathlib import Path

import networkx as nx
import pytest

from app.graph import queries
from app.graph.builder import GraphResult, build_graph
from app.graph.store import load_graph, save_graph
from app.parsing.registry import parse_source

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"


def build(files: dict[str, str]) -> GraphResult:
    parsed = [parse_source(path, text) for path, text in files.items()]
    return build_graph("o/demo", parsed, files)


@pytest.fixture(scope="module")
def result() -> GraphResult:
    paths = sorted(p for p in FIXTURE.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return build({p.relative_to(FIXTURE).as_posix(): p.read_text() for p in paths})


@pytest.fixture(scope="module")
def graph(result: GraphResult) -> nx.MultiDiGraph:
    return result.graph


def edges(graph: nx.MultiDiGraph, kind: str) -> set[tuple[str, str, int | None]]:
    return {
        (source, target, data.get("line"))
        for source, target, data in graph.edges(data=True)
        if data["type"] == kind
    }


MODELS = "sym:pyapp/models.py::"
PRICING = "sym:pyapp/pricing.py::"
CLIENT = "sym:web/lib/client.ts::"
APP = "sym:web/App.tsx::"


def test_nodes(graph: nx.MultiDiGraph) -> None:
    by_type: dict[str, int] = {}
    for _, data in graph.nodes(data=True):
        by_type[data["type"]] = by_type.get(data["type"], 0) + 1
    assert by_type == {
        "Repository": 1,
        "Directory": 4,
        "File": 13,
        "Class": 4,
        "Method": 7,
        "Function": 10,
        "ExternalPackage": 4,
    }
    product = graph.nodes[MODELS + "Product"]
    assert (product["path"], product["start_line"], product["end_line"]) == (
        "pyapp/models.py",
        17,
        28,
    )


def test_calls_are_exact(graph: nx.MultiDiGraph) -> None:
    assert edges(graph, "CALLS") == {
        (MODELS + "Entity.key", MODELS + "Entity.kind", 11),
        (MODELS + "Product.to_json", MODELS + "Entity.key", 28),
        (PRICING + "apply_discount", "sym:pyapp/utils/rounding.py::round_price", 7),
        (PRICING + "total", PRICING + "apply_discount", 11),
        (PRICING + "checkout", MODELS + "Product", 15),
        (PRICING + "checkout", PRICING + "total", 16),
        (CLIENT + "ShopClient.loadProducts", CLIENT + "BaseClient.url", 14),
        (CLIENT + "ShopClient.loadProducts", CLIENT + "parse", 15),
        (APP + "App", CLIENT + "ShopClient", 9),
        (APP + "App", CLIENT + "parse", 10),
        (APP + "App", APP + "ProductRow", 11),
        ("sym:web/legacy.js::render", APP + "App", 4),
    }


def test_inheritance_imports_and_dependencies(graph: nx.MultiDiGraph) -> None:
    assert edges(graph, "INHERITS") == {
        (MODELS + "Product", MODELS + "Entity", 17),
        (CLIENT + "ShopClient", CLIENT + "BaseClient", 12),
    }
    assert edges(graph, "IMPORTS") == {
        ("file:pyapp/__init__.py", MODELS + "Product", 1),
        ("file:pyapp/models.py", "pkg:json", 3),
        ("file:pyapp/models.py", "pkg:dataclasses", 4),
        ("file:pyapp/pricing.py", MODELS + "Product", 1),
        ("file:pyapp/pricing.py", "file:pyapp/utils/rounding.py", 2),
        ("file:web/lib/client.ts", "pkg:axios", 1),
        ("file:web/lib/index.ts", CLIENT + "ShopClient", 1),
        ("file:web/lib/index.ts", CLIENT + "parse", 1),
        ("file:web/App.tsx", "pkg:react", 1),
        ("file:web/App.tsx", CLIENT + "ShopClient", 2),
        ("file:web/App.tsx", CLIENT + "parse", 2),
        ("file:web/legacy.js", APP + "App", 1),
    }
    assert edges(graph, "DEPENDS_ON") == {
        ("file:pyapp/__init__.py", "file:pyapp/models.py", 1),
        ("file:pyapp/pricing.py", "file:pyapp/__init__.py", 1),
        ("file:pyapp/pricing.py", "file:pyapp/utils/rounding.py", 2),
        ("file:web/lib/index.ts", "file:web/lib/client.ts", 1),
        ("file:web/App.tsx", "file:web/lib/index.ts", 2),
        ("file:web/legacy.js", "file:web/App.tsx", 1),
    }


def test_containment(graph: nx.MultiDiGraph) -> None:
    contains = {(s, t) for s, t, _ in edges(graph, "CONTAINS")}
    assert ("repo:", "dir:pyapp") in contains
    assert ("dir:pyapp", "dir:pyapp/utils") in contains
    assert ("repo:", "file:README.md") in contains
    defines = {(s, t) for s, t, _ in edges(graph, "DEFINES")}
    assert ("file:pyapp/models.py", MODELS + "Entity") in defines
    assert (MODELS + "Entity", MODELS + "Entity.key") in defines


def test_statistics_count_unresolved_calls_and_errors(result: GraphResult) -> None:
    assert result.calls_resolved == 12
    assert result.calls_unresolved >= 1  # run(total) calls a parameter
    assert list(result.parse_errors) == ["pyapp/broken.py"]


def test_src_layout_and_relative_parent_imports() -> None:
    graph = build(
        {
            "src/pkg/__init__.py": "",
            "src/pkg/a.py": "def f(): pass\n",
            "src/pkg/sub/__init__.py": "",
            "src/pkg/sub/b.py": "from ..a import f\nf()\n",
            "tests/test_a.py": "import pkg.a\npkg.a.f()\n",
        }
    ).graph
    assert edges(graph, "CALLS") == {
        ("file:src/pkg/sub/b.py", "sym:src/pkg/a.py::f", 2),
        ("file:tests/test_a.py", "sym:src/pkg/a.py::f", 2),
    }


def test_circular_reexports_and_inheritance_terminate() -> None:
    graph = build(
        {
            "a.py": "from b import x\nclass A(B): ...\nclass B(A):\n    def m(self): self.nope()\n",
            "b.py": "from a import x\nx()\n",
            "c.js": 'export * from "./d";',
            "d.js": 'export * from "./c";\nimport { q } from "./c";\nq();',
        }
    ).graph
    assert edges(graph, "CALLS") == set()


def test_callers_callees_and_paths(graph: nx.MultiDiGraph) -> None:
    assert queries.callers(graph, PRICING + "total") == [PRICING + "checkout"]
    assert queries.callees(graph, PRICING + "checkout") == [MODELS + "Product", PRICING + "total"]
    rounding = "sym:pyapp/utils/rounding.py::round_price"
    assert queries.paths_between(graph, PRICING + "checkout", rounding, max_len=3) == [
        [PRICING + "checkout", PRICING + "total", PRICING + "apply_discount", rounding]
    ]
    assert queries.paths_between(graph, PRICING + "checkout", rounding, max_len=2) == []


def test_dependencies_and_dependents(graph: nx.MultiDiGraph) -> None:
    assert queries.dependencies(graph, "file:pyapp/models.py") == ["pkg:dataclasses", "pkg:json"]
    # Files that import the file itself or one of its symbols.
    assert queries.dependents(graph, "file:pyapp/models.py") == [
        "file:pyapp/__init__.py",
        "file:pyapp/pricing.py",
    ]
    assert queries.dependents(graph, CLIENT + "parse") == [
        "file:web/App.tsx",
        "file:web/lib/index.ts",
    ]


def test_related_files_respects_depth(graph: nx.MultiDiGraph) -> None:
    assert queries.related_files(graph, "file:web/legacy.js", 1) == ["file:web/App.tsx"]
    assert queries.related_files(graph, "file:web/legacy.js", 2) == [
        "file:web/App.tsx",
        "file:web/lib/index.ts",
    ]


def test_central_nodes(graph: nx.MultiDiGraph) -> None:
    ranked = queries.central_nodes(graph, 3, types={"Function", "Class", "Method"})
    assert len(ranked) == 3
    # parse: called by two functions, imported by two files.
    assert ranked[0] == (CLIENT + "parse", 4)


def test_file_view_is_capped_and_counts_hidden(graph: nx.MultiDiGraph) -> None:
    view = queries.subgraph_for_view(graph, "file", limit=100)
    assert len(view.nodes) == 11  # source files only
    assert view.hidden == 0
    assert all(kind == "DEPENDS_ON" for _, _, kind in view.edges)
    small = queries.subgraph_for_view(graph, "file", limit=2)
    assert (len(small.nodes), small.hidden) == (2, 9)
    assert all(s in small.nodes and t in small.nodes for s, t, _ in small.edges)


def test_symbol_view_for_one_file(graph: nx.MultiDiGraph) -> None:
    view = queries.subgraph_for_view(graph, "symbol", focus="file:pyapp/pricing.py", limit=100)
    assert PRICING + "total" in view.nodes
    assert MODELS + "Product" in view.nodes  # direct neighbor
    assert CLIENT + "parse" not in view.nodes
    assert (PRICING + "checkout", PRICING + "total", "CALLS") in view.edges
    # run() has no links: it is counted as hidden instead of cluttering the view.
    assert PRICING + "run" not in view.nodes
    assert view.hidden == 1


def test_round_trip(graph: nx.MultiDiGraph, tmp_path: Path) -> None:
    path = tmp_path / "graphs/x.json"
    save_graph(graph, path)
    loaded = load_graph(path)
    assert dict(loaded.nodes(data=True)) == dict(graph.nodes(data=True))
    assert edges(loaded, "CALLS") == edges(graph, "CALLS")
    assert [p.name for p in path.parent.iterdir()] == ["x.json"]
