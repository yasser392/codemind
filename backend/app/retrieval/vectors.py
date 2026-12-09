"""Embedded Qdrant. One collection per analysis; calls are serialized because the local
client is not built for concurrent use."""

import threading
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams


class VectorIndex:
    def __init__(self, path: Path, url: str | None = None) -> None:
        if url:
            # A Qdrant server (docker compose --profile qdrant), for larger collections.
            self._client = QdrantClient(url=url, timeout=30)
        else:
            path.mkdir(parents=True, exist_ok=True)
            self._client = QdrantClient(path=str(path), force_disable_check_same_thread=True)
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self._client.close()

    def create(self, name: str, dimension: int) -> None:
        with self._lock:
            if self._client.collection_exists(name):
                self._client.delete_collection(name)
            self._client.create_collection(
                name, vectors_config=VectorParams(size=dimension, distance=Distance.COSINE)
            )

    def add(self, name: str, ids: list[str], vectors: list[list[float]]) -> None:
        points = [PointStruct(id=i, vector=v) for i, v in zip(ids, vectors, strict=True)]
        with self._lock:
            for start in range(0, len(points), 512):
                self._client.upsert(name, points=points[start : start + 512], wait=True)

    def search(self, name: str, vector: list[float], limit: int) -> list[tuple[str, float]]:
        with self._lock:
            if not self._client.collection_exists(name):
                return []
            hits = self._client.query_points(name, query=vector, limit=limit).points
        return [(str(hit.id), float(hit.score)) for hit in hits]

    def drop(self, name: str) -> None:
        with self._lock:
            if self._client.collection_exists(name):
                self._client.delete_collection(name)

    def collections(self) -> list[str]:
        with self._lock:
            return sorted(c.name for c in self._client.get_collections().collections)
