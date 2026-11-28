import json
from collections import OrderedDict
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.contracts.gateway import SecurityEvent
from backend.contracts.security_events import Event
from backend.database.connection import Database
from backend.database.models import DecisionReceipt, DeliveryRecord

State = Literal["pending", "delivered", "failed"]


class DeliveryStore(Protocol):
    async def get(self, organization_id: UUID, event_id: UUID) -> Event | None: ...
    async def reserve(self, event: Event) -> State: ...
    async def reserve_decision(self, record: SecurityEvent, events: list[Event]) -> None: ...
    async def finish(self, event: Event, state: State) -> None: ...
    async def outstanding(self, organization_id: UUID, limit: int) -> list[Event]: ...


class MemoryDeliveryStore:
    def __init__(self, capacity: int = 2048):
        self.capacity = capacity
        self.rows: OrderedDict[tuple[UUID, UUID], tuple[Event, State]] = OrderedDict()

    async def get(self, organization_id: UUID, event_id: UUID) -> Event | None:
        row = self.rows.get((organization_id, event_id))
        return row[0] if row else None

    async def reserve(self, event: Event) -> State:
        key = (event.organization_id, event.event_id)
        if key in self.rows:
            previous, status = self.rows[key]
            if previous != event:
                raise ValueError("Event ID conflict")
            return status
        if len(self.rows) >= self.capacity:
            old = next((k for k, (_, s) in self.rows.items() if s == "delivered"), None)
            if old is None:
                raise RuntimeError("Event storage full")
            del self.rows[old]
        self.rows[key] = (event, "pending")
        return "pending"

    async def reserve_decision(self, record: SecurityEvent, events: list[Event]) -> None:
        _check_batch(record, events)
        previous = self.rows.copy()
        try:
            for event in events:
                await self.reserve(event)
        except (ValueError, RuntimeError):
            self.rows = previous
            raise

    async def finish(self, event: Event, state: State) -> None:
        key = (event.organization_id, event.event_id)
        if self.rows[key][1] != "delivered":
            self.rows[key] = (event, state)

    async def outstanding(self, organization_id: UUID, limit: int) -> list[Event]:
        return [event for (org, _), (event, state) in self.rows.items()
                if org == organization_id and state != "delivered"][:limit]


class PostgresDeliveryStore:
    def __init__(self, database: Database):
        self.database = database

    async def get(self, organization_id: UUID, event_id: UUID) -> Event | None:
        async with self.database.sessions.begin() as session:
            await self.database.scope(session, organization_id)
            row = await session.get(DeliveryRecord, (organization_id, event_id))
            return Event.from_wire(json.dumps(row.envelope)) if row else None

    async def reserve(self, event: Event) -> State:
        async with self.database.sessions.begin() as session:
            await self.database.scope(session, event.organization_id)
            return await self._reserve(session, event)

    async def _reserve(self, session: AsyncSession, event: Event) -> State:
        await session.execute(insert(DeliveryRecord).values(
            organization_id=event.organization_id, event_id=event.event_id,
            envelope=event.model_dump(mode="json"), state="pending"
        ).on_conflict_do_nothing())
        row = await session.get(DeliveryRecord, (event.organization_id, event.event_id))
        if row is None:
            raise RuntimeError("Reserved event unavailable")
        if Event.model_validate_json(json.dumps(row.envelope)) != event:
            raise ValueError("Event ID conflict")
        if row.state not in ("pending", "delivered", "failed"):
            raise ValueError("Invalid stored delivery state")
        return row.state

    async def reserve_decision(self, record: SecurityEvent, events: list[Event]) -> None:
        org = _check_batch(record, events)
        # Store only event references and controlled categories. No request content.
        assert record.identity is not None  # Checked by _check_batch.
        known = {"allow", "approval_required", "authorization_denied", "assessment_denied",
                 "identity_mismatch", "unauthenticated", "dependency_unavailable", "timeout", "interrupted", "invalid_request"}
        metadata = {"request_id": str(record.request_id), "agent_ref": str(record.identity.agent_ref),
                    "outcome": record.result if record.result in known else "unknown",
                    "policy_digest": sha256(record.policy_version.encode()).hexdigest() if record.policy_version else None,
                    "events": [str(e.event_id) for e in events],
                    "categories": [e.kind.value for e in events]}
        async with self.database.sessions.begin() as session:
            await self.database.scope(session, org)
            await session.execute(insert(DecisionReceipt).values(
                id=record.decision_id, organization_id=org, created_at=record.occurred_at,
                summary=metadata).on_conflict_do_nothing())
            saved = await session.get(DecisionReceipt, record.decision_id)
            if saved is None or saved.organization_id != org or saved.summary != metadata:
                raise ValueError("Decision ID conflict")
            for event in events:
                await self._reserve(session, event)

    async def finish(self, event: Event, state: State) -> None:
        async with self.database.sessions.begin() as session:
            await self.database.scope(session, event.organization_id)
            await session.execute(update(DeliveryRecord).where(
                DeliveryRecord.organization_id == event.organization_id,
                DeliveryRecord.event_id == event.event_id,
                DeliveryRecord.state != "delivered").values(state=state))

    async def outstanding(self, organization_id: UUID, limit: int) -> list[Event]:
        async with self.database.sessions.begin() as session:
            await self.database.scope(session, organization_id)
            rows = await session.scalars(select(DeliveryRecord.envelope).where(
                DeliveryRecord.organization_id == organization_id, DeliveryRecord.state != "delivered"
            ).order_by(DeliveryRecord.created_at, DeliveryRecord.event_id).limit(limit))
            return [Event.model_validate_json(json.dumps(row)) for row in rows]

def _check_batch(record: SecurityEvent, events: list[Event]) -> UUID:
    if record.identity is None or not events:
        raise ValueError("Expected tenant-scoped decision events")
    org = record.identity.organization_id
    if any(e.organization_id != org or e.subject_ref != record.decision_id
           or e.correlation_id != record.request_id for e in events):
        raise ValueError("Decision event context mismatch")
    return org
