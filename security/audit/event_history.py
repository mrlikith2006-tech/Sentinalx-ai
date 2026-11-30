"""Audit history retrieval, export and retention (Phase 2, step S7).

Read-side helpers over the append-only store. Export produces JSONL —
minimized records only, safe to hand to SIEM pipelines.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from security.audit.audit_logger import (
    AuditCategory,
    AuditEvent,
    AuditStore,
    InMemoryAuditStore,
)

DEFAULT_RETENTION_DAYS = 365
MAX_EXPORT_EVENTS = 10_000


class RetentionPolicy(BaseModel):
    """Retention configuration. Enforcement (deletion) is a storage-owner
    concern; this records the policy and flags expired records on export."""
    model_config = ConfigDict(frozen=True)
    retention_days: int = Field(default=DEFAULT_RETENTION_DAYS, ge=1)
    categories: tuple[AuditCategory, ...] = ()   # empty = all categories

    def covers(self, category: AuditCategory) -> bool:
        return not self.categories or category in self.categories


class AuditHistoryQuery(BaseModel):
    model_config = ConfigDict(frozen=True)
    organization_id: UUID
    category: AuditCategory | None = None
    actor_ref: UUID | None = None
    subject_ref: UUID | None = None
    action_prefix: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    limit: int = 500


class EventHistory:
    """Queryable, exportable view over audit records."""

    def __init__(self, store: AuditStore | None = None,
                 retention: RetentionPolicy | None = None) -> None:
        self._store = store if store is not None else InMemoryAuditStore()
        self._retention = retention or RetentionPolicy()

    @property
    def store(self) -> AuditStore:
        return self._store

    @property
    def retention(self) -> RetentionPolicy:
        return self._retention

    def _matches(self, event: AuditEvent, q: AuditHistoryQuery) -> bool:
        if q.category is not None and event.category is not q.category:
            return False
        if q.actor_ref is not None and event.actor_ref != q.actor_ref:
            return False
        if q.subject_ref is not None and event.subject_ref != q.subject_ref:
            return False
        if q.action_prefix and not event.action.startswith(q.action_prefix):
            return False
        if q.since and event.occurred_at < q.since:
            return False
        return not (q.until and event.occurred_at > q.until)

    async def query(self, q: AuditHistoryQuery) -> list[AuditEvent]:
        chain = await self._store.chain_for(q.organization_id)
        rows = [e for e in chain if self._matches(e, q)]
        rows.sort(key=lambda e: e.sequence)
        return rows[: min(q.limit, MAX_EXPORT_EVENTS)]

    async def get(self, organization_id: UUID, event_id: UUID
                  ) -> AuditEvent | None:
        return await self._store.get(organization_id, event_id)

    async def export_jsonl(self, q: AuditHistoryQuery) -> str:
        """Export matching events as JSONL — one minimized record per line."""
        rows = await self.query(q)
        return "".join(json.dumps(e.model_dump(mode="json"),
                                  sort_keys=True) + "\n" for e in rows)

    async def expired(self, organization_id: UUID,
                      now: datetime | None = None) -> list[AuditEvent]:
        """Records past the retention window (flagged, not deleted — deletion
        policy belongs to the storage owner)."""
        now = now or datetime.now(UTC)
        cutoff = now - timedelta(days=self._retention.retention_days)
        chain = await self._store.chain_for(organization_id)
        return [e for e in chain
                if e.occurred_at < cutoff
                and self._retention.covers(e.category)]
