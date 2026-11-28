import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from backend.config import Settings
from backend.contracts.security_events import Event, EventFilter, Kind
from backend.core.dashboard import DashboardGrant
from backend.core.event_manager import DeliveryFailed, EventManager
from backend.core.event_transport import (
    MemoryTransport,
    RedisTransport,
    SubscriptionClosed,
)
from backend.database.event_delivery import MemoryDeliveryStore
from backend.main import create_app


def sample(org=None, kind=Kind.SERVICE_FAILED):
    return Event(kind=kind, producer="monitor", organization_id=org or uuid4(), subject_ref=uuid4(),
                 correlation_id=uuid4())


def test_filter_delivery_and_deduplication():
    async def scenario():
        transport = MemoryTransport()
        manager = EventManager(MemoryDeliveryStore(), transport)
        event = sample()
        org = event.organization_id
        async with manager.subscribe(org, EventFilter(category="service", min_severity="error")) as read:
            for other in (sample(), sample(org, Kind.SERVICE_HEALTHY), sample(org, Kind.AGENT_STARTED)):
                await manager.publish(other.organization_id, other)
            await asyncio.gather(manager.publish(org, event), manager.publish(org, event))
            await transport.send(event)
            assert await asyncio.wait_for(read(), 1) == event
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(read(), 0.03)
        with pytest.raises(ValueError):
            await manager.publish(uuid4(), event)
        with pytest.raises(ValueError):
            await manager.publish(org, event.model_copy(update={"subject_ref": uuid4()}))
    asyncio.run(scenario())


def test_bounded_failure_and_recovery():
    async def scenario():
        transport = Mock(send=AsyncMock(side_effect=ConnectionError()))
        store = MemoryDeliveryStore()
        manager = EventManager(store, transport, attempts=2)
        event = sample()
        with pytest.raises(DeliveryFailed):
            await manager.publish(event.organization_id, event)
        assert transport.send.await_count == 2
        assert await store.reserve(event) == "failed"
        transport.send.side_effect = None
        assert await manager.recover(event.organization_id) == (1, 0)
        assert await manager.recover(event.organization_id) == (0, 0)
        assert transport.send.await_count == 3
    asyncio.run(scenario())


def test_slow_subscriber_closed():
    async def scenario():
        transport = MemoryTransport(capacity=1)
        event = sample()
        async with transport.listen(event.organization_id) as read:
            await transport.send(event)
            await transport.send(event)
            with pytest.raises(SubscriptionClosed):
                await read()
    asyncio.run(scenario())


def test_schema_rejects_sensitive_payloads():
    event = sample().model_dump(mode="json")
    for key in ("prompt", "email", "authorization", "raw_error", "payload"):
        with pytest.raises(ValidationError):
            Event.model_validate(event | {key: "synthetic secret"})
    with pytest.raises(ValueError):
        Event.from_wire("{}")


def test_redis_protocol_routes_and_discards_invalid_messages():
    async def scenario():
        event = sample()
        client = Mock(publish=AsyncMock())
        sub = AsyncMock()
        sub.__aenter__.return_value = sub
        client.pubsub.return_value = sub
        sub.get_message.side_effect = [
            {"type":"subscribe"}, {"type":"message", "data":"malformed"},
            {"type":"message", "data":sample().model_dump_json()},
            {"type":"message", "data":event.model_dump_json()}]
        transport = RedisTransport(client)
        manager = EventManager(MemoryDeliveryStore(), transport)
        async with manager.subscribe(event.organization_id, EventFilter()) as read:
            await manager.publish(event.organization_id, event)
            assert await read() == event
        channel = transport.channel(event.organization_id)
        client.publish.assert_awaited_once_with(channel, event.model_dump_json())
        sub.subscribe.assert_awaited_once_with(channel)
        sub.__aexit__.assert_awaited_once()
    asyncio.run(scenario())


def test_websocket_scoped_filtered_and_read_only():
    org = uuid4()
    access = AsyncMock(return_value=DashboardGrant(org, datetime.now(UTC) + timedelta(minutes=1)))
    app = create_app(Settings(environment="testing"), dashboard_access=access)
    headers = {"Authorization":"Bearer synthetic"}
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/v1/events?organization_id={uuid4()}", headers=headers):
            pass
        with client.websocket_connect("/v1/events?category=service&min_severity=warning", headers=headers) as ws:
            assert ws.receive_json()["type"] == "dashboard.connected"
            expected = sample(org)
            assert client.portal is not None
            for event in (sample(), sample(org, Kind.SERVICE_HEALTHY), expected):
                client.portal.call(app.state.events.publish, event.organization_id, event)
            frame = ws.receive_json()
            assert frame["event"] == expected.model_dump(mode="json")
            assert (frame["category"], frame["severity"]) == ("service", "error")
            ws.send_json({"kind":"service.failed"})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1008


def test_gateway_failure_retains_remaining_notifications():
    from backend.contracts.gateway import Identity, SecurityEvent

    async def scenario():
        event = sample()
        record = SecurityEvent(request_id=event.correlation_id, decision_id=event.subject_ref,
                               identity=Identity(organization_id=event.organization_id, agent_ref=uuid4()),
                               occurred_at=event.occurred_at, stages=("security", "privacy", "risk", "authorization"),
                               result="authorization_denied", policy_version="sensitive-policy-label")
        transport = Mock(send=AsyncMock(side_effect=ConnectionError()))
        store = MemoryDeliveryStore()
        manager = EventManager(store, transport, attempts=1)
        with pytest.raises(DeliveryFailed):
            await manager.gateway_event(record)
        pending = await store.outstanding(event.organization_id, 10)
        assert {e.kind for e in pending} == {
            Kind.SECURITY_ASSESSED, Kind.PRIVACY_ASSESSED, Kind.RISK_UPDATED, Kind.AUTH_DENIED}
        assert all("sensitive-policy-label" not in e.model_dump_json() for e in pending)
        transport.send.side_effect = None
        assert await manager.recover(event.organization_id) == (4, 0)
        for notification in pending:
            assert await store.get(event.organization_id, notification.event_id) == notification
            assert await store.get(uuid4(), notification.event_id) is None
        await manager.gateway_event(record)
        assert transport.send.await_count == 5

    asyncio.run(scenario())
