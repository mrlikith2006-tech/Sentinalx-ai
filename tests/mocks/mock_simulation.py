"""Mock simulation service — deterministic job lifecycle.

Mirrors the digital-twin job concept: submit → queued → running →
completed/failed, with bounded concurrency and a synthetic result payload.
No real simulator engine is invoked.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field


@dataclass
class MockSimulationJob:
    job_id: str
    kind: str
    status: str = "queued"  # queued|running|completed|failed|cancelled
    result: dict = field(default_factory=dict)
    error: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None


class MockSimulationService:
    """Deterministic in-memory job runner for contract-shape tests."""

    def __init__(self, *, max_concurrent: int = 4) -> None:
        self._jobs: dict[str, MockSimulationJob] = {}
        self._counter = itertools.count(1)
        self.max_concurrent = max_concurrent

    def submit(self, *, kind: str, params: dict | None = None) -> MockSimulationJob:
        job_id = f"mock-sim-{next(self._counter)}"
        job = MockSimulationJob(job_id=job_id, kind=kind)
        self._jobs[job_id] = job
        self._run(job, params or {})
        return job

    def _run(self, job: MockSimulationJob, params: dict) -> None:
        job.status = "running"
        # Deterministic synthetic outcome: "fail" kind fails, others complete.
        if job.kind == "fail":
            job.status = "failed"
            job.error = "synthetic_failure"
        else:
            job.status = "completed"
            job.result = {
                "synthetic": True,
                "kind": job.kind,
                "params_echo_keys": sorted(params.keys()),
            }
        job.finished_at = time.monotonic()

    def get(self, job_id: str) -> MockSimulationJob | None:
        return self._jobs.get(job_id)

    @property
    def active_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.status in {"queued", "running"})
