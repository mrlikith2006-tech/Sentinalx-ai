"""Mock monitoring/health service — per-dependency health reporting.

Aggregates health status for the mock dependency ports. UNAVAILABLE /
TIMEOUT outcomes mark dependencies degraded; MISSING_DATA marks them
unknown. Read-only reporting — never probes real infrastructure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockHealthReport(MockResult):
    services: dict = field(default_factory=dict)
    overall: str = "healthy"  # healthy|degraded|down


class MockMonitoringService(OutcomeMixin):
    service_name = "mock-monitoring"

    def __init__(self, dependency_names: list[str] | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._deps = dependency_names or [
            "identity", "authorization", "approval", "inference",
            "rag", "privacy", "vector_store", "events", "simulation",
        ]

    def health(
        self,
        *,
        outcome: MockOutcome | str | None = None,
        dependency_outcomes: dict[str, MockOutcome | str] | None = None,
    ) -> MockHealthReport:
        resolved = self._resolve(outcome)
        dep_outcomes = dependency_outcomes or {}
        services: dict[str, str] = {}
        worst = "healthy"
        for name in self._deps:
            raw = dep_outcomes.get(name, resolved)
            dep = raw if isinstance(raw, MockOutcome) else MockOutcome(str(raw))
            if dep in {MockOutcome.UNAVAILABLE_DEPENDENCY, MockOutcome.TIMEOUT}:
                status = "down"
            elif dep in {MockOutcome.MISSING_DATA, MockOutcome.UNCERTAIN}:
                status = "degraded"
            elif dep == MockOutcome.SUCCESS:
                status = "healthy"
            else:
                status = "degraded"
            services[name] = status
            if status == "down":
                worst = "down"
            elif status == "degraded" and worst != "down":
                worst = "degraded"
        return MockHealthReport(
            service=self.service_name, outcome=resolved,
            services=services, overall=worst,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
