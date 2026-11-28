from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.config import Settings
from backend.contracts.gateway import Identity
from backend.core.exceptions import ApiError
from backend.main import create_app


@pytest.mark.parametrize("path", ["/api/v1/risk/assessments", "/v1/risk-assessments"])
def test_risk_aliases_use_same_authority(path):
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    old = AsyncMock(return_value=identity)
    access = Mock(authenticate=AsyncMock(return_value=identity), authorize=AsyncMock(return_value=False))
    with TestClient(create_app(Settings(), api_access=access, risk_access=old)) as client:
        response = client.post(path, json={}, headers={"Authorization": "Bearer synthetic"})
        assert response.status_code == 403
        old.assert_not_awaited()


@pytest.mark.parametrize("error,status", [(ApiError(401, "private", "sensitive fixture"), 401),
                                         (ApiError(200, "private", "sensitive fixture"), 503),
                                         (ConnectionError("sensitive fixture"), 503)])
def test_legacy_verifier_failure_is_sanitized(error, status):
    with TestClient(create_app(Settings(), risk_access=AsyncMock(side_effect=error))) as client:
        response = client.post("/v1/risk-assessments", json={}, headers={"Authorization": "Bearer synthetic"})
        assert response.status_code == status
        assert "sensitive fixture" not in response.text
        assert response.json()["error"]["request_id"] == response.headers["x-request-id"]


def test_malformed_dashboard_grant_closes_connection():
    with TestClient(create_app(Settings(), dashboard_access=AsyncMock(return_value={"organization_id": "bad"}))) as client:
        with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(
            "/api/v1/events/ws", headers={"Authorization": "Bearer synthetic"}
        ):
            pass
        assert closed.value.code == 1008


@pytest.mark.parametrize("variable,value", [
    ("SENTINEL_DATABASE_URL", "sqlite:///synthetic-private-value"),
    ("SENTINEL_REDIS_URL", "http://synthetic-private-value"),
    ("SENTINEL_POOL_SIZE", "0"),
    ("SENTINEL_ENVIRONMENT", "synthetic-private-value"),
])
def test_bad_configuration_is_rejected_without_echo(monkeypatch, variable, value):
    from pydantic import ValidationError

    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError) as error:
        Settings.from_env()
    assert "synthetic-private-value" not in str(error.value)


def test_stale_listener_cleanup_preserves_new_subscription():
    import asyncio

    from backend.contracts.security_events import Event, Kind
    from backend.core.event_transport import MemoryTransport

    async def scenario():
        org = uuid4()
        event = Event(kind=Kind.SERVICE_HEALTHY, producer="monitor", organization_id=org,
                      correlation_id=uuid4(), subject_ref=uuid4())
        transport = MemoryTransport(capacity=1)
        slow = transport.listen(org)
        await slow.__aenter__()
        async with transport.listen(org):
            await transport.send(event)
            await transport.send(event)
        async with transport.listen(org) as receive:
            await slow.__aexit__(None, None, None)
            await transport.send(event)
            assert await asyncio.wait_for(receive(), 1) == event

    asyncio.run(scenario())
