"""Builds the code graph: repository, folders, files, symbols, packages and their relations."""

import posixpath
from collections import Counter
from dataclasses import dataclass, field

import networkx as nx

from app.graph.resolver import STDLIB, Resolver, Target, symbol_id
from app.ingestion.filters import SOURCE_LANGUAGES
from app.parsing.base import ParsedFile, Symbol

_KIND_TYPES = {"class": "Class", "function": "Function", "method": "Method"}


@dataclass
class GraphResult:
    graph: nx.MultiDiGraph
    calls_resolved: int = 0
    calls_external: int = 0
    calls_unresolved: int = 0
    parse_errors: dict[str, str] = field(default_factory=dict)


def _first_line(text: str | None) -> str | None:
    if not text:
        return None
    line = text.strip().split("\n", 1)[0].strip()
    return line[:200] or None


def is_source(path: str) -> bool:
    return posixpath.splitext(path)[1].lower() in SOURCE_LANGUAGES


def build_graph(
    full_name: str, parsed_files: list[ParsedFile], texts: dict[str, str]
) -> GraphResult:
    graph = nx.MultiDiGraph()
    result = GraphResult(graph)
    files = {parsed.path: parsed for parsed in parsed_files}
    graph.add_node("repo:", type="Repository", label=full_name)

    def add_edge(
        source: str, target: str, kind: str, path: str, line: int, **extra: object
    ) -> None:
        key = f"{kind}:{line}"
        if not graph.has_edge(source, target, key):
            graph.add_edge(source, target, key=key, type=kind, path=path, line=line, **extra)

    # Folders and files
    for path in sorted(texts):
        parent = "repo:"
        parts = path.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            node = f"dir:{folder}"
            if node not in graph:
                graph.add_node(node, type="Directory", label=parts[depth - 1], path=folder)
                graph.add_edge(parent, node, key="CONTAINS", type="CONTAINS")
            parent = node
        parsed = files.get(path)
        graph.add_node(
            f"file:{path}",
            type="File",
            label=parts[-1],
            path=path,
            language=parsed.language if parsed else None,
            lines=texts[path].count("\n") + (not texts[path].endswith("\n") and bool(texts[path])),
            source=is_source(path),
        )
        graph.add_edge(parent, f"file:{path}", key="CONTAINS", type="CONTAINS")
        if parsed and parsed.error:
            result.parse_errors[path] = parsed.error

    # Symbols
    for path, parsed in files.items():
        for symbol in parsed.symbols:
            node = symbol_id(path, symbol.qualname)
            graph.add_node(
                node,
                type=_KIND_TYPES[symbol.kind],
                label=symbol.qualname,
                path=path,
                language=parsed.language,
                start_line=symbol.start_line,
                end_line=symbol.end_line,
                signature=symbol.signature,
                doc=_first_line(symbol.docstring),
            )
            owner = symbol_id(path, symbol.parent) if symbol.parent else f"file:{path}"
            graph.add_edge(owner, node, key="DEFINES", type="DEFINES")

    resolver = Resolver(files, texts)

    def package_node(target: Target, language: str) -> str:
        node = target.node_id
        if node not in graph:
            stdlib = language == "python" and target.key in STDLIB
            graph.add_node(node, type="ExternalPackage", label=target.key, stdlib=stdlib)
        return node

    # Imports and file dependencies
    for path, parsed in files.items():
        source = f"file:{path}"
        for item in parsed.imports:
            target = resolver.import_target(path, item)
            if target is None:
                continue
            if target.kind == "package":
                add_edge(source, package_node(target, parsed.language), "IMPORTS", path, item.line)
                continue
            node = target.node_id
            if node != source:
                add_edge(source, node, "IMPORTS", path, item.line)
            named_file = target.via_file or (target.key if target.kind == "file" else None)
            if (
                named_file
                and named_file != path
                and not graph.has_edge(source, f"file:{named_file}", "DEPENDS_ON")
            ):
                graph.add_edge(
                    source,
                    f"file:{named_file}",
                    key="DEPENDS_ON",
                    type="DEPENDS_ON",
                    path=path,
                    line=item.line,
                )

    # Inheritance
    for path, parsed in files.items():
        for symbol in parsed.symbols:
            if symbol.kind == "class":
                for base in resolver.base_classes(path, symbol):
                    add_edge(
                        symbol_id(path, symbol.qualname),
                        base.node_id,
                        "INHERITS",
                        path,
                        symbol.start_line,
                    )

    # Calls
    for path, parsed in files.items():
        by_qualname: dict[str, Symbol] = {s.qualname: s for s in parsed.symbols}
        for call in parsed.calls:
            if call.local:
                result.calls_unresolved += 1
                continue
            caller = by_qualname.get(call.caller) if call.caller else None
            target = resolver.dotted(path, call.name, caller)
            if target is None:
                if resolver.is_builtin(parsed.language, call.name):
                    result.calls_external += 1
                else:
                    result.calls_unresolved += 1
                continue
            if target.kind != "symbol":
                result.calls_external += target.kind == "package"
                result.calls_unresolved += target.kind == "file"
                continue
            source = symbol_id(path, caller.qualname) if caller else f"file:{path}"
            add_edge(source, target.node_id, "CALLS", path, call.line)
            result.calls_resolved += 1

    return result


def summarize_graph(result: GraphResult) -> dict[str, object]:
    types = Counter(data["type"] for _, data in result.graph.nodes(data=True))
    return {
        "symbols": types["Class"] + types["Function"] + types["Method"],
        "classes": types["Class"],
        "functions": types["Function"] + types["Method"],
        "packages": types["ExternalPackage"],
        "calls": {
            "resolved": result.calls_resolved,
            "external": result.calls_external,
            "unresolved": result.calls_unresolved,
        },
        "parse_errors": len(result.parse_errors),
    }
