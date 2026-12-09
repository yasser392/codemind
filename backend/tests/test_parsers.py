from pathlib import Path

import pytest

from app.parsing.base import ParsedFile
from app.parsing.registry import parse_source

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"


def parse(path: str) -> ParsedFile:
    return parse_source(path, (FIXTURE / path).read_text())


def symbols(parsed: ParsedFile) -> list[tuple[str, str, int, int]]:
    return [(s.qualname, s.kind, s.start_line, s.end_line) for s in parsed.symbols]


def calls(parsed: ParsedFile) -> list[tuple[str | None, str, int]]:
    return [(c.caller, c.name, c.line) for c in parsed.calls if not c.local]


def test_python_symbols_include_decorator_lines() -> None:
    parsed = parse("pyapp/models.py")
    assert symbols(parsed) == [
        ("Entity", "class", 7, 14),
        ("Entity.key", "method", 10, 11),
        ("Entity.kind", "method", 13, 14),
        ("Product", "class", 17, 28),
        ("Product.kind", "method", 24, 25),
        ("Product.to_json", "method", 27, 28),
    ]
    product = parsed.symbols[3]
    assert product.bases == ["Entity"]
    assert product.decorators == ["dataclass"]
    assert product.docstring == "A product for sale."
    assert product.signature == "class Product(Entity)"
    assert parsed.symbols[1].signature == "def key(self) -> str"


def test_python_imports() -> None:
    imports = parse("pyapp/pricing.py").imports
    assert [(i.module, i.level, i.name, i.alias, i.line) for i in imports] == [
        ("pyapp", 0, "Product", "Product", 1),
        ("pyapp.utils", 0, "rounding", "r", 2),
    ]
    assert parse("pyapp/__init__.py").imports[0].level == 1


def test_python_calls_know_their_caller_and_skip_shadowed_names() -> None:
    parsed = parse("pyapp/pricing.py")
    assert calls(parsed) == [
        ("apply_discount", "r.round_price", 7),
        ("total", "sum", 11),
        ("total", "apply_discount", 11),
        ("checkout", "Product", 15),
        ("checkout", "total", 16),
    ]
    # run(total) calls its own parameter, not the total() function.
    assert [(c.caller, c.name) for c in parsed.calls if c.local] == [("run", "total")]
    assert parsed.symbols[2].signature == (
        "async def checkout(names: list[str], total_label: str) -> str"
    )


def test_syntax_error_is_reported_not_raised() -> None:
    parsed = parse("pyapp/broken.py")
    assert parsed.symbols == []
    assert parsed.error is not None and "line 1" in parsed.error


def test_repeated_definitions_get_distinct_names() -> None:
    parsed = parse_source("a.py", "def f(): pass\ndef f(): g()\n")
    assert [s.qualname for s in parsed.symbols] == ["f", "f#2"]
    assert parsed.calls[0].caller == "f#2"


def test_typescript_symbols() -> None:
    parsed = parse("web/lib/client.ts")
    assert symbols(parsed) == [
        ("BaseClient", "class", 4, 10),
        ("BaseClient.constructor", "method", 5, 5),
        ("BaseClient.url", "method", 7, 9),
        ("ShopClient", "class", 12, 17),
        ("ShopClient.loadProducts", "method", 13, 16),
        ("parse", "function", 19, 21),
    ]
    assert parsed.symbols[0].docstring == "Base class for API clients."
    assert parsed.symbols[3].bases == ["BaseClient"]
    assert parsed.exports == {
        "BaseClient": "BaseClient",
        "default": "ShopClient",
        "parse": "parse",
    }


def test_typescript_calls() -> None:
    assert calls(parse("web/lib/client.ts")) == [
        ("ShopClient.loadProducts", "axios.get", 14),
        ("ShopClient.loadProducts", "this.url", 14),
        ("ShopClient.loadProducts", "parse", 15),
        ("parse", "JSON.parse", 20),
        ("parse", "String", 20),
    ]


def test_tsx_components_imports_and_jsx_use() -> None:
    parsed = parse("web/App.tsx")
    assert symbols(parsed) == [("ProductRow", "function", 4, 6), ("App", "function", 8, 12)]
    assert [(i.module, i.name, i.alias, i.line) for i in parsed.imports] == [
        ("react", "memo", "memo", 1),
        ("@/lib", "ShopClient", "ShopClient", 2),
        ("@/lib", "parse", "parseProducts", 2),
    ]
    assert calls(parsed) == [
        (None, "memo", 4),
        ("App", "ShopClient", 9),
        ("App", "parseProducts", 10),
        ("App", "ProductRow", 11),
    ]


def test_reexports_and_require() -> None:
    reexport = parse("web/lib/index.ts").imports
    assert [(i.module, i.name, i.alias, i.reexport) for i in reexport] == [
        ("./client.js", "default", "ShopClient", True),
        ("./client.js", "parse", "parse", True),
    ]
    legacy = parse("web/legacy.js")
    assert [(i.module, i.name, i.alias) for i in legacy.imports] == [("./App", "App", "App")]
    assert ("render", "App", 4) in calls(legacy)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('import * as ns from "x";', [("x", "*", "ns")]),
        ('import d, { a } from "x";', [("x", "default", "d"), ("x", "a", "a")]),
        ('import "x";', [("x", None, None)]),
        ('const y = require("x");', [("x", None, "y")]),
        ('export * from "x";', [("x", "*", None)]),
        ('const z = () => import("x");', [("x", None, None)]),
    ],
)
def test_javascript_import_forms(source: str, expected: list) -> None:
    assert [(i.module, i.name, i.alias) for i in parse_source("a.js", source).imports] == expected


def test_javascript_with_syntax_errors_keeps_what_was_understood() -> None:
    parsed = parse_source("a.js", "function ok() { return 1; }\nfunction bad( {{{\n")
    assert [s.qualname for s in parsed.symbols][:1] == ["ok"]
    assert parsed.error is not None
