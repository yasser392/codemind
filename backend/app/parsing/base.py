"""What every language parser produces. Line numbers start at 1 and are inclusive."""

from dataclasses import dataclass, field
from typing import Literal, Protocol

SymbolKind = Literal["class", "function", "method"]


@dataclass
class Symbol:
    qualname: str  # "Class.method"; repeated definitions get "#2", "#3"
    name: str
    kind: SymbolKind
    start_line: int  # includes decorators
    end_line: int
    signature: str = ""
    docstring: str | None = None
    decorators: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    parent: str | None = None  # qualname of the enclosing symbol


@dataclass
class Import:
    """One bound name. name=None imports the module itself; "*" is a wildcard or namespace."""

    module: str
    line: int
    name: str | None = None
    alias: str | None = None
    level: int = 0  # Python relative import dots
    reexport: bool = False


@dataclass
class Call:
    name: str  # as written: "helper", "mod.helper", "self.method"
    line: int
    caller: str | None  # qualname of the enclosing symbol, None at module level
    local: bool = False  # the name is a parameter or local variable


@dataclass
class ParsedFile:
    path: str
    language: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    exports: dict[str, str] = field(default_factory=dict)  # exported name -> local name
    error: str | None = None


class LanguageParser(Protocol):
    def parse(self, path: str, source: str) -> ParsedFile: ...


def unique_qualname(seen: dict[str, int], qualname: str) -> str:
    seen[qualname] = seen.get(qualname, 0) + 1
    return qualname if seen[qualname] == 1 else f"{qualname}#{seen[qualname]}"
