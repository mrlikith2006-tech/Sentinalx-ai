"""Lightweight resource monitoring for training runs.

The monitor is intentionally dependency-light. ``psutil`` is used when it is
available; otherwise wall-clock timing and Python's ``resource`` module (where
present) provide a reduced but explicit signal. GPU memory is only reported when
PyTorch exposes a CUDA device to this process. No synthetic GPU numbers are
fabricated.
"""
from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _process_memory_mb() -> float | None:
    try:
        import psutil

        process = psutil.Process(os.getpid())
        return round(process.memory_info().rss / (1024 * 1024), 3)
    except Exception:  # noqa: BLE001, S110 - psutil is optional
        pass
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB, macOS reports bytes. Windows has no resource module.
        divisor = 1024 if usage < 10_000_000 else 1024 * 1024
        return round(usage / divisor, 3)
    except Exception:  # noqa: BLE001 - platform dependent
        return None


def _process_cpu_seconds() -> float | None:
    try:
        import psutil

        times = psutil.Process(os.getpid()).cpu_times()
        return round(float(times.user + times.system), 6)
    except Exception:  # noqa: BLE001 - optional dependency
        return None


def _gpu_snapshot() -> dict[str, Any] | None:
    try:
        import torch

        if not torch.cuda.is_available():
            return None
        return {
            "device_count": torch.cuda.device_count(),
            "allocated_mb": round(
                torch.cuda.memory_allocated() / (1024 * 1024), 3
            ),
            "reserved_mb": round(
                torch.cuda.memory_reserved() / (1024 * 1024), 3
            ),
        }
    except Exception:  # noqa: BLE001 - optional dependency or driver issue
        return None


class ResourceMonitor:
    """Record wall time, peak process memory and optional GPU memory."""

    def __init__(self) -> None:
        self.started_at: str | None = None
        self.ended_at: str | None = None
        self._started_monotonic: float | None = None
        self._start_memory_mb: float | None = None
        self._start_cpu_seconds: float | None = None
        self._peak_memory_mb: float | None = None
        self._peak_gpu_allocated_mb: float | None = None
        self._samples: list[dict[str, Any]] = []
        self._notes: list[str] = []

    def start(self) -> ResourceMonitor:
        self.started_at = _utc_now()
        self._started_monotonic = time.perf_counter()
        self._start_memory_mb = _process_memory_mb()
        self._start_cpu_seconds = _process_cpu_seconds()
        self._peak_memory_mb = self._start_memory_mb
        self._record("start")
        return self

    def sample(self, label: str) -> dict[str, Any]:
        if self._started_monotonic is None:
            self.start()
        return self._record(label)

    def _record(self, label: str) -> dict[str, Any]:
        memory = _process_memory_mb()
        cpu_seconds = _process_cpu_seconds()
        gpu = _gpu_snapshot()
        if memory is not None:
            self._peak_memory_mb = max(self._peak_memory_mb or 0.0, memory)
        if gpu is not None:
            self._peak_gpu_allocated_mb = max(
                self._peak_gpu_allocated_mb or 0.0, float(gpu["allocated_mb"])
            )
        elapsed = (
            time.perf_counter() - self._started_monotonic
            if self._started_monotonic is not None
            else None
        )
        record = {
            "label": label,
            "timestamp": _utc_now(),
            "elapsed_seconds": round(elapsed, 6) if elapsed is not None else None,
            "rss_mb": memory,
            "cpu_seconds": cpu_seconds,
            "gpu": gpu,
        }
        self._samples.append(record)
        return record

    def stop(self) -> dict[str, Any]:
        self._record("stop")
        self.ended_at = _utc_now()
        return self.summary()

    def summary(self) -> dict[str, Any]:
        elapsed = None
        if self._started_monotonic is not None:
            elapsed = round(time.perf_counter() - self._started_monotonic, 6)
        end_cpu = _process_cpu_seconds()
        cpu_delta = (
            round(end_cpu - self._start_cpu_seconds, 6)
            if end_cpu is not None and self._start_cpu_seconds is not None
            else None
        )
        end_memory = _process_memory_mb()
        if end_memory is not None:
            self._peak_memory_mb = max(self._peak_memory_mb or 0.0, end_memory)
        return {
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_seconds": elapsed,
            "start_rss_mb": self._start_memory_mb,
            "end_rss_mb": end_memory,
            "peak_rss_mb": self._peak_memory_mb,
            "cpu_seconds": cpu_delta,
            "peak_gpu_allocated_mb": self._peak_gpu_allocated_mb,
            "samples": list(self._samples),
            "notes": list(self._notes),
        }

    def to_dict(self) -> dict[str, Any]:
        return self.summary()


@contextmanager
def monitor_call(label: str) -> Iterator[dict[str, Any]]:
    """Measure one call and yield its resource record."""
    monitor = ResourceMonitor().start()
    try:
        yield monitor
    finally:
        monitor.sample(label)
        monitor.stop()


def write_monitor_report(monitor: ResourceMonitor, path: str | Path) -> Path:
    import json

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(monitor.summary(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target
