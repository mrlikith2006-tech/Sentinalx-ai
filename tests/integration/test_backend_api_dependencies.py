"""Integration tests for independent access verification, domain-service
adapters, risk endpoints and tenant-scoped event listing.

Every dependency is an injected synthetic double; failures must surface as
explicit 401/403/503/501 states — never silent success.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.contracts.gateway import Identity
from backend.contracts.rest import ServiceReceipt
from backend.contracts.security_events import Event, Kind
from backend.main import create_app

pytestmark = [pytest.mark.integration]

BASE = "/api/v1"
AUTH = {"Authorization": "Bearer synthetic"}


def identity(org=None) -> Identity:
    return Identity(organization_id=org or uuid4(), agent_ref=uuid4())


def access(identity_value: Identity | None = None, allow: bool = True):
    return Mock(
        authenticate=AsyncMock(return_value=identity_value or identity()),
        authorize=AsyncMock(return_value=allow),
    )


def client_with(**kwargs: object):
    app = create_app(Settings(environment="testing"), **kwargs)  # type: ignore[arg-type]
    return app, TestClient(app)


class TestAccessVerification:
    @pytest.mark.parametrize("path", [
        "/api/v1/agents", "/api/v1/sessions", "/api/v1/approvals",
        "/api/v1/policies", "/api/v1/audit", "/api/v1/models",
        "/api/v1/experiments", "/api/v1/benchmarks",
        "/api/v1/security/assessments", "/api/v1/risk/assessments",
        "/api/v1/events", "/api/v1/dashboard", "/api/v1/settings",
    ])
    def test_missing_credential_is_401(self, path: str) -> None:
        _, client = client_with(api_access=access())
        with client:
            assert client.get(path).status_code == 401

    def test_no_access_service_is_explicit_503(self) -> None:
        _, client = client_with()  # api_access=None
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "dependency_unavailable"

    def test_authorization_denial_is_403(self) -> None:
        _, client = client_with(api_access=access(allow=False))
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "authorization_denied"

    def test_authenticate_exception_sanitized(self) -> None:
        bad = access()
        bad.authenticate.side_effect = RuntimeError("ldap secret detail")
        _, client = client_with(api_access=bad)
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 503
            assert "ldap secret" not in response.text

    def test_authorize_exception_fails_closed(self) -> None:
        bad = access()
        bad.authorize.side_effect = RuntimeError("policy engine down")
        _, client = client_with(api_access=bad)
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 503

    def test_identity_shape_validated(self) -> None:
        bad = access()
        bad.authenticate.return_value = {"organization_id": "not-a-uuid"}
        _, client = client_with(api_access=bad)
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 503

    def test_slow_access_adapter_times_out(self) -> None:
        async def slow(credential: str) -> Identity:
            await asyncio.sleep(10)
            return identity()

        access_slow = Mock(authenticate=slow, authorize=AsyncMock(return_value=True))
        _, client = client_with(api_access=access_slow)
        with client:
            response = client.get("/api/v1/agents", headers=AUTH)
            assert response.status_code == 503


class TestDomainServiceRoutes:
    PATHS = [
        ("/api/v1/security/assessments", {"evidence_ref": str(uuid4())}),
        ("/api/v1/behavior", {"evidence_ref": str(uuid4()), "agent_ref": str(uuid4())}),
        ("/api/v1/graph", {"evidence_ref": str(uuid4()), "graph_ref": str(uuid4())}),
        ("/api/v1/explainability", {"evidence_ref": str(uuid4()), "decision_id": str(uuid4())}),
        ("/api/v1/mcp", {"evidence_ref": str(uuid4()), "tool_ref": str(uuid4())}),
        ("/api/v1/rag", {"evidence_ref": str(uuid4()), "collection_ref": str(uuid4())}),
        ("/api/v1/privacy", {"evidence_ref": str(uuid4()), "policy_ref": str(uuid4())}),
        ("/api/v1/digital-twin", {"evidence_ref": str(uuid4()), "scenario_ref": str(uuid4())}),
        ("/api/v1/reports", {"evidence_ref": str(uuid4()), "experiment_ref": str(uuid4())}),
    ]

    @pytest.mark.parametrize("path,body", PATHS)
    def test_unregistered_adapter_is_501(self, path: str, body: dict) -> None:
        _, client = client_with(api_access=access())
        with client:
            response = client.post(path, json=body, headers=AUTH)
            assert response.status_code == 501
            assert response.json()["error"]["code"] == "not_implemented"

    def test_registered_adapter_returns_receipt(self) -> None:
        receipt = ServiceReceipt(operation_id=uuid4(), status="accepted")
        service = Mock(submit=AsyncMock(return_value=receipt))
        _, client = client_with(api_access=access(),
                                domain_services={"behavior.submit": service})
        path, body = self.PATHS[1]
        with client:
            response = client.post(path, json=body, headers=AUTH)
            assert response.status_code == 202
            assert response.json()["data"]["operation_id"] == str(receipt.operation_id)
            # Adapter received verified identity + opaque request only.
            args = service.submit.await_args.args
            assert args[0] == "behavior.submit"
            assert isinstance(args[1], Identity)

    def test_adapter_failure_is_503(self) -> None:
        service = Mock(submit=AsyncMock(side_effect=RuntimeError("worker exploded")))
        _, client = client_with(api_access=access(),
                                domain_services={"graph.submit": service})
        path, body = self.PATHS[2]
        with client:
            response = client.post(path, json=body, headers=AUTH)
            assert response.status_code == 503
            assert "worker exploded" not in response.text

    def test_adapter_api_error_mapped(self) -> None:
        from backend.core.exceptions import ApiError

        service = Mock(submit=AsyncMock(
            side_effect=ApiError(403, "internal_policy", "deny detail")))
        _, client = client_with(api_access=access(),
                                domain_services={"mcp.submit": service})
        path, body = self.PATHS[4]
        with client:
            response = client.post(path, json=body, headers=AUTH)
            # public_adapter_error maps non-401/403 to 503; 403 → authorization_denied
            assert response.status_code in (403, 503)
            assert "deny detail" not in response.text

    def test_adapter_timeout_is_503(self) -> None:
        async def slow(*args: object, **kwargs: object) -> ServiceReceipt:
            await asyncio.sleep(10)
            return ServiceReceipt(operation_id=uuid4(), status="accepted")

        service = Mock(submit=slow)
        _, client = client_with(api_access=access(),
                                domain_services={"rag.submit": service})
        path, body = self.PATHS[5]
        with client:
            response = client.post(path, json=body, headers=AUTH)
            assert response.status_code == 503

    @pytest.mark.parametrize("path,body", PATHS)
    def test_invalid_body_rejected(self, path: str, body: dict) -> None:
        _, client = client_with(api_access=access())
        with client:
            bad = {k: v for k, v in body.items() if k != "evidence_ref"}
            response = client.post(path, json=bad, headers=AUTH)
            assert response.status_code == 422


class TestRiskEndpoints:
    def risk_access(self, org=None, allow: bool = True):
        ident = identity(org)
        return ident, Mock(
            authenticate=AsyncMock(return_value=ident),
            authorize=AsyncMock(return_value=allow))

    def test_submit_and_get_roundtrip(self) -> None:
        ident, access_mock = self.risk_access()
        _, client = client_with(api_access=access_mock)
        with client:
            response = client.post("/v1/risk-assessments", headers=AUTH, json={})
            assert response.status_code == 201
            assessment_id = response.json()["data"]["assessment_id"]
            fetched = client.get(f"/v1/risk-assessments/{assessment_id}", headers=AUTH)
            assert fetched.status_code == 200
            assert fetched.json()["data"]["assessment_id"] == assessment_id

    def test_get_missing_is_404(self) -> None:
        ident, access_mock = self.risk_access()
        _, client = client_with(api_access=access_mock)
        with client:
            response = client.get(f"/v1/risk-assessments/{uuid4()}", headers=AUTH)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"

    def test_cross_tenant_assessment_invisible(self) -> None:
        ident, access_mock = self.risk_access(org=uuid4())
        _, client = client_with(api_access=access_mock)
        with client:
            created = client.post("/v1/risk-assessments", headers=AUTH, json={})
            aid = created.json()["data"]["assessment_id"]
            # Second identity in a different org cannot read it.
            other = identity(uuid4())
            access_mock.authenticate.return_value = other
            access_mock.authorize.return_value = True
            response = client.get(f"/v1/risk-assessments/{aid}", headers=AUTH)
            assert response.status_code == 404

    def test_no_credential_401(self) -> None:
        _, client = client_with(api_access=access())
        with client:
            assert client.post("/v1/risk-assessments", json={}).status_code == 401

    def test_access_denial_blocks_submit(self) -> None:
        ident, access_mock = self.risk_access(allow=False)
        _, client = client_with(api_access=access_mock)
        with client:
            response = client.post("/v1/risk-assessments", headers=AUTH, json={})
            assert response.status_code == 403


class TestTenantScopedEvents:
    def test_events_listing_uses_verified_org_only(self) -> None:
        org = uuid4()
        other_org = uuid4()
        app = create_app(Settings(environment="testing"),
                         api_access=access(identity(org)))
        # Seed the in-memory delivery store with tenant + foreign events.
        mine = Event(kind=Kind.SERVICE_FAILED, producer="monitor",
                     organization_id=org, subject_ref=uuid4(), correlation_id=uuid4())
        foreign = Event(kind=Kind.SERVICE_FAILED, producer="monitor",
                        organization_id=other_org, subject_ref=uuid4(),
                        correlation_id=uuid4())

        async def seed() -> None:
            await app.state.events.store.reserve(mine)
            await app.state.events.store.reserve(foreign)
            await app.state.events.store.finish(mine, "delivered")

        with TestClient(app) as client:
            # portal runs the app's loop; seed via portal call.
            assert client.portal is not None
            client.portal.call(seed)
            response = client.get("/api/v1/events", headers=AUTH)
            assert response.status_code == 200
            ids = [i["event_id"] for i in response.json()["data"]["items"]]
            assert str(mine.event_id) in ids
            assert str(foreign.event_id) not in ids

    def test_events_requires_permission(self) -> None:
        _, client = client_with(api_access=access(allow=False))
        with client:
            assert client.get("/api/v1/events", headers=AUTH).status_code == 403
