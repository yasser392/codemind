from pathlib import Path

from app.retrieval.embeddings import FakeEmbedder
from app.retrieval.vectors import VectorIndex


def test_store_search_and_drop(tmp_path: Path) -> None:
    embedder = FakeEmbedder()
    index = VectorIndex(tmp_path / "qdrant")
    texts = {"a": "round the price", "b": "load products from the api", "c": "parse json data"}
    ids = {
        "a": "00000000-0000-0000-0000-00000000000a",
        "b": "00000000-0000-0000-0000-00000000000b",
        "c": "00000000-0000-0000-0000-00000000000c",
    }
    index.create("col1", embedder.dimension)
    index.add("col1", [ids[k] for k in texts], embedder.embed(list(texts.values())))
    hits = index.search("col1", embedder.embed_query("price rounding"), limit=2)
    assert hits[0][0] == ids["a"]
    assert -1.0 <= hits[0][1] <= 1.0
    assert index.collections() == ["col1"]
    index.drop("col1")
    assert index.collections() == []
    index.close()


def test_fake_embedder_is_deterministic() -> None:
    first = FakeEmbedder().embed(["load products"])
    assert first == FakeEmbedder().embed(["load products"])
    assert len(first[0]) == FakeEmbedder().dimension
