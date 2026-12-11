"""Mock vector database — org-scoped in-memory store.

Mirrors the vector-store contract conceptually: org-partitioned
collections, metadata-only payloads, post-retrieval authorization is the
caller's job (this mock returns candidates; it does not authorize).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class MockVectorRecord:
    record_id: str
    organization_id: str
    vector: list[float]
    metadata: dict = field(default_factory=dict)


class MockVectorStore:
    def __init__(self) -> None:
        self._records: list[MockVectorRecord] = []

    @staticmethod
    def embed(text: str) -> list[float]:
        """Deterministic 8-dim 'embedding' — a hash projection, not a model."""
        digest = hashlib.sha256(text.encode()).digest()
        return [b / 255.0 for b in digest[:8]]

    def upsert(self, record: MockVectorRecord) -> None:
        self._records = [r for r in self._records if r.record_id != record.record_id]
        self._records.append(record)

    def query(
        self,
        *,
        organization_id: str,
        vector: list[float],
        limit: int = 10,
    ) -> list[MockVectorRecord]:
        """Cosine-similarity search restricted to the caller's organization."""
        scored = []
        for r in self._records:
            if r.organization_id != organization_id or len(r.vector) != len(vector):
                continue
            dot = sum(a * b for a, b in zip(r.vector, vector, strict=True))
            na = sum(a * a for a in r.vector) ** 0.5 or 1.0
            nb = sum(b * b for b in vector) ** 0.5 or 1.0
            scored.append((dot / (na * nb), r))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [r for _, r in scored[:limit]]
