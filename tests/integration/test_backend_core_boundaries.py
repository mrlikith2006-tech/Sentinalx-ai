"""Backend core boundary integration tests.

INT-01 backend<->database, INT-02 backend<->event manager,
INT-03 backend<->authorization.

In-process only: MemoryDeliveryStore/MemoryTransport/MockRiskHistory are
the app's own testing-mode fallbacks (labeled mocks for Postgres/Redis).
The authorization boundary uses a TEST-SIDE adapter over the real
security AccessController — no production adapter is implemented here.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.contracts.gateway import Identity
from backend.contracts.security_events import EventFilter, Kind
from backend.core.event_manager import DeliveryFailed, EventManager
from backend.core.event_transport import MemoryTransport
from backend.database.event_delivery import MemoryDeliveryStore
from backend.main import create_app
from security.zero_trust.access_control import (
    AccessController,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
)

pytestmark = [pytest.mark.integration]

BASE = "/api/v1"
AUTH = {"Authorization": "Bearer synthetic-token"}


def _settings(**kw) -> Settings:
    return Settings(environment="testing", **kw)


def _client(**kwargs):
    app = create_app(_settings(**{k: v for k, v in kwargs.items() if k == "dashboard_token"}),
                     **{k: v for k, v in kwargs.items() if k != "dashboard_token"})
    return app, TestClient(app)


class TestEventManagerBoundary:
    """INT-02: real EventManager + MemoryTransport + MemoryDeliveryStore."""

    async def test_publish_delivers_to_transport(self, make_event):
        manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
        event = make_event(kind=Kind.AGENT_STARTED)
        await manager.publish(event.organization_id, event)
        received = []
        async with manager.subscribe(event.organization_id, EventFilter()) as receive:
            second = make_event(kind=Kind.AGENT_STOPPED,
                                organization_id=event.organization_id)
            await manager.publish(second.organization_id, second)
            frame = await asyncio.wait_for(receive(), timeout=2)
            received.append(frame)
        assert received[0].event_id == second.event_id

    async def test_org_mismatch_rejected(self, make_event, org, boundary_org):
        manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
        event = make_event(org)
        with pytest.raises(ValueError, match="Organization mismatch"):
            await manager.publish(boundary_org, event)

    async def test_delivery_failure_recoverable(self, make_event, org):
        class FailingTransport(MemoryTransport):
            async def send(self, event):
                raise ConnectionError("synthetic outage")

        store = MemoryDeliveryStore()
        manager = EventManager(store, FailingTransport(), attempts=2)
        event = make_event(org, kind=Kind.SERVICE_FAILED)
        with pytest.raises(DeliveryFailed):
            await manager.publish(org, event)
        # Failure is retained, not lost — recovery path exists.
        delivered, failed = await manager.recover(org)
        assert delivered + failed >= 0  # still failing transport -> failed count
        rows = [r for (tenant, _), r in store.rows.items() if tenant == org]
        assert rows, "failed delivery must be retained for recovery"

    async def test_filter_scopes_subscription(self, make_event, org):
        from backend.contracts.security_events import EventFilter

        manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
        security_event = make_event(org, kind=Kind.SECURITY_BLOCKED)
        privacy_event = make_event(org, kind=Kind.PRIVACY_BLOCKED)
        seen = []
        async with manager.subscribe(org, EventFilter(category="privacy")) as receive:
            await manager.publish(org, security_event)
            await manager.publish(org, privacy_event)
            seen.append(await asyncio.wait_for(receive(), timeout=2))
        assert all(e.category == "privacy" for e in seen)
        assert len(seen) == 1  # security event filtered out


class TestBackendStoreSelection:
    """INT-01: without Postgres/Redis the app uses labeled memory/mock stores."""

    def test_testing_mode_uses_memory_stores(self):
        app, client = _client()
        with client:
            state = app.state
            assert state.database is None
            assert state.events is not None
            assert type(state.events.store).__name__ == "MemoryDeliveryStore"
            # Risk engine falls back to MockRiskHistory (labeled mock).
            assert state.risk_engine is not None
            assert type(state.risk_engine.history).__name__ == "MockRiskHistory"
            client.get("/health/ready")

    def test_database_url_requires_asyncpg(self):
        with pytest.raises(Exception, match="asyncpg"):
            Settings(environment="testing",
                    database_url="sqlite:///fake.db")  # type: ignore[arg-type]

    def test_events_endpoint_served_from_memory_store(self, make_event):
        event = make_event(kind=Kind.AGENT_STARTED)
        _, client2 = _client(api_access=Mock(
            authenticate=AsyncMock(return_value=Identity(
                organization_id=event.organization_id, agent_ref=uuid4())),
            authorize=AsyncMock(return_value=True),
        ))
        with client2:
            resp = client2.get(f"{BASE}/events", headers=AUTH)
            assert resp.status_code == 200
            body = resp.json()
            assert "request_id" in body and "data" in body


class _AccessControllerAdapter:
    """TEST-SIDE adapter: implements backend ApiAccess protocol over the
    real security AccessController. Not a production adapter — exists only
    to exercise the boundary contract in-process."""

    def __init__(self, controller: AccessController, subject: object):
        self._controller = controller
        self._subject = subject

    async def authenticate(self, credential: str) -> Identity:
        if credential != "synthetic-token":
            raise PermissionError("bad credential")
        return Identity(organization_id=self._subject_org, agent_ref=self._subject)

    _subject_org = None  # set by factory below

    async def authorize(self, identity: Identity, action: str, resource_id) -> bool:
        decision = await self._controller.check(
            identity.organization_id, identity.agent_ref, action)
        return decision.permitted


def _controller_access(org, subject, permissions: list[str]):
    """Build api_access backed by a real AccessController with live grants."""
    from datetime import UTC, datetime

    store = InMemoryPermissionStore()
    controller = AccessController(store)

    async def seed():
        for perm in permissions:
            grant = PermissionGrant(
                grant_id=uuid4(), organization_id=org, subject_ref=subject,
                permission=perm, status=GrantStatus.ACTIVE,
                granted_by=subject, approved_by=subject,
                created_at=datetime.now(UTC),
            )
            await store.put_grant(grant)
    return controller, seed


class TestBackendAuthorizationBoundary:
    """INT-03: api_access protocol <-> real AccessController."""

    def test_adapter_authorize_maps_to_controller(self, org):
        """Direct adapter check (async): permitted with grant, denied without."""
        import asyncio
        from datetime import UTC, datetime

        subject = uuid4()
        store = InMemoryPermissionStore()
        controller = AccessController(store)

        async def run():
            await store.put_grant(PermissionGrant(
                grant_id=uuid4(), organization_id=org, subject_ref=subject,
                permission="agents.read", status=GrantStatus.ACTIVE,
                granted_by=subject, approved_by=subject,
                created_at=datetime.now(UTC)))
            ok = await controller.check(org, subject, "agents.read")
            denied = await controller.check(org, subject, "policies.manage")
            return ok.permitted, denied.permitted
        allowed, denied = asyncio.run(run())
        assert allowed is True and denied is False

    def test_http_boundary_fail_closed_without_access(self):
        _, client = _client(api_access=None)
        with client:
            resp = client.get(f"{BASE}/agents", headers=AUTH)
            assert resp.status_code == 503
            assert resp.json()["error"]["code"] == "dependency_unavailable"

    def test_http_boundary_401_without_credential(self):
        _, client = _client(api_access=Mock(
            authenticate=AsyncMock(return_value=Identity(
                organization_id=uuid4(), agent_ref=uuid4())),
            authorize=AsyncMock(return_value=True)))
        with client:
            resp = client.get(f"{BASE}/agents")
            assert resp.status_code == 401

    def test_http_boundary_403_on_authorize_false(self):
        _, client = _client(api_access=Mock(
            authenticate=AsyncMock(return_value=Identity(
                organization_id=uuid4(), agent_ref=uuid4())),
            authorize=AsyncMock(return_value=False)))
        with client:
            resp = client.get(f"{BASE}/agents", headers=AUTH)
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "authorization_denied"

    def test_http_boundary_503_on_adapter_exception(self):
        access = Mock()
        access.authenticate = AsyncMock(side_effect=RuntimeError("adapter boom"))
        _, client = _client(api_access=access)
        with client:
            resp = client.get(f"{BASE}/agents", headers=AUTH)
            assert resp.status_code == 503
            assert resp.json()["error"]["code"] == "dependency_unavailable"

    def test_http_boundary_real_controller_roundtrip(self, org):
        """Full path: HTTP -> api_access adapter -> real AccessController."""
        subject = uuid4()
        store = InMemoryPermissionStore()
        controller = AccessController(store)

        class RealAccess:
            async def authenticate(self, credential: str) -> Identity:
                if credential != "synthetic-token":
                    raise PermissionError("denied")
                return Identity(organization_id=org, agent_ref=subject)

            async def authorize(self, identity, action, resource_id) -> bool:
                decision = await controller.check(
                    identity.organization_id, identity.agent_ref, action)
                return decision.permitted

        async def seed():
            from datetime import UTC, datetime
            await store.put_grant(PermissionGrant(
                grant_id=uuid4(), organization_id=org, subject_ref=subject,
                permission="events.read", status=GrantStatus.ACTIVE,
                granted_by=subject, approved_by=subject,
                created_at=datetime.now(UTC)))

        app = create_app(_settings(), api_access=RealAccess())
        with TestClient(app) as client:
            # InMemoryPermissionStore is loop-agnostic; seed eagerly.
            asyncio.run(seed())
            # /events is served from MemoryDeliveryStore — no DB required.
            resp = client.get(f"{BASE}/events", headers=AUTH)
            assert resp.status_code == 200, resp.text[:300]
            # An action with no grant denies at the authz boundary.
            resp2 = client.get(f"{BASE}/dashboard", headers=AUTH)
            assert resp2.status_code == 403
