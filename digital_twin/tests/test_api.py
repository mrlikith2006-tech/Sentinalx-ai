from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from digital_twin.api.app import create_app

ORG_A = str(uuid4())
ORG_B = str(uuid4())
HA = {"Authorization": f"Bearer dev-{ORG_A}"}
HB = {"Authorization": f"Bearer dev-{ORG_B}"}


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_auth_required(client):
    assert client.get("/v1/simulations").status_code == 401
    assert client.post("/v1/simulations", json={"name": "x"}).status_code == 401


def test_create_and_lifecycle(client):
    r = client.post("/v1/simulations",
                    json={"name": "t", "scenario_id": "session_lifecycle"},
                    headers=HA)
    assert r.status_code == 201
    sid = r.json()["simulation_id"]
    assert r.json()["state"] == "pending"

    r = client.post(f"/v1/simulations/{sid}/start", headers=HA)
    assert r.status_code == 200 and r.json()["state"] == "running"

    r = client.post(f"/v1/simulations/{sid}/pause", headers=HA)
    assert r.status_code == 200 and r.json()["state"] == "paused"

    r = client.post(f"/v1/simulations/{sid}/resume", headers=HA)
    assert r.status_code == 200 and r.json()["state"] == "running"

    r = client.post(f"/v1/simulations/{sid}/cancel", headers=HA)
    assert r.status_code == 200 and r.json()["state"] == "cancelled"


def test_invalid_scenario_rejected(client):
    r = client.post("/v1/simulations",
                    json={"name": "t", "scenario_id": "nonexistent"},
                    headers=HA)
    assert r.status_code == 400


def test_org_isolation(client):
    r = client.post("/v1/simulations", json={"name": "a-sim"}, headers=HA)
    sid = r.json()["simulation_id"]
    # org B cannot see org A's simulation
    r = client.get(f"/v1/simulations/{sid}", headers=HB)
    assert r.status_code == 404
    # org B cannot create in org A
    r = client.post("/v1/simulations",
                    json={"name": "x", "organization_id": ORG_A}, headers=HB)
    assert r.status_code == 403


def test_list_and_history(client):
    client.post("/v1/simulations", json={"name": "h1"}, headers=HA)
    r = client.get("/v1/simulations", headers=HA)
    assert r.status_code == 200
    assert r.json()["total"] >= 1
    r = client.get("/v1/simulations/history", headers=HA)
    assert r.status_code == 200


def test_dataset_generation(client):
    r = client.post("/v1/datasets/generate",
                    json={"config": {"orgs": 2, "agents_per_org": 2,
                                     "departments_per_org": 2,
                                     "employees_per_dept": 2}},
                    headers=HA)
    assert r.status_code == 201
    body = r.json()
    assert body["entities"] > 0
    assert body["license_id"]
    assert len(body["content_sha256"]) == 64


def test_policy_simulate(client):
    baseline = {"name": "b", "grants": [{"permission": "documents.read"}]}
    candidate = {"name": "c", "version": "v2", "grants": []}
    r = client.post("/v1/policy/simulate",
                    json={"baseline": baseline, "candidate": candidate,
                          "requests": []}, headers=HA)
    assert r.status_code == 200
    assert "comparison" in r.json() and "report_hash" in r.json()


def test_benchmark_submit_and_poll(client):
    r = client.post("/v1/benchmarks",
                    json={"benchmark": "latency", "profile": "lightweight"},
                    headers=HA)
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    import time
    for _ in range(30):
        r = client.get(f"/v1/benchmarks/{job_id}", headers=HA)
        if r.json()["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)
    assert r.json()["status"] in ("completed", "failed")


def test_resource_report(client):
    r = client.get("/v1/resources", headers=HA)
    assert r.status_code == 200
    assert "active_simulations" in r.json()


def test_openapi_schema(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    paths = r.json()["paths"]
    assert "/v1/simulations" in paths
    assert "/v1/datasets/generate" in paths
    assert "/v1/benchmarks" in paths
