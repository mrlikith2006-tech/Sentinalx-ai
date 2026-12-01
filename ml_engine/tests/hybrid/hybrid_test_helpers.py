"""Shared fakes for hybrid detector tests (no sklearn, torch or network)."""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ml_engine.threat_detection.hybrid_contracts import (
    DetectorConfig,
    DetectorKind,
    DetectorSignal,
    DetectorStatus,
    EnsembleConfig,
    ExecutionMode,
    HybridLabel,
    ThresholdConfig,
    risk_to_label,
)


def make_signal(
    detector_id: str,
    kind: DetectorKind,
    *,
    risk: float = 0.1,
    confidence: float = 0.9,
    unknown_probability: float = 0.0,
    status: DetectorStatus = DetectorStatus.OK,
    reasons: tuple[str, ...] = (),
    thresholds: ThresholdConfig | None = None,
    source_detector_id: str | None = None,
) -> DetectorSignal:
    if status is not DetectorStatus.OK:
        return DetectorSignal(
            detector_id=detector_id,
            kind=kind,
            status=status,
            execution_mode=ExecutionMode.NONE,
            evidence={"reason": reasons[0] if reasons else status.value},
            reasons=reasons or (status.value,),
            source_detector_id=source_detector_id,
        )
    threshold_config = thresholds or ThresholdConfig()
    label: HybridLabel = risk_to_label(risk, threshold_config)
    return DetectorSignal(
        detector_id=detector_id,
        kind=kind,
        status=DetectorStatus.OK,
        execution_mode=ExecutionMode.LIVE,
        risk=risk,
        confidence=confidence,
        label=label,
        native_label="TEST",
        evidence={"unknown_probability": unknown_probability},
        reasons=reasons,
        source_detector_id=source_detector_id,
    )


class FakeDetector:
    """Configurable detector with call counting, delay and failure injection."""

    def __init__(
        self,
        detector_id: str,
        kind: DetectorKind,
        *,
        result: DetectorSignal | Callable[[Any], DetectorSignal] | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.detector_id = detector_id
        self.kind = kind
        self.result = result
        self.error = error
        self.delay = delay
        self.calls = 0

    def score(self, item: Any) -> DetectorSignal:
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if callable(self.result):
            return self.result(item)
        if self.result is None:
            return make_signal(self.detector_id, self.kind)
        return self.result

    def info(self) -> dict[str, Any]:
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "execution_mode": ExecutionMode.LIVE.value,
        }


def make_config(
    detectors: list[tuple[str, DetectorKind, float]],
    *,
    min_coverage: float = 0.65,
    thresholds: ThresholdConfig | None = None,
    fallback: tuple[str, str, float] | None = None,
    failure_threshold: int = 2,
    cooldown_seconds: float = 30.0,
    timeout_seconds: float = 2.0,
    uncertainty_overrides: dict[str, Any] | None = None,
    disagreement_overrides: dict[str, Any] | None = None,
) -> EnsembleConfig:
    configured = []
    for detector_id, kind, weight in detectors:
        payload: dict[str, Any] = {
            "detector_id": detector_id,
            "kind": kind,
            "weight": weight,
            "timeout_seconds": timeout_seconds,
        }
        if fallback is not None and fallback[0] == detector_id:
            payload["fallback_detector_id"] = fallback[1]
            payload["fallback_confidence_penalty"] = fallback[2]
        configured.append(DetectorConfig.model_validate(payload))
    payload: dict[str, Any] = {
        "ensemble_id": "hybrid-test",
        "config_version": "1.0.0",
        "detectors": configured,
        "min_coverage": min_coverage,
        "thresholds": thresholds or ThresholdConfig(),
        "availability": {
            "failure_threshold": failure_threshold,
            "cooldown_seconds": cooldown_seconds,
        },
    }
    if uncertainty_overrides:
        base = payload.get("uncertainty", {})
        payload["uncertainty"] = {
            "moderate_threshold": 0.35,
            "high_threshold": 0.60,
            "coverage_weight": 0.40,
            "disagreement_weight": 0.25,
            "ambiguity_weight": 0.20,
            "unknown_weight": 0.15,
            "unknown_on_high": True,
            **base,
            **uncertainty_overrides,
        }
    if disagreement_overrides:
        payload["disagreement"] = {
            "severe_threshold": 0.55,
            "unknown_on_severe": True,
            "unknown_on_extreme_labels": True,
            **disagreement_overrides,
        }
    return EnsembleConfig.model_validate(payload)


class ManualClock:
    def __init__(self, now: datetime | None = None) -> None:
        self.now = now or datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> None:
        self.now = self.now + timedelta(**kwargs)
