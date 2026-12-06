
from digital_twin.scenarios.reliability_validation.reliability import (
    FailureKind,
    FailureWindow,
    FlakyDependency,
    Outcome,
    ReliabilityRunner,
    ReliabilitySpec,
)


def test_flaky_dependency_deterministic():
    w = [FailureWindow(5, 15, FailureKind.UNAVAILABLE)]
    a = FlakyDependency("svc", lambda: {"ok": 1}, seed=9, windows=w)
    b = FlakyDependency("svc", lambda: {"ok": 1}, seed=9, windows=w)
    ra = a.run_until(30)
    rb = b.run_until(30)
    assert [o for o, _ in ra] == [o for o, _ in rb]
    assert a.failures == b.failures


def test_failure_window_produces_failures_then_recovery():
    dep = FlakyDependency("svc", lambda: "ok", seed=1,
                          windows=[FailureWindow(5, 15)])
    outcomes = dep.run_until(30)
    # window [5,15) covers ticks 5..14 -> outcome indices 4..13
    window = outcomes[4:14]
    assert all(o == Outcome.FAILED for o, _ in window)
    assert outcomes[0][0] == Outcome.OK
    assert outcomes[20][0] == Outcome.OK
    assert dep.recoveries >= 1
    assert dep.recovery_times


def test_failure_events_emitted():
    dep = FlakyDependency("svc", lambda: 1, seed=2,
                          windows=[FailureWindow(3, 8)])
    dep.run_until(20)
    kinds = [e["kind"] for e in dep.events]
    assert "failure_start" in kinds and "recovered" in kinds
    assert "call_failed" in kinds


def test_all_15_scenarios_registered():
    runner = ReliabilityRunner()
    specs = runner._specs()
    assert len(specs) == 15
    ids = {s.scenario_id for s in specs}
    expected = {
        "service_unavailable", "model_inference_timeout",
        "database_connection_failure", "cache_unavailable",
        "delayed_event_delivery", "duplicate_event_delivery",
        "missing_assessment_signals", "invalid_configuration",
        "resource_exhaustion", "interrupted_execution", "service_restart",
        "model_loading_failure", "vector_db_unavailable",
        "approval_service_unavailable", "monitoring_service_unavailable"}
    assert ids == expected


def test_all_scenarios_run_and_report():
    runner = ReliabilityRunner(seed=42)
    results = runner.run_all()
    assert len(results) == 15
    for r in results:
        assert r.outcome in ("pass", "fail", "inconclusive")
        assert r.request_failure_rate >= 0
        assert r.post_recovery_completion >= 0
        assert r.reproducibility_hash


def test_recovery_measured():
    r = ReliabilityRunner().run(
        ReliabilitySpec(scenario_id="t", objective="o", dependency="d",
                        failure_kind="unavailable", failure_start_tick=5,
                        failure_end_tick=15, calls=40,
                        expected_recovery="x", safe_fallback="y"))
    assert r.recovery_ticks > 0
    assert r.post_recovery_completion > 0.5  # recovers


def test_safe_failure_behavior():
    """Failures inside window must produce FAILED, never silent OK."""
    spec = ReliabilitySpec(scenario_id="t2", objective="o", dependency="d",
                           failure_kind="timeout", failure_start_tick=4,
                           failure_end_tick=12, calls=30,
                           expected_recovery="x", safe_fallback="y")
    r = ReliabilityRunner().run(spec)
    assert r.safe_failure_behavior is True


def test_report_summary():
    report = ReliabilityRunner(seed=7).report()
    assert report["summary"]["total"] == 15
    assert "mean_recovery_ticks" in report["summary"]
    assert "not production" in report["disclaimer"]


def test_reproducibility_hash_stable():
    r1 = ReliabilityRunner(seed=3).run_all()
    r2 = ReliabilityRunner(seed=3).run_all()
    assert [r.reproducibility_hash for r in r1] == \
           [r.reproducibility_hash for r in r2]
