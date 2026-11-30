"""Tamper-evident security audit framework (Phase 2, step S7).

This module is the *integrity layer* for security audit records. It does NOT
replace Codex's central EventManager — it consumes/complements it: domain
modules emit events to their own sinks; this logger produces chained,
verifiable audit entries for the security-relevant subset.

Integrity model (see security/audit/INTEGRITY.md):
- Each audit entry is hashed together with the previous entry's hash
  (per-organization SHA-256 chain; optional HMAC key for keyed chains).
- Tampering with any stored entry breaks every subsequent hash -> detected
  by IntegrityVerifier.
- TAMPER-EVIDENT, not tamper-PROOF: an attacker who can rewrite the whole
  chain and knows the algorithm can recompute it. The HMAC key (when
  configured) prevents offline recomputation; durable/WORM storage is the
  complementary control and is Codex-owned (CR-1).
- Records are minimized: refs, codes, hashes — never credentials, tokens,
  prompts or payloads.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from security.audit.integrity_verifier import IntegrityReport

# -- event schema ---------------------------------------------------------------

class AuditCategory(str, Enum):
    IDENTITY_LIFECYCLE = "identity.lifecycle"       # registration, suspension, revocation
    AUTHENTICATION = "authn.decision"               # auth success/failure
    AUTHORIZATION = "authz.decision"                # allow/deny/approval_required
    PERMISSION = "permission.change"                # grant/revoke/restrict/inherit
    POLICY = "policy.update"                        # propose/approve/activate
    MCP_TOOL = "mcp.tool_request"                   # invocation + review submission
    APPROVAL = "approval.decision"                  # human approve/reject/consume
    TRUST = "trust.assessment"                      # score/class/adjustment
    INTEGRITY = "audit.integrity"                   # chain verification failures


class AuditDecision(BaseModel):
    """Authorization-relevant outcome attached to an event."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    outcome: str = Field(min_length=1, max_length=32)   # allow|deny|approval_required|...|
    policy_version: str | None = None
    reason_codes: tuple[str, ...] = ()


class AuditEvent(BaseModel):
    """Structured, minimized audit record. ``extra="forbid"`` makes it
    structurally impossible to smuggle credentials/payloads into the schema."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_id: UUID
    organization_id: UUID
    occurred_at: datetime
    category: AuditCategory
    action: str = Field(min_length=1, max_length=128)
    actor_kind: str = Field(min_length=1, max_length=16)
    actor_ref: UUID
    resource_type: str | None = Field(default=None, max_length=64)
    resource_id: str | None = Field(default=None, max_length=256)
    request_id: UUID | None = None
    correlation_id: UUID | None = None
    decision: AuditDecision | None = None
    approval_ref: UUID | None = None
    subject_ref: UUID | None = None
    detail: str = Field(default="", max_length=256)
    # Integrity fields (set by logger):
    sequence: int = Field(ge=0)
    prev_hash: str = ""
    entry_hash: str = ""


# -- canonical hashing ------------------------------------------------------------

def _canonical(event: AuditEvent) -> bytes:
    """Deterministic JSON of the integrity-relevant fields."""
    data = event.model_dump(mode="json")
    for k in ("sequence", "prev_hash", "entry_hash"):
        data.pop(k, None)
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def compute_entry_hash(event: AuditEvent, prev_hash: str,
                       hmac_key: bytes | None = None) -> str:
    """entry_hash = H( prev_hash || canonical(event) ). With hmac_key, HMAC-SHA256."""
    payload = prev_hash.encode() + _canonical(event)
    if hmac_key:
        return "hmac-sha256:" + hmac.new(hmac_key, payload,
                                         hashlib.sha256).hexdigest()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


# -- storage port -------------------------------------------------------------------

class AuditStore(Protocol):
    """Append-only audit storage. Implementations must reject updates/deletes
    of existing entries (append-only semantics); the in-memory adapter
    enforces this by never overwriting."""
    async def append(self, event: AuditEvent) -> None: ...
    async def chain_for(self, org: UUID) -> list[AuditEvent]: ...
    async def get(self, org: UUID, event_id: UUID) -> AuditEvent | None: ...
    async def latest_sequence(self, org: UUID) -> int: ...


class InMemoryAuditStore:
    """Deterministic dev/test store. Append-only enforced in code; durable
    storage is Codex-owned (CR-1)."""

    def __init__(self) -> None:
        self._events: dict[tuple[UUID, UUID], AuditEvent] = {}
        self._chains: dict[UUID, list[UUID]] = {}

    async def append(self, event: AuditEvent) -> None:
        key = (event.organization_id, event.event_id)
        if key in self._events:
            raise ValueError("audit entries are append-only")
        self._events[key] = event
        self._chains.setdefault(event.organization_id, []).append(event.event_id)

    async def chain_for(self, org: UUID) -> list[AuditEvent]:
        return [self._events[(org, eid)]
                for eid in self._chains.get(org, [])]

    async def get(self, org: UUID, event_id: UUID) -> AuditEvent | None:
        return self._events.get((org, event_id))

    async def latest_sequence(self, org: UUID) -> int:
        chain = await self.chain_for(org)
        return max((e.sequence for e in chain), default=-1)


class AuditIntegritySink(Protocol):
    """Called when integrity verification fails. Implementations alert/NAC."""
    async def report(self, report: IntegrityReport) -> None: ...


class NullAuditIntegritySink:
    async def report(self, report: IntegrityReport) -> None:
        return None


# -- logger ---------------------------------------------------------------------------

class AuditLogger:
    """Appends integrity-chained audit events.

    Sequence numbers are per-organization and gapless; each entry binds the
    previous entry's hash. ``hmac_key`` (bytes) upgrades the chain to keyed
    HMAC-SHA256 — recommended whenever the store is writable by others.
    """

    def __init__(self, store: AuditStore | None = None,
                 hmac_key: bytes | None = None) -> None:
        self._store = store if store is not None else InMemoryAuditStore()
        self._key = hmac_key
        self._locks: dict[UUID, Any] = {}

    @property
    def store(self) -> AuditStore:
        return self._store

    async def log(self, *, organization_id: UUID, category: AuditCategory,
                  action: str, actor_kind: str, actor_ref: UUID,
                  resource_type: str | None = None,
                  resource_id: str | None = None,
                  request_id: UUID | None = None,
                  correlation_id: UUID | None = None,
                  decision: AuditDecision | None = None,
                  approval_ref: UUID | None = None,
                  subject_ref: UUID | None = None,
                  detail: str = "") -> AuditEvent:
        # Per-org serialization keeps sequence+chain consistent.
        import asyncio
        lock = self._locks.setdefault(organization_id, asyncio.Lock())
        async with lock:
            chain = await self._store.chain_for(organization_id)
            prev_hash = chain[-1].entry_hash if chain else "GENESIS"
            seq = (chain[-1].sequence + 1) if chain else 0
            event = AuditEvent(
                event_id=uuid4(), organization_id=organization_id,
                occurred_at=datetime.now(UTC), category=category,
                action=action, actor_kind=actor_kind, actor_ref=actor_ref,
                resource_type=resource_type, resource_id=resource_id,
                request_id=request_id, correlation_id=correlation_id,
                decision=decision, approval_ref=approval_ref,
                subject_ref=subject_ref, detail=detail[:256],
                sequence=seq, prev_hash=prev_hash)
            chained = event.model_copy(update={
                "entry_hash": compute_entry_hash(event, prev_hash, self._key)})
            await self._store.append(chained)
            return chained
