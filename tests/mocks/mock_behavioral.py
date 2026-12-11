"""Mock behavioral intelligence — deviation/fingerprint assessment shape.

Produces advisory behavioral scores with explicit uncertainty and
coverage. Never a standalone anomaly detector and never an authorization
input. Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockBehavioralResult(MockResult):
    agent_ref: str = ""
    deviation_score: float = 0.0
    anomaly_label: str = "nominal"
    confidence: float = 0.7
    coverage: float = 0.8
    limitations: tuple[str, ...] = ("synthetic proxy — not a persistent fingerprint",)
    signals: dict = field(default_factory=dict)


class MockBehavioralService(OutcomeMixin):
    service_name = "mock-behavioral"

    def assess(
        self,
        *,
        agent_ref: str,
        window_events: int = 42,
        outcome: MockOutcome | str | None = None,
    ) -> MockBehavioralResult:
        resolved = self._resolve(outcome)
        if resolved == MockOutcome.MISSING_DATA:
            return MockBehavioralResult(
                service=self.service_name, outcome=resolved, agent_ref=agent_ref,
                deviation_score=0.0, anomaly_label="insufficient_data",
                confidence=0.0, coverage=0.0,
            )
        if resolved == MockOutcome.UNCERTAIN:
            return MockBehavioralResult(
                service=self.service_name, outcome=resolved, agent_ref=agent_ref,
                deviation_score=0.5, anomaly_label="uncertain",
                confidence=0.4, coverage=0.5,
            )
        # Deterministic deviation from agent_ref + window size.
        seed = sum(ord(c) for c in agent_ref) + window_events
        deviation = round((seed % 100) / 200.0, 4)  # [0, 0.5)
        return MockBehavioralResult(
            service=self.service_name, outcome=resolved, agent_ref=agent_ref,
            deviation_score=deviation,
            anomaly_label="review" if deviation >= 0.4 else "nominal",
            confidence=0.7, coverage=min(1.0, window_events / 50.0),
            signals={"window_events": window_events, "synthetic": True},
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
