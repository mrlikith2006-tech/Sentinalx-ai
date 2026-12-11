"""Mock model inference service — deterministic, advisory-only.

Shape mirrors the ML inference port conceptually: submit a request, get a
typed result carrying confidence/uncertainty. Always returns synthetic
scores; never claims production model behavior.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class MockInferenceResult:
    decision: str
    confidence: float
    coverage: float
    uncertainty: float
    model_ref: str = "mock-inference-v0"
    synthetic: bool = True
    advisory_only: bool = True
    factors: list[dict] = field(default_factory=list)


class MockInferenceService:
    """Deterministic inference stub keyed by request content hash."""

    def __init__(self, *, default_decision: str = "allow") -> None:
        self._default = default_decision
        self.calls: list[dict] = []

    def infer(self, request: dict) -> MockInferenceResult:
        self.calls.append(dict(request))
        key = hashlib.sha256(repr(sorted(request.items())).encode()).hexdigest()
        bucket = int(key[:8], 16) / 0xFFFFFFFF
        # Deterministic pseudo-confidence in [0.5, 0.99]; never 1.0.
        confidence = 0.5 + 0.49 * bucket
        decision = self._default
        text = str(request.get("text", request.get("prompt", ""))).lower()
        if "synthetic-block" in text:
            decision = "deny"
            confidence = 0.95
        return MockInferenceResult(
            decision=decision,
            confidence=round(confidence, 4),
            coverage=round(0.6 + 0.39 * bucket, 4),
            uncertainty=round(1.0 - confidence, 4),
            factors=[{"name": "mock_signal", "weight": round(confidence, 4)}],
        )
