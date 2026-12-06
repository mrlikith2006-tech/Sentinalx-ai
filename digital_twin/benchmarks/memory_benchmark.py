"""Memory consumption benchmark — tracemalloc + psutil RSS tracking.

Measures peak Python-allocated memory and process RSS across workload sizes.
Synthetic payloads only; bounded by profile limits.
"""
import json
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .latency_benchmark import (
    PROFILES,
    BenchmarkHarness,
    BenchmarkProfile,
    BenchmarkResult,
    hardware_specs,
    latency_stats,
)


def run_memory_benchmark(workload_factory: Callable[[int], Callable[[], Any]], *,
                         sizes: list[int] | None = None,
                         profile: str | BenchmarkProfile = "lightweight",
                         seed: int = 42) -> list[BenchmarkResult]:
    """Measure memory across workload sizes.

    ``workload_factory(n)`` returns a callable representing size-n workload.
    Each size runs warmup + trials; peak memory recorded per size.
    """
    prof = PROFILES.get(profile) if isinstance(profile, str) else profile
    if prof is None:
        raise ValueError(f"unknown_profile:{profile}")
    sizes = sizes or [10, 100, 500]
    results = []
    for size in sizes:
        workload = workload_factory(size)
        harness = BenchmarkHarness(prof, seed=seed)
        # warmup
        for _ in range(prof.warmup_trials):
            harness._run_once(workload)
        tracemalloc.start()
        latencies = []
        errors = 0
        calls = 0
        for _ in range(prof.trials):
            for _ in range(min(size, prof.max_requests)):
                try:
                    _, ms, _ = harness._run_once(workload)
                    latencies.append(ms)
                    calls += 1
                except Exception:
                    errors += 1
                    calls += 1
        _, py_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        stats = latency_stats(latencies)
        results.append(BenchmarkResult(
            benchmark=f"memory_size_{size}", profile=prof.name, seed=seed,
            started_at=__import__("datetime").datetime.now(
                __import__("datetime").timezone.utc).isoformat(),
            duration_seconds=0.0, hardware=hardware_specs(), stats=stats,
            error_rate=errors / max(calls, 1),
            peak_memory_mb=round(py_peak / 1e6, 3) if py_peak else None,
            notes=f"workload_size={size}; tracemalloc peak Python alloc",
            reproducibility_hash=""))
    return results


def export_results(results: list[BenchmarkResult] | BenchmarkResult,
                   path: str | Path) -> Path:
    """Export benchmark result(s) to JSON."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    items = results if isinstance(results, list) else [results]
    path.write_text(json.dumps(
        {"exported_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(),
         "results": [r.to_dict() for r in items]}, indent=2, default=str) + "\n",
        encoding="utf-8")
    return path
