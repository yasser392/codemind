"""Splits a file into search chunks along functions, methods and classes."""

import re
import uuid
from dataclasses import dataclass, field

from app.parsing.base import ParsedFile, Symbol

_NAMESPACE = uuid.UUID("6b1d8a52-3c1e-4c4f-9a57-2f1c9e0b6d10")
_HEADING = re.compile(r"^(#{1,3})\s|^\S.*\n(=+|-+)\s*$")


@dataclass
class Chunk:
    id: str
    path: str
    language: str
    symbol: str | None
    symbol_type: str  # function | method | class | module | file | doc
    start_line: int
    end_line: int
    text: str  # what is embedded and keyword-indexed: location, signature, docstring, code
    graph_node_id: str | None = None
    imports: list[str] = field(default_factory=list)


def _chunk_id(path: str, start: int, end: int, symbol: str | None) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"{path}:{start}:{end}:{symbol or ''}"))


def _windows(start: int, end: int, max_lines: int, overlap: int) -> list[tuple[int, int]]:
    if end - start + 1 <= max_lines:
        return [(start, end)]
    step = max_lines - overlap
    windows = []
    first = start
    while True:
        last = min(first + max_lines - 1, end)
        windows.append((first, last))
        if last == end:
            return windows
        first += step


def _segments(covered: list[bool], lines: list[str]) -> list[tuple[int, int]]:
    """Runs of uncovered lines, without blank lines at either end."""
    runs: list[tuple[int, int]] = []
    start = None
    for number in range(1, len(lines) + 2):
        free = number <= len(lines) and not covered[number]
        if free and start is None:
            start = number
        elif not free and start is not None:
            first, last = start, number - 1
            while first <= last and not lines[first - 1].strip():
                first += 1
            while last >= first and not lines[last - 1].strip():
                last -= 1
            if first <= last:
                runs.append((first, last))
            start = None
    return runs


def chunk_file(
    path: str,
    text: str,
    parsed: ParsedFile,
    *,
    max_lines: int = 60,
    overlap: int = 10,
) -> list[Chunk]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not any(line.strip() for line in lines):
        return []
    language = parsed.language
    imports = list(dict.fromkeys("." * i.level + i.module for i in parsed.imports))
    chunks: list[Chunk] = []

    def code(start: int, end: int) -> str:
        return "\n".join(lines[start - 1 : end])

    def add(
        start: int,
        end: int,
        kind: str,
        symbol: Symbol | None = None,
        body: str | None = None,
        label: str | None = None,
    ) -> None:
        windows = _windows(start, end, max_lines, overlap) if body is None else [(start, end)]
        for index, (first, last) in enumerate(windows, start=1):
            header = [path]
            if symbol is not None:
                part = f" (part {index} of {len(windows)})" if len(windows) > 1 else ""
                header.append(f"{kind} {symbol.qualname}{part}: {symbol.signature}")
                if symbol.docstring:
                    header.append(symbol.docstring)
            elif label:
                header.append(label)
            content = body if body is not None else code(first, last)
            name = symbol.qualname if symbol else None
            chunks.append(
                Chunk(
                    id=_chunk_id(path, first, last, name),
                    path=path,
                    language=language,
                    symbol=name,
                    symbol_type=kind,
                    start_line=first,
                    end_line=last,
                    text="\n".join([*header, content]),
                    graph_node_id=f"sym:{path}::{name}" if name else None,
                    imports=imports,
                )
            )

    if language == "markdown":
        starts = [n for n, line in enumerate(lines, 1) if _HEADING.match(line)]
        bounds = sorted({1, *starts})
        for index, start in enumerate(bounds):
            end = (bounds[index + 1] - 1) if index + 1 < len(bounds) else len(lines)
            if any(line.strip() for line in lines[start - 1 : end]):
                add(start, end, "doc")
        return chunks

    symbols = parsed.symbols
    if not symbols:
        add(1, len(lines), "module" if parsed.path and _is_source(language) else "file")
        return chunks

    by_name = {s.qualname: s for s in symbols}
    covered = [False] * (len(lines) + 1)
    for symbol in symbols:
        if symbol.parent is None:
            for number in range(symbol.start_line, min(symbol.end_line, len(lines)) + 1):
                covered[number] = True

    for first, last in _segments(covered, lines):
        add(first, last, "module", label="module code")

    for symbol in symbols:
        parent = by_name.get(symbol.parent) if symbol.parent else None
        if parent is not None and parent.kind != "class":
            continue  # nested in a function: part of that function's chunk
        if symbol.kind == "class":
            methods = [s for s in symbols if s.parent == symbol.qualname and s.kind == "method"]
            header_end = (min(m.start_line for m in methods) - 1) if methods else symbol.end_line
            header_end = max(header_end, symbol.start_line)
            body = code(symbol.start_line, header_end)
            if methods:
                body += "\nmethods: " + ", ".join(m.name for m in methods)
            add(symbol.start_line, header_end, "class", symbol, body=body)
        else:
            add(symbol.start_line, symbol.end_line, symbol.kind, symbol)

    chunks.sort(key=lambda c: (c.start_line, c.end_line))
    return chunks


def _is_source(language: str) -> bool:
    return language in ("python", "javascript", "typescript")
