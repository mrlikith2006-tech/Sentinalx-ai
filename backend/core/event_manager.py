"""Tenant-scoped event fanout, persistence, retry and explicit recovery."""
import asyncio
import logging
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid5

from backend.contracts.gateway import SecurityEvent
from backend.contracts.security_events import Event, EventFilter, Kind
from backend.core.event_transport import Receive, Transport
from backend.database.event_delivery import DeliveryStore


class DeliveryFailed(Exception):
    pass


class EventManager:
    def __init__(self, store: DeliveryStore, transport: Transport, attempts: int = 3):
        if not 1 <= attempts <= 5:
            raise ValueError("Expected one to five delivery attempts")
        self.store = store
        self.transport = transport
        self.attempts = attempts
        self._locks = [asyncio.Lock() for _ in range(64)]

    async def publish(self, organization_id: UUID, event: Event) -> None:
        event = Event.model_validate(event)
        if event.organization_id != organization_id:
            raise ValueError("Organization mismatch")
        async with self._locks[event.event_id.int % len(self._locks)]:
            if await self.store.reserve(event) == "delivered":
                return
            for attempt in range(self.attempts):
                try:
                    async with asyncio.timeout(1):
                        await self.transport.send(event)
                except Exception:  # noqa: BLE001 - retain failed transport deliveries for recovery
                    if attempt + 1 == self.attempts:
                        await self.store.finish(event, "failed")
                        raise DeliveryFailed("Event retained for recovery") from None
                    await asyncio.sleep(0.025 * 2 ** attempt)
                else:
                    await self.store.finish(event, "delivered")
                    return

    async def recover(self, organization_id: UUID, limit: int = 50) -> tuple[int, int]:
        if not 1 <= limit <= 200:
            raise ValueError("Recovery batch must contain 1 to 200 events")
        delivered = failed = 0
        for event in await self.store.outstanding(organization_id, limit):
            try:
                await self.publish(organization_id, event)
            except DeliveryFailed:
                failed += 1
            else:
                delivered += 1
        return delivered, failed

    @asynccontextmanager
    async def subscribe(self, organization_id: UUID, filters: EventFilter) -> AsyncIterator[Receive]:
        seen: OrderedDict[UUID, None] = OrderedDict()
        async with self.transport.listen(organization_id) as read:
            async def receive() -> Event:
                while True:
                    event = Event.model_validate(await read())
                    if event.organization_id != organization_id or not filters.accepts(event) or event.event_id in seen:
                        continue
                    seen[event.event_id] = None
                    if len(seen) > 1024:
                        seen.popitem(last=False)
                    return event
            yield receive

    async def gateway_event(self, record: SecurityEvent) -> None:
        if record.identity is None:
            # Pre-auth failures have no verified tenant. Log only the correlation reference.
            logging.getLogger("sentinel.gateway").info('{"event":"gateway.unattributed","request_id":"%s"}',
                                                      record.request_id)
            return
        org = record.identity.organization_id
        kinds = []
        if "privacy" in record.stages:
            kinds.append(Kind.SECURITY_ASSESSED)
        if "risk" in record.stages or "rag" in record.stages:
            kinds.append(Kind.PRIVACY_ASSESSED)
        if "authorization" in record.stages:
            kinds.append(Kind.RISK_UPDATED)
        if "processing" in record.stages:
            kinds.append(Kind.AUTH_ALLOWED)
        if record.result == "approval_required":
            kinds.append(Kind.APPROVAL_REQUESTED)
        elif record.result == "authorization_denied":
            kinds.append(Kind.AUTH_DENIED)
        elif record.result == "assessment_denied":
            kinds.append(Kind.PRIVACY_BLOCKED if record.stages[-1] == "privacy" else Kind.SECURITY_BLOCKED)
        elif record.result in ("timeout", "dependency_unavailable"):
            kinds.append(Kind.SERVICE_FAILED)
        if not kinds:
            kinds.append(Kind.SECURITY_BLOCKED)
        events = [Event(event_id=uuid5(record.decision_id, kind.value),
                organization_id=org, correlation_id=record.request_id, subject_ref=record.decision_id,
                kind=kind, producer="gateway", occurred_at=record.occurred_at) for kind in kinds]
        # Retain later notifications even if the transport fails on the first one.
        await self.store.reserve_decision(record, events)
        for event in events:
            await self.publish(org, event)
