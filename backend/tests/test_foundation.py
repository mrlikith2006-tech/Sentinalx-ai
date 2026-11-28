from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from starlette.websockets import WebSocketDisconnect

from backend.config import Settings
from backend.main import create_app

BODY = {"model": "local", "input": [{"content": "synthetic"}]}


def test_lifecycle_and_contract():
    app = create_app(Settings(environment="testing"))
    with TestClient(app) as client:
        rid = str(uuid4())
        for path in ("/health", "/health/live", "/health/ready"):
            response = client.get(path, headers={"X-Request-ID": rid})
            assert response.status_code == 200
            assert response.headers["X-Request-ID"] == response.json()["request_id"] == rid
        assert "/v1/inference" in client.get("/openapi.json").json()["paths"]
    assert not app.state.ready


def test_settings_and_limit(monkeypatch):
    monkeypatch.setenv("SENTINEL_REQUESTS_PER_MINUTE", "1")
    with TestClient(create_app()) as client:
        assert client.post("/v1/inference", json=BODY).status_code == 401
        response = client.post("/v1/inference", json=BODY)
        assert response.status_code == 429 and "Retry-After" in response.headers
        assert client.get("/health/ready").is_success
    monkeypatch.setenv("SENTINEL_REQUESTS_PER_MINUTE", "0")
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_validation_and_closed_adapter():
    with TestClient(create_app(Settings())) as client:
        response = client.post("/v1/inference", json={"secret": "sensitive-value"})
        assert response.status_code == 422 and "sensitive-value" not in response.text
        response = client.post("/v1/inference", json=BODY, headers={
            "Authorization": "Bearer synthetic", "X-Request-ID": "invalid"})
        assert response.status_code == 503
        assert UUID(response.json()["error"]["request_id"])


def test_dashboard_subscription():
    settings = Settings(environment="testing", dashboard_token=SecretStr("synthetic-token-for-tests"))
    with TestClient(create_app(settings)) as client:
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/v1/events"):
            pass
        with client.websocket_connect("/v1/events", headers={
            "Authorization": "Bearer synthetic-token-for-tests"}) as ws:
            assert ws.receive_json()["type"] == "dashboard.connected"
