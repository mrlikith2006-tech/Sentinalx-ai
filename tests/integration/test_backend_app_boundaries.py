"""Integration tests for FastAPI app wiring: lifecycle, middleware,
correlation IDs, rate limiting, health/readiness/liveness and shutdown.

Uses only synthetic settings and in-process doubles — no external services.
"""

from __future__ import annotations

import asyncio
from time import monotonic
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.contracts.interfaces import Decision
from backend.main import create_app

pytestmark = [pytest.mark.integration]

SETTINGS = Settings(environment="testing")
BODY = {"model": "local", "input": [{"content": "synthetic prompt"}]}


class AllowGateway:
    def __init__(self, outcome: str = "allow"):
        self.outcome = outcome

    async def evaluate(self, request, credential: str, *, request_id):
        return Decision(decision_id=uuid4(), outcome=self.outcome,  # type: ignore[arg-type]
                        output="synthetic" if self.outcome == "allow" else None,
                        approval_ref=uuid4() if self.outcome == "approval_required" else None)


def make_client(**kwargs: object):
    app = create_app(SETTINGS, **kwargs)  # type: ignore[arg-type]
    return app, TestClient(app)


class TestApplicationLifecycle:
    def test_lifespan_initializes_and_clears_state(self) -> None:
        app, client = make_client()
        with client:
            assert app.state.ready is True
            assert app.state.settings.environment == "testing"
            assert app.state.events is not None
            assert app.state.risk_engine is not None
            assert app.state.orchestrator is not None
            assert app.state.providers.status()["local"].circuit == "closed"
        # Graceful shutdown: readiness cleared, orchestrator stopped.
        assert app.state.ready is False
        assert app.state.orchestrator._state == "closed"  # noqa: SLF001

    def test_production_without_database_reports_unready(self) -> None:
        app = create_app(Settings(environment="production"))
        with TestClient(app) as client:
            # No DB/Redis in production → dependency stores stay unconfigured.
            assert app.state.events is None
            assert app.state.risk_engine is None
            assert app.state.orchestrator is None
            for path in ("/health/ready", "/api/v1/health/ready"):
                response = client.get(path)
                assert response.status_code == 503
                assert response.json()["error"]["code"] == "dependency_unavailable"

    def test_readiness_reflects_database_health(self) -> None:
        app, client = make_client()
        with client:
            healthy_db = AsyncMock()
            healthy_db.healthy = AsyncMock(return_value=True)
            app.state.database = healthy_db
            assert client.get("/api/v1/health/ready").status_code == 200
            healthy_db.healthy = AsyncMock(return_value=False)
            response = client.get("/api/v1/health/ready")
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "dependency_unavailable"


class TestHealthEndpoints:
    @pytest.mark.parametrize("path", [
        "/health", "/health/live", "/health/ready",
        "/api/v1/health", "/api/v1/health/live", "/api/v1/health/ready",
    ])
    def test_health_surface(self, path: str) -> None:
        _, client = make_client()
        with client:
            response = client.get(path)
            assert response.status_code == 200
            envelope = response.json()
            assert envelope["data"]["status"] in ("live", "ready")
            assert envelope["request_id"] == response.headers["X-Request-ID"]


class TestCorrelationAndErrors:
    def test_valid_request_id_echoed(self) -> None:
        _, client = make_client()
        with client:
            rid = str(uuid4())
            response = client.get("/health", headers={"X-Request-ID": rid})
            assert response.headers["X-Request-ID"] == rid
            assert response.json()["request_id"] == rid

    def test_invalid_request_id_regenerated(self) -> None:
        _, client = make_client()
        with client:
            response = client.get("/health", headers={"X-Request-ID": "not-a-uuid"})
            header = response.headers["X-Request-ID"]
            assert header != "not-a-uuid"
            assert str(UUID(header)) == header

    def test_unmatched_route_returns_envelope_404(self) -> None:
        _, client = make_client()
        with client:
            response = client.get("/no/such/route")
            assert response.status_code == 404
            error = response.json()["error"]
            assert error["code"] == "http_error"
            assert error["request_id"] == response.headers["X-Request-ID"]
            assert error["retryable"] is False

    def test_validation_error_is_sanitized_envelope(self) -> None:
        _, client = make_client()
        with client:
            response = client.post("/v1/inference", json={"secret": "sensitive-marker-123"})
            assert response.status_code == 422
            body = response.json()
            assert body["error"]["code"] == "invalid_request"
            assert "sensitive-marker-123" not in response.text
            assert body["error"]["request_id"] == response.headers["X-Request-ID"]

    def test_internal_error_sanitized_with_correlation(self) -> None:
        app = create_app(SETTINGS)

        @app.get("/qa-boom")
        async def boom() -> None:
            raise RuntimeError("internal detail XYZ-123")

        with TestClient(app) as client:
            response = client.get("/qa-boom")
            assert response.status_code == 500
            assert response.json()["error"]["code"] == "internal_error"
            assert "XYZ-123" not in response.text
            assert response.headers["X-Request-ID"]

    def test_401_carries_bearer_challenge(self) -> None:
        _, client = make_client()
        with client:
            response = client.post("/v1/inference", json=BODY)
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == "Bearer"
            assert response.json()["error"]["code"] == "unauthenticated"


class TestRateLimiting:
    def _limited_client(self, limit: int):
        settings = Settings(environment="testing", requests_per_minute=limit)
        app = create_app(settings)
        return app, TestClient(app)

    def test_limit_enforced_then_window_resets(self) -> None:
        app, client = self._limited_client(2)
        with client:
            for _ in range(2):
                assert client.post("/v1/inference", json=BODY).status_code == 401
            limited = client.post("/v1/inference", json=BODY)
            assert limited.status_code == 429
            assert limited.json()["error"]["code"] == "rate_limited"
            assert int(limited.headers["Retry-After"]) >= 1
            # Health paths are exempt from the counter.
            assert client.get("/health/ready").status_code == 200
            # Simulate window expiry.
            app.state.window_start = monotonic() - 61
            assert client.post("/v1/inference", json=BODY).status_code == 401

    def test_non_api_paths_not_counted(self) -> None:
        app, client = self._limited_client(1)
        with client:
            client.get("/openapi.json")
            client.get("/docs")
            # First counted API request still allowed.
            assert client.post("/v1/inference", json=BODY).status_code == 401


class TestInferenceEndpoint:
    def test_allow_path_returns_decision_envelope(self) -> None:
        _, client = make_client(gateway=AllowGateway("allow"))
        with client:
            response = client.post("/v1/inference", json=BODY,
                                   headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 200
            data = response.json()["data"]
            assert data["outcome"] == "allow" and data["output"] == "synthetic"

    def test_approval_required_returns_202(self) -> None:
        _, client = make_client(gateway=AllowGateway("approval_required"))
        with client:
            response = client.post("/v1/inference", json=BODY,
                                   headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 202
            assert response.json()["data"]["outcome"] == "approval_required"

    def test_deny_maps_to_403(self) -> None:
        _, client = make_client(gateway=AllowGateway("deny"))
        with client:
            response = client.post("/v1/inference", json=BODY,
                                   headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "authorization_denied"

    def test_gateway_error_propagates_as_envelope(self) -> None:
        from backend.core.exceptions import ApiError

        class FailingGateway:
            async def evaluate(self, request, credential: str, *, request_id):
                raise ApiError(503, "dependency_unavailable", "gateway down")

        _, client = make_client(gateway=FailingGateway())
        with client:
            response = client.post("/v1/inference", json=BODY,
                                   headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 503
            assert response.json()["error"]["retryable"] is True

    def test_canonical_route_shares_handler(self) -> None:
        _, client = make_client(gateway=AllowGateway("allow"))
        with client:
            response = client.post("/api/v1/inference", json=BODY,
                                   headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 200
            assert response.json()["data"]["outcome"] == "allow"


class TestWebSocketDelivery:
    """Live event delivery over /api/v1/events/ws (and /v1/events alias)."""

    def _grant_client(self, org=None, expires_in: float = 300):
        from datetime import UTC, datetime, timedelta

        from backend.core.dashboard import DashboardGrant

        org = org or uuid4()
        grant = DashboardGrant(org, datetime.now(UTC) + timedelta(seconds=expires_in))
        access = AsyncMock(return_value=grant)
        app = create_app(SETTINGS, dashboard_access=access)
        return app, TestClient(app), org

    def test_unauthenticated_socket_rejected(self) -> None:
        from starlette.websockets import WebSocketDisconnect

        _, client, _ = self._grant_client()
        with client:
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect("/api/v1/events/ws"):
                    pass

    def test_expired_grant_rejected(self) -> None:
        from starlette.websockets import WebSocketDisconnect

        _, client, _ = self._grant_client(expires_in=-1)
        with client:
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(
                        "/api/v1/events/ws",
                        headers={"Authorization": "Bearer synthetic"}):
                    pass

    def test_invalid_filter_rejected(self) -> None:
        from starlette.websockets import WebSocketDisconnect

        _, client, _ = self._grant_client()
        with client:
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(
                        "/api/v1/events/ws?min_severity=bogus",
                        headers={"Authorization": "Bearer synthetic"}):
                    pass

    def test_tenant_scoped_delivery_and_filters(self) -> None:
        from backend.contracts.security_events import Event, Kind

        app, client, org = self._grant_client()
        headers = {"Authorization": "Bearer synthetic"}
        with client:
            with client.websocket_connect(
                    "/api/v1/events/ws?category=service&min_severity=warning",
                    headers=headers) as ws:
                assert ws.receive_json()["type"] == "dashboard.connected"
                mine = Event(kind=Kind.SERVICE_FAILED, producer="monitor",
                             organization_id=org, subject_ref=uuid4(),
                             correlation_id=uuid4())
                foreign = Event(kind=Kind.SERVICE_FAILED, producer="monitor",
                                organization_id=uuid4(), subject_ref=uuid4(),
                                correlation_id=uuid4())
                info = Event(kind=Kind.SERVICE_HEALTHY, producer="monitor",
                             organization_id=org, subject_ref=uuid4(),
                             correlation_id=uuid4())
                assert client.portal is not None
                client.portal.call(app.state.events.publish, org, mine)
                client.portal.call(app.state.events.publish, foreign.organization_id, foreign)
                client.portal.call(app.state.events.publish, org, info)
                frame = ws.receive_json()
                assert frame["type"] == "dashboard.event"
                assert frame["event"]["event_id"] == str(mine.event_id)
                assert (frame["category"], frame["severity"]) == ("service", "error")

    def test_access_adapter_failure_denies(self) -> None:
        from starlette.websockets import WebSocketDisconnect

        access = AsyncMock(side_effect=RuntimeError("iam down"))
        app = create_app(SETTINGS, dashboard_access=access)
        with TestClient(app) as client:
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(
                        "/api/v1/events/ws",
                        headers={"Authorization": "Bearer synthetic"}):
                    pass
