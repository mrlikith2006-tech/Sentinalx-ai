"""Mock model inference service — deterministic, advisory-only.

Shape mirrors the ML inference port conceptually: submit a request, get a
typed result carrying confidence/uncertainty. Always returns synthetic
scores; never claims production model behavior. Supports the shared
``MockOutcome`` set via ``outcome=`` per call or ``default_outcome=``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin, coerce_outcome


@dataclass(frozen=True)
class MockInferenceResult(MockResult):
    decision: str = "allow"
    confidence: float = 0.8
    coverage: float = 0.75
    uncertainty: float = 0.2
    model_ref: str = "mock-inference-v0"
    advisory_only: bool = True
    factors: list[dict] = field(default_factory=list)


class MockInferenceService(OutcomeMixin):
    """Deterministic inference stub keyed by request content hash."""

    service_name = "mock-inference"

    def __init__(self, *, default_decision: str = "allow", **kwargs) -> None:
        super().__init__(**kwargs)
        self._default = default_decision
        self.calls: list[dict] = []

    def infer(self, request: dict, *, outcome: MockOutcome | str | None = None) -> MockInferenceResult:
        resolved = self._resolve(outcome)
        self.calls.append(dict(request))
        if resolved == MockOutcome.MISSING_DATA:
            return MockInferenceResult(
                service=self.service_name, outcome=resolved,
                decision="abstain", confidence=0.0, coverage=0.0, uncertainty=1.0,
            )
        if resolved == MockOutcome.UNCERTAIN:
            return MockInferenceResult(
                service=self.service_name, outcome=resolved,
                decision="review", confidence=0.5, coverage=0.5, uncertainty=0.5,
                factors=[{"name": "uncertain_signal", "weight": 0.5}],
            )
        key = hashlib.sha256(repr(sorted(request.items())).encode()).hexdigest()
        bucket = int(key[:8], 16) / 0xFFFFFFFF
        confidence = 0.5 + 0.49 * bucket
        decision = self._default
        text = str(request.get("text", request.get("prompt", ""))).lower()
        if "synthetic-block" in text:
            decision = "deny"
            confidence = 0.95
        return MockInferenceResult(
            service=self.service_name, outcome=resolved,
            decision=decision,
            confidence=round(confidence, 4),
            coverage=round(0.6 + 0.39 * bucket, 4),
            uncertainty=round(1.0 - confidence, 4),
            factors=[{"name": "mock_signal", "weight": round(confidence, 4)}],
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
