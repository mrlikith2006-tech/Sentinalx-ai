"""Synthetic entity builders — organizations through audit records.

Every builder returns a plain dict in the *shape* of the relevant service
contract. All values are fictional: generated UUIDs, reserved example
domains, synthetic license tags. No real credentials, personal data,
prompts, or confidential documents — ever.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

SYNTHETIC_LICENSE = "LicenseRef-SentinelAI-Synthetic-1.0"

# Well-known fictional values — safe to appear in fixtures and logs.
EXAMPLE_DOMAIN = "example.com"
SYNTHETIC_CONTENT = "synthetic placeholder text — not real data"


# Fixed synthetic epoch — fixtures must be deterministic, so timestamps
# are constant rather than wall-clock. Clearly synthetic, UTC-based.
_SYNTHETIC_EPOCH = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)


def _now() -> str:
    return _SYNTHETIC_EPOCH.isoformat()


def _later(seconds: int = 3600) -> str:
    return (_SYNTHETIC_EPOCH + timedelta(seconds=seconds)).isoformat()


def _digest(label: str) -> str:
    return hashlib.sha256(f"sentinelai-x-synthetic:{label}".encode()).hexdigest()


def _default_uuid() -> uuid.UUID:
    """Deterministic default ID derived from the calling builder's name.

    Builders called with no arguments must return identical results, so
    IDs default to a stable UUID derived from the builder function name
    rather than ``uuid4()``. Pass explicit IDs for multiple instances.
    """
    import inspect

    label = inspect.currentframe().f_back.f_code.co_name  # type: ignore[union-attr]
    return uuid.UUID(_digest(f"default-id:{label}")[:32])


def _id(prefix: str, seed: uuid.UUID | str) -> str:
    return f"{prefix}-{_digest(str(seed))[:12]}"


# ---------------------------------------------------------------------------
# Tenancy and identity
# ---------------------------------------------------------------------------


def make_organization(*, org_id: uuid.UUID | None = None, slug: str = "acme-synth") -> dict:
    oid = org_id or _default_uuid()
    return {
        "organization_id": str(oid),
        "slug": slug,
        "display_name": f"Synthetic Org {oid.hex[:8]}",
        "status": "active",
        "data_classification_ceiling": "internal",
        "created_at": _now(),
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }


def make_user(
    *,
    user_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    role: str = "member",
) -> dict:
    """Synthetic human user — display identity only, no credentials."""
    uid = user_id or _default_uuid()
    return {
        "user_id": str(uid),
        "organization_id": str(org_id or _default_uuid()),
        "display_name": f"Synthetic User {uid.hex[:8]}",
        "email": f"user-{uid.hex[:8]}@{EXAMPLE_DOMAIN}",
        "role": role,
        "status": "active",
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }


def make_virtual_agent(
    *,
    agent_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
) -> dict:
    """Synthetic virtual-agent registry entry (capabilities, not grants)."""
    aid = agent_id or _default_uuid()
    oid = org_id or _default_uuid()
    return {
        "agent_id": str(aid),
        "agent_ref": f"agent-{aid.hex[:12]}",
        "organization_id": str(oid),
        "name": f"Synthetic Agent {aid.hex[:8]}",
        "kind": "virtual",
        "capabilities": ["inference.submit", "events.read"],
        "status": "active",
        "version": 1,
        "synthetic": True,
    }


def make_agent_identity(
    *,
    agent_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    role: str = "analytics-agent",
) -> dict:
    """Synthetic verified-principal shape (identity fields only)."""
    aid = agent_id or _default_uuid()
    oid = org_id or _default_uuid()
    return {
        "agent_ref": f"agent-{aid.hex[:12]}",
        "agent_id": str(aid),
        "organization_id": str(oid),
        "principal_kind": "agent",
        "roles": [role],
        "scopes": ["inference.submit", "events.read"],
        "credential_ref": f"cred-{_digest(str(aid))[:16]}",
        "token_id": f"jti-{_digest(str(aid) + ':jti')[:16]}",
        "session_valid": True,
        "issued_at": _now(),
        "expires_at": _later(),
        "synthetic": True,
    }


def make_agent_permissions(
    *,
    org_id: uuid.UUID | None = None,
    subject_ref: str = "agent-synthetic-01",
) -> dict:
    """Synthetic scoped permission grant set for an agent subject."""
    oid = org_id or _default_uuid()
    return {
        "organization_id": str(oid),
        "subject_ref": subject_ref,
        "grants": [
            {"action": "inference.submit", "resource_type": "model", "resource_id": "*"},
            {"action": "events.read", "resource_type": "event", "resource_id": "*"},
        ],
        "restrictions": [],
        "expires_at": _later(7200),
        "synthetic": True,
    }


def make_agent_session(
    *,
    session_id: uuid.UUID | None = None,
    agent_ref: str = "agent-synthetic-01",
    org_id: uuid.UUID | None = None,
    ttl_seconds: int = 900,
) -> dict:
    """Synthetic agent session record — opaque token reference only."""
    sid = session_id or _default_uuid()
    return {
        "session_id": str(sid),
        "agent_ref": agent_ref,
        "organization_id": str(org_id or _default_uuid()),
        "token_ref": f"sess-{_digest(str(sid))[:16]}",
        "scopes": ["inference.submit", "events.read"],
        "created_at": _now(),
        "expires_at": _later(ttl_seconds),
        "revoked": False,
        "synthetic": True,
    }


def make_security_policy(
    *,
    policy_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    version: str = "1.0.0",
) -> dict:
    """Synthetic policy document — rules are illustrative, not enforced."""
    pid = policy_id or _default_uuid()
    return {
        "policy_id": str(pid),
        "policy_ref": f"policy-{pid.hex[:12]}",
        "organization_id": str(org_id or _default_uuid()),
        "version": version,
        "rules": [
            {
                "id": "syn-allow-inference",
                "effect": "allow",
                "action": "inference.submit",
                "resource_type": "model",
            },
            {
                "id": "syn-deny-external-alias",
                "effect": "deny",
                "action": "*",
                "when": {"request.alias_in": ["external"]},
            },
        ],
        "status": "active",
        "synthetic": True,
    }


def make_approval_request(
    *,
    approval_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    requester_ref: str = "agent-synthetic-01",
    state: str = "pending",
) -> dict:
    """Synthetic human-approval record (bound, single-use shape)."""
    aid = approval_id or _default_uuid()
    oid = org_id or _default_uuid()
    return {
        "approval_id": str(aid),
        "organization_id": str(oid),
        "requester_ref": requester_ref,
        "action": "tools.invoke",
        "resource_type": "mcp_tool",
        "resource_id": "synthetic-tool",
        "request_hash": _digest(str(aid)),
        "policy_version": "1.0.0",
        "context_version": 1,
        "state": state,
        "assigned_reviewer_ref": "reviewer-synthetic-01",
        "reason": "synthetic approval fixture",
        "created_at": _now(),
        "expires_at": _later(1800),
        "version": 1,
        "synthetic": True,
    }


# ---------------------------------------------------------------------------
# Knowledge and audit
# ---------------------------------------------------------------------------


def make_document(
    *,
    doc_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    classification: str = "internal",
) -> dict:
    """Synthetic document metadata — content is a short synthetic string."""
    did = doc_id or _default_uuid()
    return {
        "document_id": str(did),
        "organization_id": str(org_id or _default_uuid()),
        "title": f"Synthetic Document {did.hex[:8]}",
        "classification": classification,
        "content_sha256": _digest(str(did)),
        "content": SYNTHETIC_CONTENT,
        "source": "synthetic-fixture",
        "created_at": _now(),
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }


def make_knowledge_document(
    *,
    doc_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    classification: str = "internal",
    collection: str = "synthetic-corpus",
) -> dict:
    """Synthetic knowledge document with retrieval-oriented metadata."""
    base = make_document(doc_id=doc_id, org_id=org_id, classification=classification)
    base.update(
        {
            "collection": collection,
            "chunk_count": 3,
            "language": "en",
            "source_trust_tier": "synthetic",
            "embedding_dim": 8,
        }
    )
    return base


def make_audit_record(
    *,
    record_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    actor_ref: str = "agent-synthetic-01",
    action: str = "inference.submit",
    sequence: int = 0,
) -> dict:
    """Synthetic append-only audit entry — metadata only, hash-chained shape."""
    rid = record_id or _default_uuid()
    oid = org_id or _default_uuid()
    payload = {
        "actor_ref": actor_ref,
        "action": action,
        "resource_type": "model",
        "resource_id": "synthetic-model",
        "organization_id": str(oid),
        "occurred_at": _now(),
        "result": "success",
    }
    return {
        "record_id": str(rid),
        "organization_id": str(oid),
        "sequence": sequence,
        "event_hash": _digest(f"{oid}:{sequence}:{rid}"),
        "prev_hash": _digest(f"prev:{oid}:{sequence}"),
        "actor_ref": actor_ref,
        "action": action,
        "detail": payload,
        "synthetic": True,
    }


def make_security_event(
    *,
    event_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    kind: str = "inference.completed",
) -> dict:
    """Synthetic security-event envelope (metadata only, no payloads)."""
    eid = event_id or _default_uuid()
    return {
        "event_id": str(eid),
        "schema_version": "1.0.0",
        "organization_id": str(org_id or _default_uuid()),
        "kind": kind,
        "occurred_at": _now(),
        "correlation_id": str(uuid.UUID(_digest(f"corr:{eid}")[:32])),
        "producer": "tests.fixtures.synthetic",
        "synthetic": True,
    }
