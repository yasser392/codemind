from pathlib import Path

from app.parsing.registry import parse_source
from app.retrieval.chunking import Chunk, chunk_file

FIXTURE = Path(__file__).parent / "fixtures/sample_repo"


def chunks_for(path: str, text: str | None = None, **options: int) -> list[Chunk]:
    text = text if text is not None else (FIXTURE / path).read_text()
    return chunk_file(path, text, parse_source(path, text), **options)


def spans(chunks: list[Chunk]) -> list[tuple[str | None, str, int, int]]:
    return [(c.symbol, c.symbol_type, c.start_line, c.end_line) for c in chunks]


def test_one_chunk_per_function_and_method_plus_class_headers() -> None:
    assert spans(chunks_for("pyapp/models.py")) == [
        (None, "module", 1, 4),
        ("Entity", "class", 7, 9),
        ("Entity.key", "method", 10, 11),
        ("Entity.kind", "method", 13, 14),
        ("Product", "class", 17, 23),
        ("Product.kind", "method", 24, 25),
        ("Product.to_json", "method", 27, 28),
    ]


def test_chunk_text_starts_with_location_and_docstring() -> None:
    chunk = next(c for c in chunks_for("pyapp/pricing.py") if c.symbol == "apply_discount")
    assert chunk.text.splitlines()[:2] == [
        "pyapp/pricing.py",
        "function apply_discount: def apply_discount(price: float, rate: float) -> float",
    ]
    assert "return r.round_price(price * (1 - rate))" in chunk.text
    assert chunk.graph_node_id == "sym:pyapp/pricing.py::apply_discount"
    assert chunk.imports == ["pyapp", "pyapp.utils"]


def test_class_chunk_lists_methods_without_their_bodies() -> None:
    chunk = next(c for c in chunks_for("pyapp/models.py") if c.symbol == "Product")
    assert "methods: kind, to_json" in chunk.text
    assert "json.dumps" not in chunk.text


def test_long_functions_are_split_with_overlap() -> None:
    body = "".join(f"    x{i} = {i}\n" for i in range(130))
    chunks = chunks_for("big.py", f"def big():\n{body}", max_lines=60, overlap=10)
    assert spans(chunks) == [
        ("big", "function", 1, 60),
        ("big", "function", 51, 110),
        ("big", "function", 101, 131),
    ]
    assert "part 2 of 3" in chunks[1].text


def test_markdown_is_split_by_heading() -> None:
    assert spans(chunks_for("README.md")) == [(None, "doc", 1, 4), (None, "doc", 5, 7)]


def test_files_without_symbols_become_file_chunks() -> None:
    assert spans(chunks_for("tsconfig.json")) == [(None, "file", 1, 7)]
    assert chunks_for("empty.py", "\n\n") == []


def test_ids_are_stable() -> None:
    first = [c.id for c in chunks_for("pyapp/pricing.py")]
    assert first == [c.id for c in chunks_for("pyapp/pricing.py")]
    assert len(set(first)) == len(first)
