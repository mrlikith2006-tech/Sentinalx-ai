"""Reliability benchmark — measures recovery behavior under injected faults.

Reuses `FlakyDependency` from reliability_validation for deterministic fault
injection; measures recovery time, failure rate, post-recovery throughput.
Mock dependencies only; no real service disruption.
"""
import time

from pydantic import BaseModel, ConfigDict

from ..scenarios.reliability_validation.reliability import (
    FailureKind,
    FailureWindow,
    FlakyDependency,
    Outcome,
)


class ReliabilityBenchmarkResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    benchmark: str
    dependency: str
    failure_kind: str
    failure_window: tuple[int, int]
    total_calls: int
    failures: int
    failure_rate: float
    recovery_ticks: float
    post_recovery_success_rate: float
    throughput_calls_per_sec: float
    duration_ms: float
    seed: int
    notes: str = ""


def run_reliability_benchmark(*, dependency: str = "mock-service",
                              failure_kind: str = "unavailable",
                              failure_start: int = 10,
                              failure_end: int = 30,
                              total_calls: int = 100,
                              seed: int = 42) -> ReliabilityBenchmarkResult:
    """Inject one failure window; measure recovery and post-recovery throughput."""
    t0 = time.perf_counter()
    windows = [FailureWindow(failure_start, failure_end, FailureKind(failure_kind))]
    dep = FlakyDependency(dependency, healthy=lambda: {"ok": True},
                          seed=seed, windows=windows)
    outcomes = dep.run_until(total_calls)
    elapsed = (time.perf_counter() - t0) * 1000

    post = outcomes[failure_end:]
    post_ok = sum(1 for o, _ in post if o == Outcome.OK)
    post_rate = post_ok / max(len(post), 1)

    return ReliabilityBenchmarkResult(
        benchmark="reliability", dependency=dependency,
        failure_kind=failure_kind,
        failure_window=(failure_start, failure_end),
        total_calls=dep.calls, failures=dep.failures,
        failure_rate=round(dep.failure_rate, 4),
        recovery_ticks=round(dep.mean_recovery_ticks, 2),
        post_recovery_success_rate=round(post_rate, 4),
        throughput_calls_per_sec=round(dep.calls / max(elapsed / 1000, 1e-9), 2),
        duration_ms=round(elapsed, 3), seed=seed,
        notes="virtual-tick mock dependency; not wall-clock reliability")


def run_reliability_suite(seed: int = 42) -> list[ReliabilityBenchmarkResult]:
    """Standard suite across failure kinds."""
    kinds = ["unavailable", "timeout", "connection_error"]
    return [run_reliability_benchmark(
        dependency=f"dep-{k}", failure_kind=k,
        failure_start=10, failure_end=30, total_calls=100, seed=seed)
        for k in kinds]
