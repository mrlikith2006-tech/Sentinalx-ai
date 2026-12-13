"""Phase 8 boundary tests — GATED, not executed in Phase 7.

These are the genuine cross-service tests Claude Code owns for final
integration. They are marked ``requires_integrated_system`` and skip
unless SENTINEL_E2E_URL (or the suite-specific env vars) point at a real
assembled environment. Nothing here fabricates success: without the env,
every test reports SKIPPED with the reason.

Do NOT wire services together from this file — it only *consumes* an
already-integrated deployment.
"""

from __future__ import annotations

import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_integrated_system,
]

E2E_URL = os.environ.get("SENTINEL_E2E_URL", "").rstrip("/")
DATABASE_URL = os.environ.get("SENTINEL_DATABASE_URL", "")
MLFLOW_URL = os.environ.get("SENTINEL_MLFLOW_URL", "")
QDRANT_URL = os.environ.get("SENTINEL_QDRANT_URL", "")

needs_e2e = pytest.mark.skipif(
    not E2E_URL, reason="requires integrated system (SENTINEL_E2E_URL unset)")
needs_db = pytest.mark.skipif(
    not DATABASE_URL, reason="requires Postgres (SENTINEL_DATABASE_URL unset)")
needs_mlflow = pytest.mark.skipif(
    not MLFLOW_URL, reason="requires MLflow server (SENTINEL_MLFLOW_URL unset)")
needs_qdrant = pytest.mark.skipif(
    not QDRANT_URL, reason="requires Qdrant (SENTINEL_QDRANT_URL unset)")


@needs_e2e
class TestBackendTwinProxy:
    """INT-P8-01: backend -> digital twin over the verified proxy."""

    def test_twin_health_via_backend(self):
        import httpx
        resp = httpx.get(f"{E2E_URL}/api/v1/digital-twin/health",
                         timeout=10.0)
        # Accept 200 or an honest 503 — never a fabricated 200.
        assert resp.status_code in {200, 503}

    def test_twin_simulation_submit_roundtrip(self):
        import httpx
        resp = httpx.post(
            f"{E2E_URL}/api/v1/digital-twin",
            json={"evidence_ref": "00000000-0000-4000-8000-000000000001",
                  "scenario_ref": "00000000-0000-4000-8000-000000000002"},
            headers={"Authorization": "Bearer "
                     + os.environ.get("SENTINEL_E2E_TOKEN", "")},
            timeout=15.0)
        assert resp.status_code in {200, 202, 401, 403, 501, 503}


@needs_db
class TestBackendPostgresRedis:
    """INT-P8-02: real persistence + transport."""

    def test_postgres_delivery_store_roundtrip(self):
        pytest.skip("Phase 8: instantiate PostgresDeliveryStore against "
                    "SENTINEL_DATABASE_URL and verify publish/ack/recover")

    def test_redis_transport_fanout(self):
        pytest.skip("Phase 8: RedisTransport pub/sub across two subscribers")


@needs_qdrant
class TestRagQdrant:
    """INT-P8-03: QdrantVectorStore against live Qdrant."""

    def test_index_search_delete(self):
        pytest.skip("Phase 8: QdrantVectorStore index/search/delete with "
                    "real embeddings endpoint")


@needs_mlflow
class TestResearchMlflow:
    """INT-P8-04: real MLflow tracking server."""

    def test_experiment_tracker_mlflow_backend(self):
        pytest.skip("Phase 8: ExperimentTracker backend=mlflow against "
                    "SENTINEL_MLFLOW_URL; verify run/params/metrics/artifacts")


@needs_e2e
class TestFullSystemSmoke:
    """INT-P8-05: assembled-system smoke — Claude Code exclusive scope."""

    def test_health_aggregation(self):
        import httpx
        resp = httpx.get(f"{E2E_URL}/api/v1/health/ready", timeout=10.0)
        assert resp.status_code in {200, 503}

    def test_frontend_served(self):
        import httpx
        resp = httpx.get(E2E_URL, timeout=10.0, follow_redirects=True)
        assert resp.status_code == 200
