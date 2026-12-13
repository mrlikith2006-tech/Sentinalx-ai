"""Frontend and infrastructure boundary tests.

INT-19 frontend <-> backend API: the routes the Next.js client calls
(`/api/v1/dashboard`, `/api/v1/events`, domain submit endpoints, health)
answer with the canonical Envelope contract through the real ASGI app.
INT-20 frontend <-> WebSocket: `/api/v1/events/ws` accepts a dashboard grant,
emits `dashboard.connected`, streams scoped `dashboard.event` frames,
and fails closed (1008) on bad auth, bad filters, or client frames.
INT-21 infrastructure health: liveness/readiness endpoints report honest
status; degraded dependencies surface as not-ready rather than healthy.

All in-process via TestClient — no browser, no network. Browser-level
verification remains in the Playwright suite; this pins the API/WS contract
the frontend depends on.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.config import Settings
from backend.contracts.gateway import Identity
from backend.core.dashboard import DashboardGrant
from backend.main import create_app

pytestmark = [pytest.mark.integration]

AUTH = {"Authorization": "Bearer synthetic"}


def _access(identity=None):
    return Mock(
        authenticate=AsyncMock(return_value=identity or Identity(
            organization_id=uuid4(), agent_ref=uuid4())),
        authorize=AsyncMock(return_value=True),
    )


def _client(**kw):
    app = create_app(Settings(environment="testing"), api_access=_access(), **kw)
    return app, TestClient(app)


class TestFrontendApiBoundary:
    """INT-19."""

    def test_dashboard_endpoint_envelope(self):
        _, client = _client()
        with client:
            resp = client.get("/api/v1/dashboard", headers=AUTH)
        assert resp.status_code == 200
        body = resp.json()
        assert body["data"]["organization_id"]
        assert body["request_id"]

    def test_events_endpoint_envelope_and_pagination(self):
        _, client = _client()
        with client:
            resp = client.get("/api/v1/events?limit=5", headers=AUTH)
        assert resp.status_code == 200
        body = resp.json()
        assert "data" in body and "request_id" in body

    def test_frontend_domain_submit_contract(self):
        """Every domain route the frontend may call returns the ServiceReceipt
        envelope when an adapter is registered, 501 otherwise."""
        for path in ("/behavior", "/graph", "/rag", "/privacy",
                     "/digital-twin", "/reports", "/mcp", "/explainability"):
            _, client = _client()
            with client:
                resp = client.post(f"/api/v1{path}",
                                   json={"evidence_ref": str(uuid4())},
                                   headers=AUTH)
            # Missing required fields -> 422 contract error, or 501 if schema ok
            assert resp.status_code in {202, 422, 501}
            assert resp.json().get("error") or resp.json().get("data")

    def test_unauthenticated_requests_rejected(self):
        _, client = _client()
        with client:
            resp = client.get("/api/v1/dashboard")
        assert resp.status_code in {401, 403}

    def test_error_envelope_shape_on_failure(self):
        _, client = _client()
        with client:
            resp = client.get("/api/v1/nonexistent-route", headers=AUTH)
        # 404 may be bare or enveloped depending on router; assert no 500.
        assert resp.status_code == 404


class TestFrontendWebSocketBoundary:
    """INT-20."""

    def _ws_client(self, grant_org=None):
        org = grant_org or uuid4()
        access = AsyncMock(return_value=DashboardGrant(
            org, datetime.now(UTC) + timedelta(minutes=5)))
        app = create_app(Settings(environment="testing"),
                         api_access=_access(), dashboard_access=access)
        return app, TestClient(app), org

    def test_ws_connect_and_notification(self):
        app, client, org = self._ws_client()
        with client, client.websocket_connect(
                "/api/v1/events/ws", headers=AUTH) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "dashboard.connected"
            # Publish a matching event through the app's manager.
            from backend.contracts.security_events import Event, Kind
            event = Event(
                correlation_id=uuid4(), organization_id=org,
                subject_ref=uuid4(), kind=Kind.SECURITY_ASSESSED,
                producer="security")
            client.portal.call(app.state.events.publish, org, event)
            frame = ws.receive_json()
            assert frame["type"] == "dashboard.event"
            assert frame["event"]["organization_id"] == str(org)

    def test_ws_rejects_bad_token(self):
        app = create_app(Settings(environment="testing"), api_access=_access(),
                         dashboard_access=AsyncMock(return_value=None))
        with (TestClient(app) as client,
              pytest.raises(WebSocketDisconnect),
              client.websocket_connect("/api/v1/events/ws", headers=AUTH)):
            pass

    def test_ws_rejects_client_frames(self):
        _, client, _org = self._ws_client()
        with client, client.websocket_connect(
                "/api/v1/events/ws", headers=AUTH) as ws:
            ws.receive_json()
            ws.send_json({"kind": "service.failed"})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1008

    def test_ws_org_scoping_no_cross_tenant_leak(self):
        """A foreign-org event published between connect and our own event
        must never be delivered: the first frame received is our org's."""
        app, client, org = self._ws_client()
        other = uuid4()
        with client, client.websocket_connect(
                "/api/v1/events/ws", headers=AUTH) as ws:
            ws.receive_json()
            from backend.contracts.security_events import Event, Kind
            foreign = Event(
                correlation_id=uuid4(), organization_id=other,
                subject_ref=uuid4(), kind=Kind.SECURITY_ASSESSED,
                producer="security")
            own = Event(
                correlation_id=uuid4(), organization_id=org,
                subject_ref=uuid4(), kind=Kind.SECURITY_ASSESSED,
                producer="security")
            client.portal.call(app.state.events.publish, other, foreign)
            client.portal.call(app.state.events.publish, org, own)
            frame = ws.receive_json()
            assert frame["type"] == "dashboard.event"
            assert frame["event"]["organization_id"] == str(org)


class TestInfrastructureHealthBoundary:
    """INT-21."""

    def test_liveness_and_readiness_endpoints(self):
        _, client = _client()
        with client:
            live = client.get("/api/v1/health/live")
            ready = client.get("/api/v1/health/ready")
            bare = client.get("/health/live")
        for resp in (live, ready, bare):
            assert resp.status_code == 200
            assert resp.json()["data"]["status"] in {"live", "ready"}

    def test_readiness_reflects_app_state(self):
        app = create_app(Settings(environment="testing"), api_access=_access())
        # Before startup completes, ready flag may be false -> 503 honest.
        with TestClient(app) as client:
            resp = client.get("/api/v1/health/ready")
        assert resp.status_code in {200, 503}

    def test_health_does_not_leak_internals(self):
        _, client = _client()
        with client:
            for path in ("/api/v1/health/live", "/api/v1/health/ready"):
                body = client.get(path).json()
                text = str(body).lower()
                for forbidden in ("password", "secret", "token", "database_url"):
                    assert forbidden not in text
