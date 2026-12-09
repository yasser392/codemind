from pathlib import Path

import pytest

from app.retrieval import embeddings
from app.retrieval.embeddings import EmbeddingService


def test_a_failed_model_load_is_not_retried_on_every_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = []

    def failing(*args: object, **kwargs: object) -> None:
        attempts.append(1)
        raise OSError("no network")

    monkeypatch.setattr(embeddings, "FastEmbedder", failing)
    service = EmbeddingService("fastembed", "some/model", tmp_path)
    assert service.load() is None
    assert service.load() is None
    assert len(attempts) == 1
    assert service.error is not None and "some/model" in service.error

    monkeypatch.setattr(embeddings, "RETRY_AFTER_SECONDS", 0)
    service.load()
    assert len(attempts) == 2
