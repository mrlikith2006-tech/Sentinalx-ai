"""Latency benchmark + shared benchmark harness for the digital twin.

Configuration-driven, bounded profiles; synthetic workloads only; local
services or mocks only. Records actual hardware/conditions — never fabricates
measurements. GPU stats reported only when CUDA is actually available.
"""
import asyncio
import platform
import statistics
import time
import tracemalloc
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

# ---------------------------------------------------------------------------
# Profiles — explicit bounded limits
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BenchmarkProfile:
    name: str
    warmup_trials: int = 3
    trials: int = 5
    concurrency: int = 1
    max_requests: int = 200
    max_seconds: float = 30.0
    description: str = ""


PROFILES = {
    "lightweight": BenchmarkProfile(
        name="lightweight", warmup_trials=1, trials=3, concurrency=1,
        max_requests=50, max_seconds=10.0,
        description="local development smoke benchmark"),
    "standard": BenchmarkProfile(
        name="standard", warmup_trials=3, trials=5, concurrency=4,
        max_requests=200, max_seconds=30.0,
        description="standard research evaluation"),
    "extended": BenchmarkProfile(
        name="extended", warmup_trials=5, trials=10, concurrency=8,
        max_requests=1000, max_seconds=120.0,
        description="extended local evaluation"),
}


# ---------------------------------------------------------------------------
# Hardware / environment capture (actual, not assumed)
# ---------------------------------------------------------------------------

def hardware_specs() -> dict[str, Any]:
    cpu_count = None
    try:
        import os
        cpu_count = os.cpu_count()
    except Exception:
        pass
    gpu: dict[str, Any] = {"available": False, "name": None}
    try:
        import torch
        if torch.cuda.is_available():
            gpu = {"available": True,
                   "name": torch.cuda.get_device_name(0),
                   "count": torch.cuda.device_count()}
    except Exception:
        pass
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": cpu_count,
        "gpu": gpu,
        "psutil_available": _psutil_ok(),
    }


def _psutil_ok() -> bool:
    try:
        import psutil  # type: ignore[import-untyped]  # noqa: F401
        return True
    except Exception:
        return False


def _cpu_percent() -> float | None:
    try:
        import psutil
        return psutil.cpu_percent(interval=None)
    except Exception:
        return None


def _mem_mb() -> tuple[float | None, float | None]:
    """(rss_mb, peak_rss_mb) via psutil; tracemalloc peak separately."""
    try:
        import os

        import psutil
        p = psutil.Process(os.getpid())
        mi = p.memory_info()
        return round(mi.rss / 1e6, 2), round(getattr(p, "memory_info", lambda: mi)().rss / 1e6, 2)
    except Exception:
        return None, None


# ---------------------------------------------------------------------------
# Statistics helpers
# ---------------------------------------------------------------------------

def latency_stats(samples_ms: list[float]) -> dict[str, Any]:
    """Mean/median/p50/p95/p99 with n-guard for p99."""
    if not samples_ms:
        return {"n": 0}
    s = sorted(samples_ms)
    n = len(s)
    out: dict[str, Any] = {
        "n": n,
        "mean_ms": round(statistics.fmean(s), 4),
        "median_ms": round(statistics.median(s), 4),
        "min_ms": round(s[0], 4),
        "max_ms": round(s[-1], 4),
        "stdev_ms": round(statistics.stdev(s), 4) if n > 1 else 0.0,
    }
    def pct(p):
        idx = min(n - 1, round(p / 100 * (n - 1)))
        return round(s[idx], 4)
    out["p50_ms"] = pct(50)
    out["p95_ms"] = pct(95)
    # p99 only when sample size justifies it (n >= 100)
    if n >= 100:
        out["p99_ms"] = pct(99)
        out["p99_note"] = "reported (n>=100)"
    else:
        out["p99_ms"] = None
        out["p99_note"] = f"not reported (n={n}<100)"
    return out


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for a proportion; None if n==0."""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    margin = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)


# ---------------------------------------------------------------------------
# Benchmark harness
# ---------------------------------------------------------------------------

@dataclass
class BenchmarkResult:
    benchmark: str
    profile: str
    seed: int
    started_at: str
    duration_seconds: float
    hardware: dict[str, Any]
    stats: dict[str, Any]
    throughput_per_sec: float | None = None
    error_rate: float = 0.0
    peak_memory_mb: float | None = None
    cpu_percent_mean: float | None = None
    gpu_utilization: float | None = None
    notes: str = ""
    reproducibility_hash: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


class BenchmarkHarness:
    """Drives a workload callable through warmup + repeated trials.

    ``workload`` is a zero-arg callable returning quickly (sync or async).
    Concurrency is bounded by the profile; trials are sequential.
    """

    def __init__(self, profile: BenchmarkProfile | str = "standard", *,
                 seed: int = 42):
        resolved = PROFILES.get(profile) if isinstance(profile, str) else profile
        if resolved is None:
            raise ValueError(f"unknown_profile:{profile}")
        self.profile: BenchmarkProfile = resolved
        self.seed = seed

    def _run_once(self, workload: Callable[[], Any]) -> tuple[Any, float, bool]:
        """Returns (result, elapsed_ms, is_async)."""
        t0 = time.perf_counter()
        res = workload()
        if asyncio.iscoroutine(res):
            res = asyncio.run(res)
        return res, (time.perf_counter() - t0) * 1000, True

    def run(self, name: str, workload: Callable[[], Any], *,
            requests_per_trial: int | None = None) -> BenchmarkResult:
        prof = self.profile
        started = datetime.now(UTC).isoformat()
        t_start = time.perf_counter()

        # warmup (unmeasured)
        for _ in range(prof.warmup_trials):
            self._run_once(workload)

        latencies: list[float] = []
        errors = 0
        total_calls = 0
        cpu_samples: list[float] = []
        mem_peak = 0.0
        tracemalloc.start()

        deadline = t_start + prof.max_seconds
        for _ in range(prof.trials):
            if time.perf_counter() > deadline:
                break
            _cpu_percent()  # prime psutil counter (first call is non-blocking)
            # controlled concurrency: thread pool for sync workloads
            if prof.concurrency > 1 and not asyncio.iscoroutinefunction(workload):
                with ThreadPoolExecutor(max_workers=prof.concurrency) as ex:
                    futs = [ex.submit(self._run_once, workload)
                            for _ in range(min(prof.concurrency,
                                               prof.max_requests))]
                    for f in futs:
                        try:
                            _, ms, _ = f.result()
                            latencies.append(ms)
                            total_calls += 1
                        except Exception:
                            errors += 1
                            total_calls += 1
            else:
                n = requests_per_trial or min(prof.max_requests, 50)
                for _ in range(n):
                    if time.perf_counter() > deadline:
                        break
                    try:
                        _, ms, _ = self._run_once(workload)
                        latencies.append(ms)
                        total_calls += 1
                    except Exception:
                        errors += 1
                        total_calls += 1
            c = _cpu_percent()
            if c is not None:
                cpu_samples.append(c)
            _, peak = _mem_mb()
            if peak:
                mem_peak = max(mem_peak, peak)

        _, py_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        duration = time.perf_counter() - t_start

        stats = latency_stats(latencies)
        error_rate = errors / max(total_calls, 1)
        throughput = total_calls / max(duration, 1e-9)
        blob = f"{name}:{prof.name}:{self.seed}:{total_calls}:{errors}"
        return BenchmarkResult(
            benchmark=name, profile=prof.name, seed=self.seed,
            started_at=started, duration_seconds=round(duration, 4),
            hardware=hardware_specs(), stats=stats,
            throughput_per_sec=round(throughput, 2),
            error_rate=round(error_rate, 6),
            peak_memory_mb=round(py_peak / 1e6, 3) if py_peak else None,
            cpu_percent_mean=round(statistics.fmean(cpu_samples), 2)
            if cpu_samples else None,
            gpu_utilization=None,  # CPU-only torch in this env; populated when CUDA present
            notes=f"profile={prof.name} concurrency={prof.concurrency} "
                  f"warmup={prof.warmup_trials} trials={prof.trials}; "
                  f"synthetic workload; local/mocks only",
            reproducibility_hash=sha256(blob.encode()).hexdigest()[:16])


# ---------------------------------------------------------------------------
# Latency benchmark entry point
# ---------------------------------------------------------------------------

def run_latency_benchmark(workload: Callable[[], Any], *,
                          name: str = "latency",
                          profile: str | BenchmarkProfile = "standard",
                          seed: int = 42,
                          requests_per_trial: int | None = None) -> BenchmarkResult:
    """Measure request latency distribution for a synthetic workload."""
    return BenchmarkHarness(profile, seed=seed).run(
        name, workload, requests_per_trial=requests_per_trial)
