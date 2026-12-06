"""Scalability benchmark — measures how latency/throughput change with load.

Sweeps concurrency and/or workload size; reports scaling curves. Bounded by
profile limits; synthetic workloads only.
"""
from collections.abc import Callable
from typing import Any

from .latency_benchmark import (
    PROFILES,
    BenchmarkHarness,
    BenchmarkProfile,
    BenchmarkResult,
)


def run_scalability_benchmark(workload_factory: Callable[[int], Callable[[], Any]], *,
                              sizes: list[int] | None = None,
                              profile: str | BenchmarkProfile = "standard",
                              seed: int = 42) -> list[BenchmarkResult]:
    """Sweep workload sizes; report latency/throughput at each scale.

    ``workload_factory(size)`` -> callable. Each size gets its own harness run.
    """
    prof = PROFILES.get(profile) if isinstance(profile, str) else profile
    if prof is None:
        raise ValueError(f"unknown_profile:{profile}")
    sizes = sizes or [1, 10, 50, 100, 500]
    results = []
    for size in sizes:
        workload = workload_factory(size)
        # custom profile honoring size as request count
        p = BenchmarkProfile(
            name=f"{prof.name}-s{size}", warmup_trials=prof.warmup_trials,
            trials=max(2, prof.trials // 2), concurrency=prof.concurrency,
            max_requests=min(size, prof.max_requests),
            max_seconds=prof.max_seconds,
            description=f"scalability size={size}")
        r = BenchmarkHarness(p, seed=seed).run(
            f"scalability_{size}", workload,
            requests_per_trial=min(size, prof.max_requests))
        results.append(r)
    return results


def scaling_summary(results: list[BenchmarkResult]) -> dict[str, Any]:
    """Derive scaling observations: latency growth vs size."""
    rows = []
    for r in results:
        size = int(r.benchmark.rsplit("_", 1)[-1]) if "_" in r.benchmark else 0
        rows.append({
            "size": size,
            "mean_ms": r.stats.get("mean_ms"),
            "p95_ms": r.stats.get("p95_ms"),
            "throughput": r.throughput_per_sec,
            "error_rate": r.error_rate,
        })
    return {
        "points": rows,
        "notes": "synthetic scaling; does not predict production capacity",
    }
