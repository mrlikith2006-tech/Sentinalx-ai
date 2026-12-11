"""Synthetic fixture builders for the centralized acceptance suite.

Every builder returns plain dicts in the *shape* of the frozen v1 contracts
(field names only — full schema validation remains the contract owner's
gate). All values are fictional: reserved example domains, generated UUIDs,
no real prompts, credentials, or personal data.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

SYNTHETIC_LICENSE = "LicenseRef-SentinelAI-Synthetic-1.0"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _digest(label: str) -> str:
    return hashlib.sha256(f"sentinelai-x-synthetic:{label}".encode()).hexdigest()


def make_organization(*, org_id: uuid.UUID | None = None, slug: str = "acme-synth") -> dict:
    """Synthetic tenant record."""
    oid = org_id or uuid.uuid4()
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


def make_agent_identity(
    *,
    agent_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    role: str = "analytics-agent",
) -> dict:
    """Synthetic verified-principal shape (identity fields only)."""
    aid = agent_id or uuid.uuid4()
    oid = org_id or uuid.uuid4()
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
        "expires_at": _now(),
        "synthetic": True,
    }


def make_document(
    *,
    doc_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    classification: str = "internal",
) -> dict:
    """Synthetic document metadata — content is a short synthetic string."""
    did = doc_id or uuid.uuid4()
    return {
        "document_id": str(did),
        "organization_id": str(org_id or uuid.uuid4()),
        "title": f"Synthetic Document {did.hex[:8]}",
        "classification": classification,
        "content_sha256": _digest(str(did)),
        "content": "synthetic placeholder text — not real data",
        "source": "synthetic-fixture",
        "created_at": _now(),
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }


def make_security_event(
    *,
    event_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    kind: str = "inference.completed",
) -> dict:
    """Synthetic security-event envelope (metadata only, no payloads)."""
    eid = event_id or uuid.uuid4()
    return {
        "event_id": str(eid),
        "schema_version": "1.0.0",
        "organization_id": str(org_id or uuid.uuid4()),
        "kind": kind,
        "occurred_at": _now(),
        "correlation_id": str(uuid.uuid4()),
        "producer": "tests.fixtures.synthetic",
        "synthetic": True,
    }
