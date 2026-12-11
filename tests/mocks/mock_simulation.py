"""Mock simulation service — deterministic job lifecycle.

Mirrors the digital-twin job concept: submit → queued → running →
completed/failed, with bounded concurrency and a synthetic result payload.
No real simulator engine is invoked. Supports the shared ``MockOutcome``
set; denial-family outcomes produce ``failed`` jobs with the outcome as
the error label.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

from .outcomes import MockOutcome, OutcomeMixin

_FAIL_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
}


@dataclass
class MockSimulationJob:
    job_id: str
    kind: str
    status: str = "queued"  # queued|running|completed|failed|cancelled
    result: dict = field(default_factory=dict)
    error: str | None = None
    outcome: MockOutcome = MockOutcome.SUCCESS
    service: str = "mock-simulation"
    synthetic: bool = True
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None


class MockSimulationService(OutcomeMixin):
    """Deterministic in-memory job runner for contract-shape tests."""

    service_name = "mock-simulation"

    def __init__(self, *, max_concurrent: int = 4, **kwargs) -> None:
        super().__init__(**kwargs)
        self._jobs: dict[str, MockSimulationJob] = {}
        self._counter = itertools.count(1)
        self.max_concurrent = max_concurrent

    def submit(
        self,
        *,
        kind: str,
        params: dict | None = None,
        outcome: MockOutcome | str | None = None,
    ) -> MockSimulationJob:
        resolved = self._resolve(outcome)
        job_id = f"mock-sim-{next(self._counter)}"
        job = MockSimulationJob(
            job_id=job_id, kind=kind, outcome=resolved, service=self.service_name
        )
        self._jobs[job_id] = job
        self._run(job, params or {}, resolved)
        return job

    def _run(self, job: MockSimulationJob, params: dict, outcome: MockOutcome) -> None:
        job.status = "running"
        if outcome in _FAIL_OUTCOMES or job.kind == "fail":
            job.status = "failed"
            job.error = outcome.value if outcome in _FAIL_OUTCOMES else "synthetic_failure"
        else:
            job.status = "completed"
            job.result = {
                "synthetic": True,
                "kind": job.kind,
                "params_echo_keys": sorted(params.keys()),
                "uncertain": outcome == MockOutcome.UNCERTAIN,
            }
        job.finished_at = time.monotonic()

    def get(self, job_id: str) -> MockSimulationJob | None:
        return self._jobs.get(job_id)

    @property
    def active_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.status in {"queued", "running"})


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
