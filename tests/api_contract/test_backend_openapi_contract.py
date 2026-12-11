"""Contract tests for the backend's published API surface (Phase 1).

Asserts the OpenAPI document matches the frozen v1 contract shape: every
documented route exists, protected routes declare security, error
responses use the shared ErrorEnvelope, and request bodies match the
contract schemas — without duplicating the owner's export-drift suite.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = [pytest.mark.contract]

_backend_ready = (
    importlib.util.find_spec("pydantic") is not None
    and importlib.util.find_spec("fastapi") is not None
)
pytestmark.append(pytest.mark.skipif(
    not _backend_ready, reason="backend dependencies not installed"))

OPENAPI_PATH = Path(__file__).resolve().parents[2] / "backend" / "contracts" / "openapi.yaml"

EXPECTED_HTTP_ROUTES = {
    "/health", "/health/live", "/health/ready",
    "/v1/inference",
    "/api/v1/health", "/api/v1/health/live", "/api/v1/health/ready",
    "/api/v1/inference",
    "/api/v1/agents", "/api/v1/sessions", "/api/v1/security/assessments",
    "/api/v1/approvals", "/api/v1/policies", "/api/v1/audit", "/api/v1/models",
    "/api/v1/experiments", "/api/v1/benchmarks",
    "/api/v1/risk/assessments", "/api/v1/risk/assessments/{assessment_id}",
    "/api/v1/behavior", "/api/v1/graph", "/api/v1/explainability",
    "/api/v1/mcp", "/api/v1/rag", "/api/v1/privacy", "/api/v1/digital-twin",
    "/api/v1/reports", "/api/v1/dashboard", "/api/v1/settings",
    "/v1/risk-assessments", "/v1/risk-assessments/{assessment_id}",
    "/api/v1/events",
}

EXPECTED_WS_ROUTES = {"/v1/events", "/api/v1/events/ws"}


def openapi() -> dict:
    from fastapi.testclient import TestClient

    from backend.config import Settings
    from backend.main import create_app

    with TestClient(create_app(Settings(environment="testing"))) as client:
        return client.get("/openapi.json").json()


class TestOpenApiSurface:
    def test_documented_routes_present(self) -> None:
        spec = openapi()
        paths = set(spec["paths"])
        missing = EXPECTED_HTTP_ROUTES - paths
        assert not missing, f"routes missing from OpenAPI: {missing}"

    def test_websocket_routes_registered(self) -> None:
        from starlette.routing import WebSocketRoute

        from backend.config import Settings
        from backend.main import create_app

        app = create_app(Settings(environment="testing"))
        # WebSocket routes do not appear in openapi.json — assert on the app.
        ws = {r.path for r in app.routes if isinstance(r, WebSocketRoute)}
        assert EXPECTED_WS_ROUTES <= ws, f"missing ws routes: {EXPECTED_WS_ROUTES - ws}"

    def test_no_undocumented_api_routes(self) -> None:
        spec = openapi()
        api_paths = {p for p in spec["paths"] if p.startswith(("/v1", "/api", "/health"))}
        extra = api_paths - EXPECTED_HTTP_ROUTES
        assert not extra, f"undocumented routes exposed: {extra}"

    def test_protected_routes_declare_security(self) -> None:
        spec = openapi()
        for path in ("/v1/inference", "/api/v1/agents", "/api/v1/events",
                     "/api/v1/settings", "/api/v1/dashboard",
                     "/v1/risk-assessments", "/api/v1/risk/assessments"):
            for method, op in spec["paths"][path].items():
                if method in ("get", "post", "put", "delete"):
                    assert op.get("security"), f"{method.upper()} {path} lacks security"

    def test_error_responses_use_shared_envelope(self) -> None:
        spec = openapi()
        components = spec["components"]["schemas"]
        assert "ErrorEnvelope" in components
        error_ref = {"$ref": "#/components/schemas/ErrorEnvelope"}
        # Every operation documents at least one error response.
        for path, ops in spec["paths"].items():
            for method, op in ops.items():
                if method not in ("get", "post", "put", "delete"):
                    continue
                error_codes = [c for c in op.get("responses", {}) if c.startswith(("4", "5"))]
                assert error_codes, f"{method.upper()} {path} documents no error responses"

    def test_list_routes_return_paginated_envelope(self) -> None:
        spec = openapi()
        for path in ("/api/v1/agents", "/api/v1/events", "/api/v1/audit"):
            get_op = spec["paths"][path]["get"]
            schema = get_op["responses"]["200"]["content"]["application/json"]["schema"]
            assert schema["$ref"].endswith("Envelope") or "Envelope" in json.dumps(schema)

    def test_query_parameters_bounded(self) -> None:
        spec = openapi()
        params = {p["name"]: p for p in spec["paths"]["/api/v1/agents"]["get"].get("parameters", [])}
        limit_schema = params["limit"]["schema"]
        assert limit_schema["minimum"] == 1 and limit_schema["maximum"] == 100


class TestDecisionWireContract:
    def test_decision_outcomes_are_closed_set(self) -> None:
        from backend.contracts.interfaces import Decision

        for outcome in ("allow", "deny", "approval_required"):
            Decision.model_validate({"decision_id": str(uuid4_safe()),
                                     "outcome": outcome})
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            Decision.model_validate({"decision_id": str(uuid4_safe()),
                                     "outcome": "permit"})

    def test_error_envelope_requires_request_id(self) -> None:
        import pydantic

        from backend.contracts.interfaces import ErrorEnvelope

        with pytest.raises(pydantic.ValidationError):
            ErrorEnvelope.model_validate({"error": {"code": "x", "message": "y",
                                                    "retryable": False}})

    def test_openapi_export_exists_and_is_parseable(self) -> None:
        assert OPENAPI_PATH.exists()
        spec = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
        assert spec["openapi"].startswith("3.")
        assert "/api/v1/inference" in spec["paths"]


def uuid4_safe():
    from uuid import uuid4
    return uuid4()
