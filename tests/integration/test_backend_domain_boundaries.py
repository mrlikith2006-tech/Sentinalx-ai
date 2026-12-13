"""Backend <-> domain-service boundary tests.

INT-04 ML inference, INT-05 knowledge/RAG, INT-06 privacy, INT-07 digital
twin — all reach the backend through the same DomainService.submit
protocol on POST /api/v1/<domain>. The owning services' internals are
exercised in their own boundary files; here we verify the transport
contract: authz action naming, request schemas, receipt validation,
501/503 failure states, timeout isolation, and identity propagation.

MOCK-BASED: domain_services entries are recording doubles — no real ML,
knowledge, privacy or twin service is wired (Phase 8, Claude Code).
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
from backend.main import create_app

pytestmark = [pytest.mark.integration]

BASE = "/api/v1"
AUTH = {"Authorization": "Bearer synthetic"}

OPERATIONS = {
    "/security/assessments": ("security.assessments.submit", {"evidence_ref": str(uuid4())}),
    "/behavior": ("behavior.submit", {"evidence_ref": str(uuid4()), "agent_ref": str(uuid4())}),
    "/graph": ("graph.submit", {"evidence_ref": str(uuid4()), "graph_ref": str(uuid4())}),
    "/explainability": ("explainability.submit", {"evidence_ref": str(uuid4()), "decision_id": str(uuid4())}),
    "/mcp": ("mcp.submit", {"evidence_ref": str(uuid4()), "tool_ref": str(uuid4())}),
    "/rag": ("rag.submit", {"evidence_ref": str(uuid4()), "collection_ref": str(uuid4())}),
    "/privacy": ("privacy.submit", {"evidence_ref": str(uuid4()), "policy_ref": str(uuid4())}),
    "/digital-twin": ("digital-twin.submit", {"evidence_ref": str(uuid4()), "scenario_ref": str(uuid4())}),
    "/reports": ("reports.submit", {"evidence_ref": str(uuid4()), "experiment_ref": str(uuid4())}),
}


def _access(identity=None):
    return Mock(
        authenticate=AsyncMock(return_value=identity or Identity(
            organization_id=uuid4(), agent_ref=uuid4())),
        authorize=AsyncMock(return_value=True),
    )


def _client(domain_services=None, access=None):
    app = create_app(Settings(environment="testing"),
                     api_access=access or _access(),
                     domain_services=domain_services or {})
    return app, TestClient(app)


def _service(operation_id=None, delay=0.0, exc=None):
    calls = []

    class Recorder:
        async def submit(self, operation, identity, request, request_id):
            calls.append({"operation": operation, "identity": identity,
                          "request": request, "request_id": request_id})
            if delay:
                await asyncio.sleep(delay)
            if exc:
                raise exc
            return ServiceReceipt(operation_id=operation_id or uuid4(),
                                  status="accepted")
    return Recorder(), calls


class TestSubmitProtocol:
    @pytest.mark.parametrize("case", OPERATIONS.items(), ids=list(OPERATIONS))
    def test_submit_returns_202_envelope(self, case):
        path, (operation, body) = case
        svc, calls = _service()
        _, client = _client({operation: svc})
        with client:
            resp = client.post(f"{BASE}{path}", json=body, headers=AUTH)
        assert resp.status_code == 202, resp.text[:300]
        payload = resp.json()
        assert payload["data"]["status"] == "accepted"
        assert payload["data"]["operation_id"]
        assert payload["request_id"]
        assert calls and calls[0]["operation"] == operation

    @pytest.mark.parametrize("case", OPERATIONS.items(), ids=list(OPERATIONS))
    def test_submit_requires_matching_operation_key(self, case):
        """A service registered under the wrong key is never invoked."""
        path, (_, body) = case
        svc, calls = _service()
        _, client = _client({"wrong.operation.submit": svc})
        with client:
            resp = client.post(f"{BASE}{path}", json=body, headers=AUTH)
        assert resp.status_code == 501
        assert resp.json()["error"]["code"] == "not_implemented"
        assert not calls

    def test_missing_adapter_is_501_for_every_domain(self):
        _, client = _client({})
        with client:
            for path, (_, body) in OPERATIONS.items():
                resp = client.post(f"{BASE}{path}", json=body, headers=AUTH)
                assert resp.status_code == 501, path
                assert resp.json()["error"]["code"] == "not_implemented"

    def test_adapter_exception_is_503_not_500(self):
        svc, _calls = _service(exc=RuntimeError("owner adapter boom"))
        _, client = _client({"behavior.submit": svc})
        with client:
            resp = client.post(f"{BASE}/behavior",
                               json=OPERATIONS["/behavior"][1], headers=AUTH)
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "dependency_unavailable"

    def test_adapter_timeout_is_bounded(self):
        """The 3s submit deadline isolates slow owner adapters."""
        svc, _ = _service(delay=3.5)
        _, client = _client({"graph.submit": svc})
        with client:
            resp = client.post(f"{BASE}/graph",
                               json=OPERATIONS["/graph"][1], headers=AUTH)
        assert resp.status_code == 503

    def test_invalid_receipt_rejected(self):
        class BadReceipt:
            async def submit(self, *a):
                return {"operation_id": "not-a-uuid", "status": "done"}
        _, client = _client({"rag.submit": BadReceipt()})
        with client:
            resp = client.post(f"{BASE}/rag",
                               json=OPERATIONS["/rag"][1], headers=AUTH)
        assert resp.status_code == 503

    def test_request_body_schema_enforced(self):
        _, client = _client({})
        with client:
            # BehaviorRequest requires agent_ref
            resp = client.post(f"{BASE}/behavior",
                               json={"evidence_ref": str(uuid4())}, headers=AUTH)
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == "invalid_request"
            # Unknown fields rejected (extra=forbid contract)
            resp = client.post(
                f"{BASE}/rag",
                json={**OPERATIONS["/rag"][1], "injected": "field"},
                headers=AUTH)
            assert resp.status_code == 422

    def test_authz_uses_operation_scoped_action(self):
        access = _access()
        svc, _calls = _service()
        _, client = _client({"privacy.submit": svc}, access=access)
        with client:
            client.post(f"{BASE}/privacy",
                        json=OPERATIONS["/privacy"][1], headers=AUTH)
        action = access.authorize.await_args.args[1]
        assert action == "privacy.submit"

    def test_identity_and_request_id_propagate(self):
        ident = Identity(organization_id=uuid4(), agent_ref=uuid4())
        svc, calls = _service()
        _, client = _client({"reports.submit": svc}, access=_access(ident))
        with client:
            resp = client.post(f"{BASE}/reports",
                               json=OPERATIONS["/reports"][1], headers=AUTH)
        assert resp.status_code == 202
        call = calls[0]
        assert call["identity"].organization_id == ident.organization_id
        assert call["request_id"] is not None


class TestDomainContractShapes:
    """Contract-level assertions tying submit bodies to owner DTOs."""

    def test_analysis_request_family_matches_routes(self):
        from backend.contracts import rest

        pairs = {
            "/behavior": rest.BehaviorRequest,
            "/graph": rest.GraphRequest,
            "/explainability": rest.ExplanationRequest,
            "/mcp": rest.ToolReviewRequest,
            "/rag": rest.RetrievalRequest,
            "/privacy": rest.PrivacyRequest,
            "/digital-twin": rest.SimulationRequest,
            "/reports": rest.ReportRequest,
        }
        for cls in pairs.values():
            assert issubclass(cls, rest.AnalysisRequest)
            assert cls.model_config.get("extra") == "forbid"

    def test_ml_contracts_advisory_only(self):
        """INT-04/INT-11 note: ml_engine assessment DTOs carry scores and
        labels, never permission grants — verified at contract level."""
        from ml_engine.multi_agent import contracts as mc

        forbidden = {"permission", "grant", "authorize", "allow", "role_grant"}
        for name, obj in vars(mc).items():
            if isinstance(obj, type) and hasattr(obj, "model_fields"):
                assert not (set(obj.model_fields) & forbidden), (
                    f"{name} exposes permission-like fields: "
                    f"{set(obj.model_fields) & forbidden}"
                )

    def test_twin_simulation_request_shape(self):
        from backend.contracts.rest import SimulationRequest

        fields = set(SimulationRequest.model_fields)
        assert "evidence_ref" in fields and "scenario_ref" in fields

    def test_knowledge_retrieval_request_shape(self):
        from backend.contracts.rest import RetrievalRequest

        assert "collection_ref" in RetrievalRequest.model_fields
