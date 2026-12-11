"""Mock RAG retrieval — org-scoped synthetic corpus search.

Returns scored synthetic document hits filtered by organization. Retrieval
is never authorization: callers must still enforce access decisions.
Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockRetrievedHit:
    record_id: str
    document_id: str
    score: float
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MockRetrievalResult(MockResult):
    organization_id: str = ""
    query_digest: str = ""
    hits: tuple[MockRetrievedHit, ...] = ()
    truncated: bool = False


class MockRagService(OutcomeMixin):
    service_name = "mock-rag"

    def __init__(self, corpus_size: int = 20, **kwargs) -> None:
        super().__init__(**kwargs)
        self._corpus_size = corpus_size

    def retrieve(
        self,
        *,
        organization_id: str,
        query: str,
        limit: int = 5,
        outcome: MockOutcome | str | None = None,
    ) -> MockRetrievalResult:
        import hashlib

        resolved = self._resolve(outcome)
        digest = hashlib.sha256(query.encode()).hexdigest()[:16]
        if resolved == MockOutcome.MISSING_DATA:
            return MockRetrievalResult(
                service=self.service_name, outcome=resolved,
                organization_id=organization_id, query_digest=digest,
            )
        hits = tuple(
            MockRetrievedHit(
                record_id=f"vec-{hashlib.sha256(f'{organization_id}:{query}:{i}'.encode()).hexdigest()[:12]}",
                document_id=f"doc-{hashlib.sha256(f'{organization_id}:{i}'.encode()).hexdigest()[:12]}",
                score=round(0.9 - 0.08 * i, 4),
                metadata={"classification": "internal", "synthetic": True},
            )
            for i in range(min(limit, self._corpus_size))
        )
        return MockRetrievalResult(
            service=self.service_name, outcome=resolved,
            organization_id=organization_id, query_digest=digest,
            hits=hits, truncated=self._corpus_size > limit,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
