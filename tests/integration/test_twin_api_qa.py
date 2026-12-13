"""Phase 5 digital-twin API integration QA: FastAPI TestClient coverage
of auth, org isolation, simulation lifecycle endpoints, datasets, policy
simulation, benchmarks, scenarios, alerts, research metadata and health.

Uses the documented `Bearer dev-<org_uuid>` dev credential only; no real
auth backend is exercised (Phase 2 wiring is a documented stub).
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from digital_twin.api import app as app_module
from digital_twin.api.app import HISTORY, JOBS, SIMULATIONS, create_app

pytestmark = [pytest.mark.integration]

ORG_A = uuid4()
ORG_B = uuid4()
AUTH_A = {"Authorization": f"Bearer dev-{ORG_A}"}
AUTH_B = {"Authorization": f"Bearer dev-{ORG_B}"}


@pytest.fixture()
def client():
    # Reset module-level state between tests (globals are process-wide).
    SIMULATIONS.clear()
    HISTORY.clear()
    JOBS._jobs.clear()
    c = TestClient(create_app())
    yield c
    SIMULATIONS.clear()
    HISTORY.clear()
    JOBS._jobs.clear()


def _create_sim(client, auth=AUTH_A, **kw):
    body = {"name": "qa-sim"}
    body.update(kw)
    return client.post("/v1/simulations", json=body, headers=auth)


class TestAuthAndHealth:
    def test_health_endpoint(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "healthy"
        assert body["checks"]["engine"] is True

    def test_unauthenticated_rejected(self, client):
        assert client.get("/v1/simulations").status_code == 401
        assert client.post("/v1/simulations", json={"name": "x"}).status_code == 401

    def test_invalid_bearer_rejected(self, client):
        r = client.get("/v1/simulations",
                       headers={"Authorization": "Bearer garbage"})
        assert r.status_code == 401

    def test_metrics_endpoint_prometheus(self, client):
        r = client.get("/metrics")
        assert r.status_code == 200
        assert "text/plain" in r.headers["content-type"]


class TestSimulationLifecycle:
    def test_create_and_get(self, client):
        r = _create_sim(client)
        assert r.status_code == 201
        sim = r.json()
        assert sim["state"] == "pending"
        assert sim["organization_id"] == str(ORG_A)
        got = client.get(f"/v1/simulations/{sim['simulation_id']}",
                         headers=AUTH_A)
        assert got.status_code == 200
        assert got.json()["name"] == "qa-sim"

    def test_unknown_scenario_rejected(self, client):
        r = _create_sim(client, scenario_id="does_not_exist")
        assert r.status_code == 400
        assert r.json()["code"] == "twin.invalid_input"

    def test_valid_scenario_accepted(self, client):
        r = _create_sim(client,
                        scenario_id="routine_assistant_requests")
        assert r.status_code == 201

    def test_cross_org_creation_denied(self, client):
        r = _create_sim(client, organization_id=str(ORG_B))
        assert r.status_code == 403
        assert r.json()["code"] == "twin.forbidden"

    def test_configure_only_when_pending(self, client):
        sim = _create_sim(client).json()
        r = client.post(f"/v1/simulations/{sim['simulation_id']}/config",
                        json={"duration_seconds": 30, "max_events": 100},
                        headers=AUTH_A)
        assert r.status_code == 200
        # Start then configure -> 409.
        client.post(f"/v1/simulations/{sim['simulation_id']}/start",
                    headers=AUTH_A)
        r2 = client.post(f"/v1/simulations/{sim['simulation_id']}/config",
                         json={"duration_seconds": 30}, headers=AUTH_A)
        assert r2.status_code == 409

    def test_start_pause_resume_cancel_flow(self, client, monkeypatch):
        # Slow down the background job so pause/resume land deterministically.
        async def slow_run(s):
            await asyncio.sleep(0.4)
            s["state"] = "completed"
            s["completed_at"] = __import__("datetime").datetime.now(
                __import__("datetime").UTC)
            return {"ok": True}
        monkeypatch.setattr(app_module, "_run_simulation", slow_run)
        sim = _create_sim(client).json()
        sid = sim["simulation_id"]
        r = client.post(f"/v1/simulations/{sid}/start", headers=AUTH_A)
        assert r.status_code == 200 and r.json()["state"] == "running"
        # Pause/resume only valid in the right states.
        assert client.post(f"/v1/simulations/{sid}/pause",
                           headers=AUTH_A).json()["state"] == "paused"
        assert client.post(f"/v1/simulations/{sid}/resume",
                           headers=AUTH_A).json()["state"] == "running"
        r = client.post(f"/v1/simulations/{sid}/cancel", headers=AUTH_A)
        assert r.json()["state"] == "cancelled"
        # Terminal: further transitions rejected.
        assert client.post(f"/v1/simulations/{sid}/start",
                           headers=AUTH_A).status_code == 409

    def test_pause_requires_running(self, client):
        sim = _create_sim(client).json()
        r = client.post(f"/v1/simulations/{sim['simulation_id']}/pause",
                        headers=AUTH_A)
        assert r.status_code == 409

    def test_agent_registration(self, client):
        sim = _create_sim(client).json()
        r = client.post(f"/v1/simulations/{sim['simulation_id']}/agents",
                        json={"name": "fx-agent", "role": "analyst"},
                        headers=AUTH_A)
        assert r.status_code == 200

    def test_org_isolation_404(self, client):
        sim_a = _create_sim(client, auth=AUTH_A).json()
        _create_sim(client, auth=AUTH_B)
        # Org B cannot see org A's simulation.
        r = client.get(f"/v1/simulations/{sim_a['simulation_id']}",
                       headers=AUTH_B)
        assert r.status_code == 404
        # Listings are org-scoped.
        items_a = client.get("/v1/simulations", headers=AUTH_A).json()["items"]
        items_b = client.get("/v1/simulations", headers=AUTH_B).json()["items"]
        assert len(items_a) == 1 and len(items_b) == 1
        assert items_a[0]["simulation_id"] != items_b[0]["simulation_id"]

    def test_history_scoped_to_org(self, client):
        _create_sim(client, auth=AUTH_A)
        _create_sim(client, auth=AUTH_B)
        ha = client.get("/v1/simulations/history", headers=AUTH_A).json()
        hb = client.get("/v1/simulations/history", headers=AUTH_B).json()
        assert ha["total"] == 1 and hb["total"] == 1
        # HistoryEntry does not expose org; scoping verified via totals
        # and distinct simulation_ids per org.
        assert ha["items"][0]["simulation_id"] != \
            hb["items"][0]["simulation_id"]

    def test_events_and_result_endpoints(self, client):
        sim = _create_sim(client).json()
        sid = sim["simulation_id"]
        client.post(f"/v1/simulations/{sid}/start", headers=AUTH_A)
        # Give the job a moment to run.
        import time
        time.sleep(0.3)
        ev = client.get(f"/v1/simulations/{sid}/events", headers=AUTH_A)
        assert ev.status_code == 200
        res = client.get(f"/v1/simulations/{sid}/result", headers=AUTH_A)
        assert res.status_code == 200
        assert res.json()["simulation_id"] == sid


class TestDatasetsAndPolicy:
    def test_dataset_generation_synthetic(self, client):
        r = client.post("/v1/datasets/generate",
                        json={"config": {"orgs": 2, "agents_per_org": 2}},
                        headers=AUTH_A)
        assert r.status_code == 201
        body = r.json()
        assert body["license_id"].startswith("LicenseRef-")
        assert len(body["content_sha256"]) == 64
        assert body["entities"] > 0

    def test_policy_simulate_returns_comparison(self, client):
        r = client.post("/v1/policy/simulate", json={
            "baseline": {"name": "base"},
            "candidate": {"name": "cand"},
            "requests": []}, headers=AUTH_A)
        assert r.status_code == 200
        body = r.json()
        assert "comparison" in body and "report_hash" in body
        assert body["comparison"]["recommendation"]["auto_apply"] is False

    def test_policy_simulate_validates_input(self, client):
        c = TestClient(create_app(), raise_server_exceptions=False)
        r = c.post("/v1/policy/simulate",
                   json={"baseline": {}, "candidate": {}},
                   headers=AUTH_A)
        # Invalid nested config must not silently succeed.
        assert r.status_code != 200

    @pytest.mark.xfail(strict=True, reason="D-TWIN-6: /v1/policy/simulate "
                       "lets PolicyConfig ValidationError escape as HTTP 500 "
                       "instead of a 4xx twin error envelope; owner: Cline")
    def test_policy_simulate_invalid_config_is_4xx(self, client):
        c = TestClient(create_app(), raise_server_exceptions=False)
        r = c.post("/v1/policy/simulate",
                   json={"baseline": {}, "candidate": {}},
                   headers=AUTH_A)
        assert r.status_code in {400, 422}


class TestBenchmarksAndCatalog:
    def test_benchmark_job_lifecycle(self, client):
        r = client.post("/v1/benchmarks",
                        json={"benchmark": "latency", "profile": "lightweight"},
                        headers=AUTH_A)
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        # Poll for completion.
        import time
        for _ in range(50):
            g = client.get(f"/v1/benchmarks/{job_id}", headers=AUTH_A)
            if g.json()["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        body = g.json()
        assert body["status"] in {"completed", "failed"}

    def test_benchmark_org_isolation(self, client):
        r = client.post("/v1/benchmarks",
                        json={"benchmark": "latency", "profile": "lightweight"},
                        headers=AUTH_A)
        job_id = r.json()["job_id"]
        g = client.get(f"/v1/benchmarks/{job_id}", headers=AUTH_B)
        assert g.status_code == 404

    def test_unknown_benchmark_rejected_at_schema(self, client):
        r = client.post("/v1/benchmarks",
                        json={"benchmark": "not-a-benchmark"},
                        headers=AUTH_A)
        assert r.status_code == 422

    def test_scenarios_catalog(self, client):
        r = client.get("/v1/scenarios", headers=AUTH_A)
        assert r.status_code == 200
        assert r.json()["total"] == 15

    def test_alert_catalog(self, client):
        r = client.get("/v1/alerts", headers=AUTH_A)
        assert r.status_code == 200
        rules = r.json()["rules"]
        assert rules
        assert all(rule["severity"] in {"critical", "warning"}
                   for rule in rules)

    def test_research_experiments_metadata(self, client):
        r = client.get("/v1/research/experiments", headers=AUTH_A)
        assert r.status_code == 200
        exps = r.json()["experiments"]
        assert exps
        assert all(e["kind"] in {"component", "mock",
                                 "integration_deferred"} for e in exps)

    def test_resource_report(self, client):
        _create_sim(client)
        r = client.get("/v1/resources", headers=AUTH_A)
        assert r.status_code == 200
        body = r.json()
        assert body["organization_id"] == str(ORG_A)
        assert body["resource_limits"]["max_concurrent_jobs"] == 4
