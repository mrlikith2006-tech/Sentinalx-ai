import json

import pytest

from digital_twin.benchmarks.latency_benchmark import (
    PROFILES,
    hardware_specs,
    latency_stats,
    run_latency_benchmark,
    wilson_ci,
)
from digital_twin.benchmarks.memory_benchmark import (
    export_results,
    run_memory_benchmark,
)
from digital_twin.benchmarks.reliability_benchmark import (
    run_reliability_benchmark,
    run_reliability_suite,
)
from digital_twin.benchmarks.scalability_benchmark import (
    run_scalability_benchmark,
    scaling_summary,
)


def test_latency_stats_percentiles():
    samples = [float(i) for i in range(1, 201)]
    s = latency_stats(samples)
    assert s["n"] == 200
    assert s["mean_ms"] == pytest.approx(100.5, abs=0.1)
    assert s["p50_ms"] == pytest.approx(100.5, abs=1.5)
    assert s["p99_ms"] is not None  # n>=100
    assert "p99_note" in s


def test_p99_suppressed_small_n():
    s = latency_stats([1.0, 2.0, 3.0])
    assert s["p99_ms"] is None
    assert "n=3<100" in s["p99_note"]


def test_wilson_ci_bounds():
    ci = wilson_ci(8, 10)
    assert ci is not None
    lo, hi = ci
    assert 0 <= lo <= 0.8 <= hi <= 1.0
    assert wilson_ci(0, 0) is None


def test_profiles_bounded():
    for p in PROFILES.values():
        assert p.max_requests > 0 and p.max_seconds > 0
        assert p.concurrency >= 1
    assert PROFILES["lightweight"].max_requests < PROFILES["extended"].max_requests


def test_hardware_specs_actual():
    hw = hardware_specs()
    assert "platform" in hw and "python" in hw and "cpu_count" in hw
    assert "gpu" in hw  # reports available False on CPU-only torch


def test_latency_benchmark_runs():
    def workload():
        return sum(range(100))
    r = run_latency_benchmark(workload, name="test_lat", profile="lightweight",
                              requests_per_trial=10)
    assert r.benchmark == "test_lat"
    assert r.stats["n"] > 0
    assert r.throughput_per_sec > 0
    assert r.error_rate == 0.0
    assert r.reproducibility_hash
    assert "not production" in r.notes or "synthetic" in r.notes


def test_benchmark_error_rate():
    calls = {"n": 0}
    def flaky():
        calls["n"] += 1
        if calls["n"] % 3 == 0:
            raise ValueError("synthetic error")
        return 1
    r = run_latency_benchmark(flaky, name="err", profile="lightweight",
                              requests_per_trial=9)
    assert r.error_rate > 0


def test_memory_benchmark_scales():
    def factory(size):
        data = [0] * size
        def w():
            return sum(data[: min(len(data), 10)])
        return w
    results = run_memory_benchmark(factory, sizes=[5, 50],
                                   profile="lightweight")
    assert len(results) == 2
    for r in results:
        assert "memory_size_" in r.benchmark


def test_scalability_sweep():
    def factory(size):
        def w():
            return sum(range(min(size, 20)))
        return w
    results = run_scalability_benchmark(factory, sizes=[1, 10, 50],
                                        profile="lightweight")
    assert len(results) == 3
    summary = scaling_summary(results)
    assert len(summary["points"]) == 3


def test_reliability_benchmark_recovers():
    r = run_reliability_benchmark(total_calls=100, seed=5)
    assert r.failures > 0
    assert r.post_recovery_success_rate > 0.5
    assert r.recovery_ticks >= 0


def test_reliability_suite():
    results = run_reliability_suite(seed=11)
    assert len(results) == 3
    assert {r.failure_kind for r in results} == {
        "unavailable", "timeout", "connection_error"}


def test_export_results(tmp_path):
    r = run_latency_benchmark(lambda: 1, name="exp", profile="lightweight",
                              requests_per_trial=5)
    p = export_results([r], tmp_path / "bench.json")
    data = json.loads(p.read_text())
    assert data["results"][0]["benchmark"] == "exp"
    assert "hardware" in data["results"][0]


def test_reproducibility_hash_stable():
    w = lambda: sum(range(10))
    r1 = run_latency_benchmark(w, name="rep", profile="lightweight",
                               requests_per_trial=5, seed=9)
    r2 = run_latency_benchmark(w, name="rep", profile="lightweight",
                               requests_per_trial=5, seed=9)
    assert r1.reproducibility_hash == r2.reproducibility_hash
