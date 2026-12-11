"""QA tests for event delivery stores, deduplication and decision-event
mapping (Phase 1). Covers explicit failure/uncertainty states."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.contracts.gateway import Identity, SecurityEvent
from backend.contracts.security_events import Event, EventFilter, Kind
from backend.core.event_manager import DeliveryFailed, EventManager
from backend.core.event_transport import MemoryTransport, SubscriptionClosed
from backend.database.event_delivery import (
    MemoryDeliveryStore,
    _check_batch,
)

pytestmark = [pytest.mark.unit]


def event(org=None, kind: Kind = Kind.SERVICE_FAILED) -> Event:
    return Event(kind=kind, producer="monitor", organization_id=org or uuid4(),
                 subject_ref=uuid4(), correlation_id=uuid4())


_UNSET = object()


def record(org, result: str = "authorization_denied",
           stages: tuple[str, ...] = ("authorization",),
           identity: Identity | None = _UNSET) -> SecurityEvent:
    return SecurityEvent(
        request_id=uuid4(), decision_id=uuid4(),
        identity=Identity(organization_id=org, agent_ref=uuid4())
        if identity is _UNSET else identity,
        occurred_at=datetime.now(UTC), stages=stages, result=result,
        policy_version="qa-policy-v1")


class FailingTransport:
    def __init__(self):
        self.sent: list[Event] = []
        self.fail = True

    async def send(self, event: Event) -> None:
        if self.fail:
            raise ConnectionError("transport down")
        self.sent.append(event)

    def listen(self, org):  # pragma: no cover - not used in these tests
        raise NotImplementedError


class TestMemoryDeliveryStore:
    async def test_dedup_and_conflict(self) -> None:
        store = MemoryDeliveryStore()
        ev = event()
        assert await store.reserve(ev) == "pending"
        assert await store.reserve(ev) == "pending"
        conflicting = ev.model_copy(update={"subject_ref": uuid4()})
        with pytest.raises(ValueError, match="conflict"):
            await store.reserve(conflicting)

    async def test_delivered_short_circuit(self) -> None:
        store = MemoryDeliveryStore()
        ev = event()
        await store.reserve(ev)
        await store.finish(ev, "delivered")
        assert await store.reserve(ev) == "delivered"
        # finish() must not resurrect a delivered record.
        await store.finish(ev, "failed")
        assert await store.reserve(ev) == "delivered"

    async def test_capacity_evicts_only_delivered(self) -> None:
        store = MemoryDeliveryStore(capacity=2)
        pending = [event() for _ in range(2)]
        for ev in pending:
            await store.reserve(ev)
        with pytest.raises(RuntimeError, match="full"):
            await store.reserve(event())
        await store.finish(pending[0], "delivered")
        assert await store.reserve(event()) == "pending"

    async def test_outstanding_scoped_and_limited(self) -> None:
        store = MemoryDeliveryStore()
        org = uuid4()
        mine = event(org)
        await store.reserve(mine)
        await store.reserve(event())  # other tenant
        await store.finish(mine, "failed")
        assert await store.outstanding(org, 10) == [mine]
        assert await store.outstanding(org, 0) == []
        assert await store.get(uuid4(), mine.event_id) is None
        assert await store.get(org, mine.event_id) == mine

    async def test_reserve_decision_rolls_back_on_conflict(self) -> None:
        store = MemoryDeliveryStore()
        org = uuid4()
        rec = record(org)
        good = event(org).model_copy(update={"subject_ref": rec.decision_id,
                                             "correlation_id": rec.request_id})
        bad = event(org).model_copy(update={"subject_ref": rec.decision_id})
        with pytest.raises(ValueError):
            await store.reserve_decision(rec, [good, bad])
        assert await store.get(org, good.event_id) is None
        assert await store.get(org, bad.event_id) is None


class TestCheckBatch:
    def test_requires_identity_and_events(self) -> None:
        rec = record(uuid4(), identity=None)
        with pytest.raises(ValueError):
            _check_batch(rec, [event()])
        rec2 = record(uuid4())
        with pytest.raises(ValueError):
            _check_batch(rec2, [])

    @pytest.mark.parametrize("field", ["organization_id", "subject_ref", "correlation_id"])
    def test_context_mismatch_rejected(self, field: str) -> None:
        org = uuid4()
        rec = record(org)
        ev = event(org).model_copy(update={
            "subject_ref": rec.decision_id, "correlation_id": rec.request_id})
        ev = ev.model_copy(update={field: uuid4()})
        with pytest.raises(ValueError, match="context mismatch"):
            _check_batch(rec, [ev])


class TestEventManagerBoundaries:
    def test_attempts_and_recover_bounds(self) -> None:
        with pytest.raises(ValueError):
            EventManager(MemoryDeliveryStore(), MemoryTransport(), attempts=0)
        with pytest.raises(ValueError):
            EventManager(MemoryDeliveryStore(), MemoryTransport(), attempts=6)

    async def test_recover_limit_bounds(self) -> None:
        manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
        with pytest.raises(ValueError):
            await manager.recover(uuid4(), limit=0)
        with pytest.raises(ValueError):
            await manager.recover(uuid4(), limit=201)

    async def test_publish_rejects_org_mismatch(self) -> None:
        manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
        ev = event()
        with pytest.raises(ValueError, match="mismatch"):
            await manager.publish(uuid4(), ev)

    async def test_failed_delivery_then_recovery(self) -> None:
        transport = FailingTransport()
        store = MemoryDeliveryStore()
        manager = EventManager(store, transport, attempts=2)
        ev = event()
        with pytest.raises(DeliveryFailed):
            await manager.publish(ev.organization_id, ev)
        assert await store.reserve(ev) == "failed"
        transport.fail = False
        assert await manager.recover(ev.organization_id) == (1, 0)
        assert await manager.recover(ev.organization_id) == (0, 0)

    async def test_delivered_event_not_resent(self) -> None:
        transport = Mock()
        transport.send = AsyncMock()
        transport.listen = lambda org: None  # type: ignore[assignment]
        store = MemoryDeliveryStore()
        manager = EventManager(store, transport)
        ev = event()
        await manager.publish(ev.organization_id, ev)
        await manager.publish(ev.organization_id, ev)
        assert transport.send.await_count == 1


class TestGatewayEventMapping:
    async def _kinds(self, rec: SecurityEvent) -> set[Kind]:
        store = MemoryDeliveryStore()
        transport = FailingTransport()
        transport.fail = False
        manager = EventManager(store, transport, attempts=1)
        await manager.gateway_event(rec)
        return {e.kind for e in transport.sent}

    async def test_unattributed_identity_publishes_nothing(self) -> None:
        store = MemoryDeliveryStore()
        transport = FailingTransport()
        transport.fail = False
        manager = EventManager(store, transport, attempts=1)
        rec = record(uuid4(), identity=None)
        await manager.gateway_event(rec)
        assert transport.sent == []
        assert await store.outstanding(uuid4(), 10) == []

    async def test_result_to_kind_mapping(self) -> None:
        org = uuid4()
        cases = [
            ("allow", ("security", "privacy", "risk", "authorization", "processing"),
             {Kind.SECURITY_ASSESSED, Kind.PRIVACY_ASSESSED, Kind.RISK_UPDATED,
              Kind.AUTH_ALLOWED}),
            ("approval_required", ("authorization", "approval"),
             {Kind.RISK_UPDATED, Kind.APPROVAL_REQUESTED}),
            ("authorization_denied", ("authorization",), {Kind.RISK_UPDATED, Kind.AUTH_DENIED}),
            ("assessment_denied", ("security",), {Kind.SECURITY_BLOCKED}),
            ("assessment_denied", ("privacy",), {Kind.PRIVACY_BLOCKED}),
            ("timeout", ("risk",), {Kind.PRIVACY_ASSESSED, Kind.SERVICE_FAILED}),
            ("unmapped_result", (), {Kind.SECURITY_BLOCKED}),
        ]
        for result, stages, expected in cases:
            kinds = await self._kinds(record(org, result=result, stages=stages))
            assert expected <= kinds, (result, stages, kinds)

    async def test_event_ids_are_deterministic(self) -> None:
        org = uuid4()
        rec = record(org, result="authorization_denied", stages=("authorization",))
        first = await self._kinds(rec)
        second = await self._kinds(rec)
        assert first == second
        # Same decision+kind → same uuid5-derived event id across managers.
        store1, store2 = MemoryDeliveryStore(), MemoryDeliveryStore()
        t1, t2 = FailingTransport(), FailingTransport()
        t1.fail = t2.fail = False
        m1 = EventManager(store1, t1, attempts=1)
        m2 = EventManager(store2, t2, attempts=1)
        await m1.gateway_event(rec)
        await m2.gateway_event(rec)
        assert [e.event_id for e in t1.sent] == [e.event_id for e in t2.sent]

    async def test_sensitive_policy_label_never_on_wire(self) -> None:
        org = uuid4()
        transport = FailingTransport()
        transport.fail = False
        manager = EventManager(MemoryDeliveryStore(), transport, attempts=1)
        rec = record(org, result="allow",
                     stages=("security", "privacy", "risk", "authorization", "processing"))
        rec = SecurityEvent(**{**rec.model_dump(), "policy_version": "SUPER-SECRET-POLICY"})
        await manager.gateway_event(rec)
        assert transport.sent
        for ev in transport.sent:
            assert "SUPER-SECRET-POLICY" not in ev.model_dump_json()


class TestSubscribeSemantics:
    async def test_filter_and_dedup_at_manager_level(self) -> None:
        transport = MemoryTransport()
        store = MemoryDeliveryStore()
        manager = EventManager(store, transport)
        org = uuid4()
        info = event(org, Kind.SERVICE_HEALTHY)
        warning = event(org, Kind.AUTH_DENIED)
        async with manager.subscribe(org, EventFilter(min_severity="warning")) as read:
            await transport.send(info)
            await transport.send(warning)
            await transport.send(warning)  # duplicate delivery
            assert await asyncio.wait_for(read(), 1) == warning
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(read(), 0.05)

    async def test_subscription_closed_on_overflow(self) -> None:
        transport = MemoryTransport(capacity=1)
        org = uuid4()
        async with transport.listen(org) as read:
            ev = event(org)
            await transport.send(ev)
            await transport.send(ev)
            await transport.send(ev)
            with pytest.raises(SubscriptionClosed):
                await read()
