from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from backend.config import Settings
from backend.contracts.gateway import Identity
from backend.contracts.rest import ServiceReceipt
from backend.contracts.security_events import DashboardConnected, Event, Kind
from backend.main import create_app

BASE = "/api/v1"
AUTH = {"Authorization": "Bearer synthetic"}


@pytest.fixture
def api_client():
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    access = Mock(authenticate=AsyncMock(return_value=identity), authorize=AsyncMock(return_value=True))
    with TestClient(create_app(Settings(environment="testing"), api_access=access)) as client:
        yield client, access, identity


def test_documented_surface(api_client):
    client, _, _ = api_client
    paths = client.get("/openapi.json").json()["paths"]
    names = ["health", "agents", "sessions", "security/assessments", "risk/assessments", "events", "approvals", "policies", "audit", "models", "behavior", "graph", "explainability", "mcp", "rag", "privacy", "digital-twin", "experiments", "benchmarks", "dashboard", "reports", "settings"]
    for name in names:
        spec = paths[f"{BASE}/{name}"]
        for method in spec.values():
            assert method["responses"]
            if name != "health":
                assert method["security"]
    assert client.get(BASE + "/health").is_success
    assert client.get(BASE + "/health/ready").is_success
    assert client.get(BASE + "/settings", headers=AUTH).json()["data"].keys() == {
        "api_version", "max_page_size", "requests_per_minute"}


def test_auth_and_unavailable_storage(api_client):
    client, access, identity = api_client
    path = BASE + "/agents"
    assert client.get(path).status_code == 401
    access.authorize.return_value = False
    assert client.get(path, headers=AUTH).status_code == 403
    access.authorize.assert_awaited_with(identity, "agents.read", None)
    access.authorize.return_value = True
    assert client.get(path, headers=AUTH).status_code == 503
    access.authenticate.side_effect = RuntimeError("sensitive")
    r = client.get(path, headers=AUTH)
    assert r.status_code == 503 and "sensitive" not in r.text
    assert r.json()["error"]["request_id"] == r.headers["x-request-id"]


@pytest.mark.parametrize("query", ["limit=0", "offset=-1", "limit=101", "sort=credential", "since=invalid",
                                   "id=bad", "organization_id=forged"])
def test_invalid_collection_query(api_client, query):
    client, _, _ = api_client
    assert client.get(f"{BASE}/events?{query}", headers=AUTH).status_code == 422


def test_page_scope_filter_sort(api_client):
    client, _, identity = api_client
    events = []
    for org in (identity.organization_id, uuid4(), identity.organization_id):
        event = Event(kind=Kind.AGENT_STARTED, organization_id=org, subject_ref=uuid4(),
                      correlation_id=uuid4(), producer="runtime",
                      occurred_at=datetime(2026, 1, 1, tzinfo=UTC))
        client.portal.call(client.app.state.events.publish, org, event)
        events.append(event)
    path = BASE + "/events"
    first = client.get(path + "?limit=1&sort=created_at", headers=AUTH).json()["data"]
    ordered = sorted((events[0].event_id, events[2].event_id))
    assert first["has_more"] and first["items"][0]["event_id"] == str(ordered[0])
    second = client.get(path + "?limit=1&sort=created_at&offset=1", headers=AUTH).json()["data"]
    assert not second["has_more"] and second["items"][0]["event_id"] == str(ordered[1])
    assert not client.get(path, params={"since": "2026-01-02T00:00:00Z"}, headers=AUTH).json()["data"]["items"]
    assert not client.get(path + "?id=" + str(events[1].event_id), headers=AUTH).json()["data"]["items"]


def test_domain_contract_and_adapter(api_client):
    client, _, _ = api_client
    body = {"evidence_ref": str(uuid4()), "graph_ref": str(uuid4())}
    path = BASE + "/graph"
    assert client.post(path, json=body | {"organization_id": str(uuid4())}, headers=AUTH).status_code == 422
    r = client.post(path, json=body, headers=AUTH)
    assert r.status_code == 501 and r.json()["error"]["code"] == "not_implemented"
    assert not r.json()["error"]["retryable"]
    service = Mock(submit=AsyncMock(return_value=ServiceReceipt(operation_id=uuid4(), status="accepted")))
    client.app.state.domain_services["graph.submit"] = service
    assert client.post(path, json=body, headers=AUTH).status_code == 202
    service.submit.assert_awaited_once()


def test_risk_collection_and_resource_scope(api_client):
    client, access, identity = api_client
    path = BASE + "/risk/assessments"
    r = client.post(path, headers=AUTH, json={})
    assert r.status_code == 201
    report = r.json()["data"]
    assert report["explanation"]["category"] == "UNKNOWN"
    assert client.get(path, headers=AUTH).json()["data"]["items"] == [report]
    assert client.get(path + "/" + report["assessment_id"], headers=AUTH).json()["data"] == report
    access.authenticate.return_value = Identity(organization_id=uuid4(), agent_ref=identity.agent_ref)
    assert client.get(path + "/" + report["assessment_id"], headers=AUTH).status_code == 404


def test_websocket_contract():
    settings = Settings(environment="testing", dashboard_token=SecretStr("synthetic-dashboard-token"))
    with TestClient(create_app(settings)) as client:
        path = BASE + "/events/ws"
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(path):
            pass
        with client.websocket_connect(path, headers={"Authorization": "Bearer synthetic-dashboard-token"}) as ws:
            assert DashboardConnected.model_validate(ws.receive_json()).version == 1


@pytest.mark.parametrize(("path", "field"), [
    ("security/assessments", None), ("behavior", "agent_ref"), ("graph", "graph_ref"),
    ("explainability", "decision_id"), ("mcp", "tool_ref"), ("rag", "collection_ref"),
    ("privacy", "policy_ref"), ("digital-twin", "scenario_ref"), ("reports", "experiment_ref"),
])
def test_unconnected_operations_never_return_mock_findings(api_client, path, field):
    client, _, _ = api_client
    body = {"evidence_ref": str(uuid4())}
    if field:
        body[field] = str(uuid4())
    response = client.post(f"{BASE}/{path}", headers=AUTH, json=body)
    assert response.status_code == 501 and "data" not in response.json()


def test_exported_contracts_match_runtime():
    import json
    from pathlib import Path

    from backend.contracts.export_api import schemas

    for name, schema in schemas().items():
        published = Path(__file__).resolve().parents[1] / "contracts" / name
        assert json.loads(published.read_text(encoding="utf-8")) == schema
