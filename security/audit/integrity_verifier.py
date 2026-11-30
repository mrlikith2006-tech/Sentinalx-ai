"""Audit chain integrity verification (Phase 2, step S7).

Recomputes the per-organization hash chain and reports the first point of
tampering. Verification is read-only and safe to run continuously.
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from security.audit.audit_logger import (
    AuditStore,
    InMemoryAuditStore,
    NullAuditIntegritySink,
    compute_entry_hash,
)


class IntegrityStatus(str, Enum):
    VALID = "valid"
    TAMPERED = "tampered"
    GAP = "gap"
    EMPTY = "empty"


class IntegrityReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    organization_id: UUID
    status: IntegrityStatus
    checked_events: int
    first_bad_sequence: int | None = None
    reason: str = ""
    verified_at: datetime
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in (IntegrityStatus.VALID, IntegrityStatus.EMPTY)


class IntegrityVerifier:
    """Verifies hash-chain integrity for one or all organizations.

    Checks, per org chain (ordered by sequence):
    1. sequence numbers are gapless from 0,
    2. prev_hash links correctly,
    3. entry_hash recomputes exactly (detects content tampering).
    """

    def __init__(self, store: AuditStore | None = None,
                 hmac_key: bytes | None = None,
                 sink: AuditIntegritySink | None = None) -> None:
        self._store = store if store is not None else InMemoryAuditStore()
        self._key = hmac_key
        self._sink = sink if sink is not None else NullAuditIntegritySink()

    async def verify_org(self, organization_id: UUID) -> IntegrityReport:
        chain = sorted(await self._store.chain_for(organization_id),
                       key=lambda e: e.sequence)
        now = datetime.now(UTC)
        if not chain:
            return IntegrityReport(organization_id=organization_id,
                                   status=IntegrityStatus.EMPTY,
                                   checked_events=0, verified_at=now)
        expected_prev = "GENESIS"
        for expected_seq, event in enumerate(chain):
            if event.sequence != expected_seq:
                return await self._bad(organization_id, IntegrityStatus.GAP,
                                       event.sequence, "sequence_gap",
                                       f"expected {expected_seq}", now)
            if event.prev_hash != expected_prev:
                return await self._bad(organization_id, IntegrityStatus.TAMPERED,
                                       event.sequence, "broken_link",
                                       "prev_hash mismatch", now)
            recomputed = compute_entry_hash(
                event.model_copy(update={"prev_hash": event.prev_hash}),
                event.prev_hash, self._key)
            # entry_hash covers canonical fields only; recompute on stored event
            # minus chain fields.
            if event.entry_hash != recomputed:
                return await self._bad(organization_id, IntegrityStatus.TAMPERED,
                                       event.sequence, "hash_mismatch",
                                       "entry content modified", now)
            expected_prev = event.entry_hash
        report = IntegrityReport(organization_id=organization_id,
                                 status=IntegrityStatus.VALID,
                                 checked_events=len(chain), verified_at=now)
        return report

    async def verify_all(self, organization_ids: list[UUID]
                         ) -> list[IntegrityReport]:
        reports = []
        for org in organization_ids:
            reports.append(await self.verify_org(org))
        return reports

    async def _bad(self, org: UUID, status: IntegrityStatus, seq: int,
                   reason: str, detail: str, now: datetime) -> IntegrityReport:
        report = IntegrityReport(
            organization_id=org, status=status, checked_events=0,
            first_bad_sequence=seq, reason=reason, verified_at=now,
            detail=detail)
        await self._sink.report(report)
        return report


# Re-export for type checkers
from security.audit.audit_logger import AuditIntegritySink
