"""Access management for vector retrieval — independent of similarity.

Access control is enforced twice:
1. At query time via Qdrant metadata filters (org isolation + payload ACLs).
2. After retrieval, per-document permission is *independently verified* through
   the authorization port before any content reference is returned.

Similarity score and collection name are never treated as authorization.
Only metadata (hashes, counts, codes) may appear in reports/events.
"""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from backend.contracts.gateway import Check, Identity

# Payload keys that must never appear in vector payloads (raw content/PII).
FORBIDDEN_PAYLOAD_KEYS = frozenset({
    "text", "content", "prompt", "answer", "body", "raw", "secret", "password",
    "email", "phone", "ssn", "token",
})

REQUIRED_PAYLOAD_KEYS = ("org_id", "doc_ref", "doc_version", "embedding_version",
                         "text_sha256", "classification", "purposes", "indexed_at")


@dataclass(frozen=True)
class RetrievalDecision:
    permitted: bool
    reason: str
    doc_ref: UUID | None = None


class VectorAccessManager:
    """Validates payload schema and performs independent per-document checks."""

    def __init__(self, authorize: Callable[[Identity, str, UUID], Awaitable[Check]]):
        self._authorize = authorize

    # ---------- payload validation ----------

    @staticmethod
    def validate_payload(payload: dict[str, Any], organization_id: UUID) -> tuple[bool, str]:
        """Embedding metadata validation. Rejects raw-content keys and
        cross-organization payloads before they reach the index."""
        if not isinstance(payload, dict):
            return False, "payload_not_object"
        leaked = FORBIDDEN_PAYLOAD_KEYS & {str(k).lower() for k in payload}
        if leaked:
            return False, "forbidden_payload_keys"
        missing = [k for k in REQUIRED_PAYLOAD_KEYS if k not in payload]
        if missing:
            return False, "missing_payload_keys"
        if str(payload.get("org_id")) != str(organization_id):
            return False, "org_mismatch"
        text_sha = payload.get("text_sha256")
        if not (isinstance(text_sha, str) and len(text_sha) == 64
                and all(c in "0123456789abcdef" for c in text_sha)):
            return False, "invalid_text_digest"
        purposes = payload.get("purposes")
        if not (isinstance(purposes, (list, tuple)) and purposes
                and all(isinstance(p, str) and 0 < len(p) <= 64 for p in purposes)):
            return False, "invalid_purposes"
        return True, "ok"

    # ---------- query filter construction ----------

    @staticmethod
    def org_collection_name(organization_id: UUID) -> str:
        return f"org_{organization_id}"

    @staticmethod
    def base_filter(organization_id: UUID, extra: list | None = None) -> dict:
        """Qdrant filter: org equality is mandatory and non-negotiable."""
        must = [{"key": "org_id", "match": {"value": str(organization_id)}}]
        if extra:
            must.extend(extra)
        return {"must": must}

    @staticmethod
    def purpose_filter(purpose: str) -> dict:
        return {"key": "purposes", "match": {"any": [purpose]}}

    @staticmethod
    def classification_ceiling(max_class: str) -> dict:
        """Restrict to classifications at or below the caller's clearance.
        Rank order mirrors the privacy engine: PUBLIC < INTERNAL < CONFIDENTIAL
        < RESTRICTED < UNKNOWN."""
        rank = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2,
                "RESTRICTED": 3, "UNKNOWN": 3}
        ceiling = rank.get(max_class, 3)
        allowed = [c for c, r in rank.items() if r <= ceiling]
        return {"key": "classification", "match": {"any": allowed}}

    # ---------- independent post-retrieval verification ----------

    async def verify_points(self, identity: Identity,
                            points: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        """Independently authorize every distinct document before its content
        reference may be returned. Denied/invalid points are dropped; only a
        count of denials is reported — never payloads."""
        permitted: list[dict[str, Any]] = []
        denied = 0
        seen: dict[UUID, bool] = {}
        for point in points:
            payload = point.get("payload") or {}
            ok, _ = self.validate_payload(payload, identity.organization_id)
            if not ok:
                denied += 1
                continue
            doc_ref = UUID(str(payload["doc_ref"]))
            if doc_ref not in seen:
                try:
                    grant = Check.model_validate(await self._authorize(
                        identity, "rag.documents.read", doc_ref))
                    seen[doc_ref] = bool(grant.permitted)
                except Exception:
                    seen[doc_ref] = False
            if seen[doc_ref]:
                permitted.append(point)
            else:
                denied += 1
        return permitted, denied
