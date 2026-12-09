"""Chooses a parser by file extension. Register new languages here."""

from pathlib import PurePosixPath

from app.ingestion.filters import language_for
from app.parsing.base import LanguageParser, ParsedFile
from app.parsing.javascript_parser import JavaScriptParser
from app.parsing.python_parser import PythonParser

_javascript = JavaScriptParser()
PARSERS: dict[str, LanguageParser] = {
    ".py": PythonParser(),
    **dict.fromkeys([".js", ".jsx", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx"], _javascript),
}


def parser_for(path: str) -> LanguageParser | None:
    return PARSERS.get(PurePosixPath(path).suffix.lower())


def parse_source(path: str, source: str) -> ParsedFile:
    """Parse one file. Files without a parser return an empty result."""
    parser = parser_for(path)
    if parser is None:
        return ParsedFile(path, language_for(path) or "text")
    return parser.parse(path, source)
