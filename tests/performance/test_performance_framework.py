"""Contract tests for the centralized performance framework."""

from __future__ import annotations

from pathlib import Path

from tests.performance import harness
from tests.performance.registry import BENCHMARKS, BY_ID, validate_registry

REQ_AREAS = {
    "BEN-API-LAT", "BEN-DB", "SEC-AUTHZ", "SEC-PERM", "SEC-APPROVAL",
    "SEC-MCP", "ML-INFER", "ML-BEHAVIOR", "ML-GRAPH", "ML-EXPLAIN",
    "BEN-RISK", "KNOW-RAG", "KNOW-PRIVACY", "KNOW-REDACT",
    "KNOW-MULTIMODAL", "KNOW-VECTOR", "BEN-EVT", "TWIN-EXEC", "MEM",
    "FE-RENDER", "FE-CHART", "FE-GRAPH", "FE-VITALS", "FE-BUNDLE",
    "SVC-STARTUP", "GPU",
}


def test_registry_covers_all_requested_areas():
    assert set(BY_ID) == REQ_AREAS
    assert len(BENCHMARKS) == len(REQ_AREAS)


def test_registry_validates_clean():
    assert validate_registry() == []


def test_wired_benchmarks_have_real_workloads():
    for b in BENCHMARKS:
        if b.status == "wired":
            module, _, func = b.runner.partition(":")
            assert module == "tests.performance.workloads"
            assert func in {
                "risk_score", "gateway_eval", "event_delivery",
                "policy_evaluate", "mcp_validate",
            }


def test_thresholds_are_provisional():
    for b in BENCHMARKS:
        if b.thresholds:
            assert b.thresholds.get("provisional") is True, b.id


def test_environment_capture_is_real():
    env = harness.capture_environment()
    assert env["python"] and env["os"] and env["cpu_count"]
    assert env["gpu"] == "unavailable" or env["gpu"]


def test_comparability_rules():
    base = {"os": "Linux 6.1", "python": "3.12.1", "cpu_count": 8}
    same = dict(base)
    ok, reason = harness.comparable(same, base)
    assert ok and "comparable" in reason
    diff_py = dict(base, python="3.11.9")
    ok, reason = harness.comparable(diff_py, base)
    assert not ok and "python" in reason
    diff_cpu = dict(base, cpu_count=4)
    ok, reason = harness.comparable(diff_cpu, base)
    assert ok and "low comparability" in reason


def test_baseline_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "BASELINES", tmp_path / "baselines")
    monkeypatch.setattr(harness, "RESULTS", tmp_path / "results")
    result = {"profile": "lightweight", "environment": {},
              "stats": {"p95_ms": 1.5}}
    path = harness.save_baseline("BEN-RISK", result)
    loaded = harness.load_baseline("BEN-RISK")
    assert loaded["provisional"] is True
    assert loaded["result"]["stats"]["p95_ms"] == 1.5
    assert path.exists()


def test_wired_workloads_construct():
    # factories must return callables without executing benchmarks
    import inspect

    from tests.performance.workloads import (
        event_delivery,
        gateway_eval,
        mcp_validate,
        policy_evaluate,
        risk_score,
    )

    for factory in (risk_score, gateway_eval, event_delivery,
                    policy_evaluate, mcp_validate):
        w = factory()
        assert callable(w)
    # async workloads must be coroutines when called
    assert inspect.iscoroutinefunction(gateway_eval())
    assert inspect.iscoroutinefunction(event_delivery())
    assert not inspect.iscoroutinefunction(risk_score())


def test_report_renders_with_empty_results(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "RESULTS", tmp_path / "none")
    from tests.performance import report

    text = report.render("2025-01-01T00:00:00+00:00")
    assert "NOT_RUN" in text
    assert "provisional" in text
    assert "Limitations" in text


def test_results_dir_is_gitignored():
    gitignore = (Path(__file__).resolve().parents[2] / ".gitignore").read_text()
    assert "tests/performance/results/" in gitignore
