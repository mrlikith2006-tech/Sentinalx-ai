"""Advisory hybrid defensive security detector.

The ensemble combines rule-based evidence, traditional machine learning,
transformer classification, statistical anomaly detection and explicitly
verified contextual metadata. It never grants, denies or changes a permission.

Design rules:

* Every configured detector must return a standardized signal or an explicit
  unavailable/timeout/error signal.
* Missing or failed evidence reduces effective coverage. It is never replaced
  by a benign score.
* A result below the configured evidence floor, above the uncertainty ceiling
  or inside a severe disagreement is reported as ``UNKNOWN``.
* The only central-risk export is an advisory ``threat`` observation. No
  observation is emitted for ``UNKNOWN``.
"""
from __future__ import annotations

import math
import time
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from ml_engine.threat_detection.hybrid_adapters import (
    Detector,
    unavailable_signal,
)
from ml_engine.threat_detection.hybrid_contracts import (
    ADVISORY_EFFECT,
    Contribution,
    DetectorConfig,
    DetectorHealth,
    DetectorKind,
    DetectorSignal,
    DetectorStatus,
    DisagreementReport,
    EnsembleConfig,
    ExecutionMode,
    HybridAssessment,
    HybridInput,
    UncertaintyReport,
    risk_to_label,
    utc_now,
)


class HybridConfigurationError(ValueError):
    """The ensemble configuration and registered detectors disagree."""


class HybridDetectorError(RuntimeError):
    """The hybrid detector cannot complete an assessment."""


@dataclass
class _Health:
    detector_id: str
    kind: DetectorKind
    total_calls: int = 0
    successes: int = 0
    failures: int = 0
    timeouts: int = 0
    unavailable_calls: int = 0
    consecutive_failures: int = 0
    circuit_open_until: datetime | None = None
    last_status: DetectorStatus | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_latency_ms: float | None = None
    last_error: str | None = None


def _clip(value: float) -> float:
    if not math.isfinite(value):
        raise HybridDetectorError("hybrid aggregation produced a non-finite value")
    return max(0.0, min(1.0, float(value)))


def _elapsed_ms(start: float) -> float:
    return max(0.0, (time.perf_counter() - start) * 1000.0)


class HybridSecurityDetector:
    """Confidence-aware, coverage-aware advisory ensemble."""

    ADVISORY_ONLY = True
    AUTHORIZATION_EFFECT = ADVISORY_EFFECT
    CENTRAL_RISK_FACTOR = "threat"

    def __init__(
        self,
        config: EnsembleConfig,
        detectors: Mapping[str, Detector],
        *,
        clock: Any = utc_now,
    ) -> None:
        if not config.detectors:
            raise HybridConfigurationError("an ensemble requires detectors")
        self.config = config
        self.detectors = dict(detectors)
        self.clock = clock
        for detector_id, detector in self.detectors.items():
            if detector.detector_id != detector_id:
                raise HybridConfigurationError(
                    f"detector registered as {detector_id!r} reports "
                    f"{detector.detector_id!r}"
                )
        for slot in config.detectors:
            detector = self.detectors.get(slot.detector_id)
            if detector is not None and detector.kind is not slot.kind:
                raise HybridConfigurationError(
                    f"configured detector {slot.detector_id!r} is "
                    f"{slot.kind.value!r} but the registered adapter is "
                    f"{detector.kind.value!r}"
                )
        self._health: dict[str, _Health] = {}
        for slot in config.detectors:
            self._health[slot.detector_id] = _Health(slot.detector_id, slot.kind)
        for detector_id, detector in self.detectors.items():
            self._health.setdefault(
                detector_id, _Health(detector_id, detector.kind)
            )

    # ------------------------------------------------------------------
    # Public assessment interface
    # ------------------------------------------------------------------
    def info(self) -> dict[str, Any]:
        return {
            "ensemble_id": self.config.ensemble_id,
            "config_version": self.config.config_version,
            "config_fingerprint": self.config.fingerprint(),
            "detectors": [
                detector.model_dump(mode="json")
                for detector in self.config.detectors
            ],
            "registered": {
                detector_id: detector.info()
                for detector_id, detector in sorted(self.detectors.items())
            },
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def collect(self, item: HybridInput) -> tuple[DetectorSignal, ...]:
        """Run every configured detector with timeout and fallback handling."""
        return tuple(
            self._run_slot(slot, item) for slot in self.config.detectors
        )

    def assess(
        self,
        item: HybridInput,
        *,
        config: EnsembleConfig | None = None,
    ) -> HybridAssessment:
        target = config or self.config
        signals = tuple(self._run_slot(slot, item) for slot in target.detectors)
        return self.assess_with_signals(item, signals, config=target)

    def assess_with_signals(
        self,
        item: HybridInput,
        signals: Iterable[DetectorSignal],
        *,
        config: EnsembleConfig | None = None,
    ) -> HybridAssessment:
        """Aggregate precomputed signals, for reproducible evaluation and replay."""
        target = config or self.config
        by_id: dict[str, DetectorSignal] = {}
        for signal in signals:
            if not isinstance(signal, DetectorSignal):
                raise HybridDetectorError("signals must be DetectorSignal instances")
            if signal.detector_id in by_id:
                raise HybridDetectorError(
                    f"duplicate signal for detector {signal.detector_id!r}"
                )
            by_id[signal.detector_id] = signal
        slot_signals: list[tuple[DetectorConfig, DetectorSignal]] = []
        for slot in target.detectors:
            signal = by_id.get(slot.detector_id)
            if signal is None:
                signal = unavailable_signal(
                    detector_id=slot.detector_id,
                    kind=slot.kind,
                    reason="signal_not_supplied",
                )
            else:
                signal = self._normalize_slot_signal(slot, signal)
            slot_signals.append((slot, signal))
        return self._aggregate(item, slot_signals, target)

    def assess_batch(
        self,
        items: Sequence[HybridInput],
        *,
        config: EnsembleConfig | None = None,
    ) -> list[HybridAssessment]:
        return [self.assess(item, config=config) for item in items]

    def health(self) -> tuple[DetectorHealth, ...]:
        now = self._now()
        configured = [slot.detector_id for slot in self.config.detectors]
        extras = sorted(set(self._health) - set(configured))
        return tuple(
            self._health_model(self._health[detector_id], now)
            for detector_id in (*configured, *extras)
        )

    @staticmethod
    def advisory_boundary() -> dict[str, Any]:
        return HybridAssessment.advisory_boundary()

    # ------------------------------------------------------------------
    # Detector execution, availability and fallback
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise HybridDetectorError("clock must return an offset-aware datetime")
        return value.astimezone(UTC)

    def _run_slot(self, slot: DetectorConfig, item: HybridInput) -> DetectorSignal:
        health = self._health[slot.detector_id]
        now = self._now()
        if health.circuit_open_until is not None and now < health.circuit_open_until:
            return unavailable_signal(
                detector_id=slot.detector_id,
                kind=slot.kind,
                reason="detector_circuit_open",
                evidence={
                    "circuit_open_until": health.circuit_open_until.isoformat(),
                    "consecutive_failures": health.consecutive_failures,
                },
            )
        detector = self.detectors.get(slot.detector_id)
        if detector is None:
            return unavailable_signal(
                detector_id=slot.detector_id,
                kind=slot.kind,
                reason="detector_not_registered",
            )
        try:
            signal, latency = self._invoke(detector, item, slot.timeout_seconds)
        except FutureTimeoutError:
            latency = slot.timeout_seconds * 1000.0
            reason = "inference_timeout"
            self._record_failure(
                health, DetectorStatus.TIMEOUT, reason, latency, now
            )
            return self._fallback_or_failure(
                slot, item, DetectorStatus.TIMEOUT, reason, latency, now
            )
        except Exception as exc:  # noqa: BLE001 - converted into explicit evidence
            latency = 0.0
            reason = f"{type(exc).__name__}: {exc}"[:300]
            self._record_failure(health, DetectorStatus.ERROR, reason, latency, now)
            return self._fallback_or_failure(
                slot, item, DetectorStatus.ERROR, reason, latency, now
            )
        if not isinstance(signal, DetectorSignal):
            reason = "detector_returned_non_signal"
            self._record_failure(health, DetectorStatus.ERROR, reason, latency, now)
            return self._fallback_or_failure(
                slot, item, DetectorStatus.ERROR, reason, latency, now
            )
        if signal.detector_id != slot.detector_id:
            reason = (
                f"detector_id_mismatch:{signal.detector_id!r}"
                f"!={slot.detector_id!r}"
            )
            self._record_failure(health, DetectorStatus.ERROR, reason, latency, now)
            return self._fallback_or_failure(
                slot, item, DetectorStatus.ERROR, reason, latency, now
            )
        if signal.kind is not slot.kind:
            reason = (
                f"detector_kind_mismatch:{signal.kind.value!r}"
                f"!={slot.kind.value!r}"
            )
            self._record_failure(health, DetectorStatus.ERROR, reason, latency, now)
            return self._fallback_or_failure(
                slot, item, DetectorStatus.ERROR, reason, latency, now
            )
        if signal.status is DetectorStatus.OK:
            self._record_success(health, signal, latency, now)
            return signal
        if signal.status is DetectorStatus.UNAVAILABLE:
            self._record_unavailable(health, signal, latency, now)
            return signal
        reason = signal.reasons[0] if signal.reasons else signal.status.value
        self._record_failure(health, signal.status, reason, latency, now)
        return self._fallback_or_failure(
            slot, item, signal.status, reason, latency, now
        )

    def _invoke(
        self, detector: Detector, item: HybridInput, timeout_seconds: float
    ) -> tuple[DetectorSignal, float]:
        start = time.perf_counter()
        executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"hybrid-{detector.detector_id}"
        )
        future = executor.submit(detector.score, item)
        try:
            signal = future.result(timeout=timeout_seconds)
        finally:
            # A stuck native call cannot be killed safely; the circuit breaker
            # bounds repeated attempts. The worker may finish in the background.
            executor.shutdown(wait=False, cancel_futures=True)
        return signal, _elapsed_ms(start)

    def _fallback_or_failure(
        self,
        slot: DetectorConfig,
        item: HybridInput,
        status: DetectorStatus,
        reason: str,
        latency: float,
        now: datetime,
    ) -> DetectorSignal:
        fallback_id = slot.fallback_detector_id
        if fallback_id is None:
            return self._failure_signal(slot, status, reason, latency)
        if fallback_id in {detector.detector_id for detector in self.config.detectors}:
            return self._failure_signal(
                slot,
                status,
                f"{reason}; fallback_already_in_ensemble",
                latency,
            )
        fallback = self.detectors.get(fallback_id)
        if fallback is None:
            return self._failure_signal(
                slot, status, f"{reason}; fallback_not_registered", latency
            )
        fallback_health = self._health.setdefault(
            fallback_id, _Health(fallback_id, fallback.kind)
        )
        if (
            fallback_health.circuit_open_until is not None
            and now < fallback_health.circuit_open_until
        ):
            return self._failure_signal(
                slot, status, f"{reason}; fallback_circuit_open", latency
            )
        try:
            fallback_signal, fallback_latency = self._invoke(
                fallback, item, slot.timeout_seconds
            )
        except FutureTimeoutError:
            self._record_failure(
                fallback_health,
                DetectorStatus.TIMEOUT,
                "fallback_inference_timeout",
                slot.timeout_seconds * 1000.0,
                now,
            )
            return self._failure_signal(
                slot, status, f"{reason}; fallback_timeout", latency
            )
        except Exception as exc:  # noqa: BLE001 - converted into explicit evidence
            self._record_failure(
                fallback_health,
                DetectorStatus.ERROR,
                f"fallback_error:{type(exc).__name__}: {exc}"[:300],
                0.0,
                now,
            )
            return self._failure_signal(
                slot, status, f"{reason}; fallback_error", latency
            )
        if (
            not isinstance(fallback_signal, DetectorSignal)
            or fallback_signal.detector_id != fallback_id
        ):
            self._record_failure(
                fallback_health,
                DetectorStatus.ERROR,
                "fallback_returned_invalid_signal",
                fallback_latency,
                now,
            )
            return self._failure_signal(
                slot, status, f"{reason}; fallback_invalid_signal", latency
            )
        if fallback_signal.status is not DetectorStatus.OK:
            if fallback_signal.status is DetectorStatus.UNAVAILABLE:
                self._record_unavailable(
                    fallback_health, fallback_signal, fallback_latency, now
                )
            else:
                self._record_failure(
                    fallback_health,
                    fallback_signal.status,
                    "fallback_unusable",
                    fallback_latency,
                    now,
                )
            return self._failure_signal(
                slot, status, f"{reason}; fallback_unavailable", latency
            )
        self._record_success(
            fallback_health, fallback_signal, fallback_latency, now
        )
        payload = fallback_signal.model_dump(mode="python")
        assert fallback_signal.confidence is not None
        payload["detector_id"] = slot.detector_id
        payload["source_detector_id"] = fallback_id
        payload["confidence"] = (
            fallback_signal.confidence * slot.fallback_confidence_penalty
        )
        payload["evidence"] = {
            **fallback_signal.evidence,
            "fallback_used": True,
            "fallback_from": fallback_id,
            "primary_failure": reason,
            "primary_status": status.value,
        }
        payload["reasons"] = (
            *fallback_signal.reasons,
            f"fallback_used:{fallback_id}",
        )
        return DetectorSignal.model_validate(payload)

    @staticmethod
    def _failure_signal(
        slot: DetectorConfig,
        status: DetectorStatus,
        reason: str,
        latency: float,
    ) -> DetectorSignal:
        return DetectorSignal(
            detector_id=slot.detector_id,
            kind=slot.kind,
            status=status,
            execution_mode=ExecutionMode.NONE,
            evidence={
                "reason": reason,
                "fallback_considered": slot.fallback_detector_id is not None,
            },
            reasons=(reason,),
            latency_ms=max(0.0, latency),
        )

    def _normalize_slot_signal(
        self, slot: DetectorConfig, signal: DetectorSignal
    ) -> DetectorSignal:
        if signal.detector_id != slot.detector_id:
            return DetectorSignal(
                detector_id=slot.detector_id,
                kind=slot.kind,
                status=DetectorStatus.ERROR,
                execution_mode=ExecutionMode.NONE,
                evidence={
                    "reason": (
                        f"detector_id_mismatch:{signal.detector_id!r}"
                        f"!={slot.detector_id!r}"
                    )
                },
                reasons=("detector_id_mismatch",),
            )
        if signal.kind is not slot.kind and signal.source_detector_id is None:
            return DetectorSignal(
                detector_id=slot.detector_id,
                kind=slot.kind,
                status=DetectorStatus.ERROR,
                execution_mode=ExecutionMode.NONE,
                evidence={
                    "reason": (
                        f"detector_kind_mismatch:{signal.kind.value!r}"
                        f"!={slot.kind.value!r}"
                    )
                },
                reasons=("detector_kind_mismatch",),
            )
        return signal

    def _record_success(
        self,
        health: _Health,
        signal: DetectorSignal,
        latency: float,
        now: datetime,
    ) -> None:
        health.total_calls += 1
        health.successes += 1
        health.consecutive_failures = 0
        health.circuit_open_until = None
        health.last_status = DetectorStatus.OK
        health.last_success_at = now
        health.last_latency_ms = max(0.0, latency)
        health.last_error = None

    def _record_unavailable(
        self,
        health: _Health,
        signal: DetectorSignal,
        latency: float,
        now: datetime,
    ) -> None:
        health.total_calls += 1
        health.unavailable_calls += 1
        health.consecutive_failures = 0
        health.circuit_open_until = None
        health.last_status = DetectorStatus.UNAVAILABLE
        health.last_latency_ms = max(0.0, latency)
        health.last_error = signal.reasons[0] if signal.reasons else None

    def _record_failure(
        self,
        health: _Health,
        status: DetectorStatus,
        reason: str,
        latency: float,
        now: datetime,
    ) -> None:
        health.total_calls += 1
        health.failures += 1
        if status is DetectorStatus.TIMEOUT:
            health.timeouts += 1
        health.consecutive_failures += 1
        health.last_status = status
        health.last_failure_at = now
        health.last_latency_ms = max(0.0, latency)
        health.last_error = reason
        if (
            health.consecutive_failures
            >= self.config.availability.failure_threshold
        ):
            health.circuit_open_until = now + timedelta(
                seconds=self.config.availability.cooldown_seconds
            )

    def _health_model(self, health: _Health, now: datetime) -> DetectorHealth:
        state = (
            "open"
            if health.circuit_open_until is not None
            and now < health.circuit_open_until
            else "closed"
        )
        return DetectorHealth(
            detector_id=health.detector_id,
            kind=health.kind,
            state=state,
            total_calls=health.total_calls,
            successes=health.successes,
            failures=health.failures,
            timeouts=health.timeouts,
            unavailable_calls=health.unavailable_calls,
            consecutive_failures=health.consecutive_failures,
            circuit_open_until=health.circuit_open_until,
            last_status=health.last_status,
            last_success_at=health.last_success_at,
            last_failure_at=health.last_failure_at,
            last_latency_ms=health.last_latency_ms,
            last_error=health.last_error,
        )

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------
    def _aggregate(
        self,
        item: HybridInput,
        slot_signals: Sequence[tuple[DetectorConfig, DetectorSignal]],
        config: EnsembleConfig,
    ) -> HybridAssessment:
        now = self._now()
        total_weight = sum(slot.weight for slot, _ in slot_signals)
        if total_weight <= 0.0:
            raise HybridDetectorError("configured detector weights must be positive")

        scored = [
            (slot, signal)
            for slot, signal in slot_signals
            if signal.status is DetectorStatus.OK
            and signal.risk is not None
            and signal.confidence is not None
        ]
        effective = {
            signal.detector_id: slot.weight * float(signal.confidence)
            for slot, signal in scored
        }
        total_effective = sum(effective.values())
        coverage = (
            _clip(total_effective / total_weight) if total_weight > 0 else 0.0
        )

        reasons: list[str] = []
        if not scored or total_effective <= 1e-12:
            risk: float | None = None
            mean_confidence: float | None = None
            weighted_std: float | None = None
            max_delta: float | None = None
            unknown_mass = 1.0
            risk_ambiguity = 1.0
            reasons.append("no_detector_produced_positive_confidence_evidence")
        else:
            risk = _clip(
                sum(
                    effective[signal.detector_id] * float(signal.risk)
                    for _, signal in scored
                )
                / total_effective
            )
            weighted_std = _clip(
                math.sqrt(
                    sum(
                        effective[signal.detector_id]
                        * (float(signal.risk) - risk) ** 2
                        for _, signal in scored
                    )
                    / total_effective
                )
            )
            scored_weight = sum(slot.weight for slot, _ in scored)
            mean_confidence = (
                _clip(total_effective / scored_weight) if scored_weight > 0 else None
            )
            max_delta = 0.0
            for index, (_, left) in enumerate(scored):
                for _, right in scored[index + 1 :]:
                    max_delta = max(
                        max_delta,
                        abs(float(left.risk) - float(right.risk)),
                    )
            unknown_mass = _clip(
                sum(
                    effective[signal.detector_id]
                    * float(signal.evidence.get("unknown_probability", 0.0))
                    for _, signal in scored
                )
                / total_effective
            )
            risk_ambiguity = _clip(1.0 - abs(2.0 * risk - 1.0))

        label_groups: dict[str, list[str]] = {}
        for slot, signal in scored:
            label = risk_to_label(float(signal.risk), config.thresholds)
            label_groups.setdefault(label, []).append(slot.detector_id)
        conflicting_labels = "BENIGN" in label_groups and "HIGH_RISK" in label_groups
        severe = bool(
            (max_delta is not None and max_delta >= config.disagreement.severe_threshold)
            or (
                conflicting_labels
                and config.disagreement.unknown_on_extreme_labels
            )
        )
        disagreement_reasons: list[str] = []
        if max_delta is not None and max_delta >= config.disagreement.severe_threshold:
            disagreement_reasons.append(
                f"max_pairwise_delta={max_delta:.4f} >= "
                f"{config.disagreement.severe_threshold:.4f}"
            )
        if conflicting_labels:
            disagreement_reasons.append(
                "detectors simultaneously reported BENIGN and HIGH_RISK"
            )
        disagreement = DisagreementReport(
            available=len(scored) >= 2,
            detector_count=len(scored),
            max_pairwise_delta=max_delta,
            weighted_std=weighted_std,
            threshold=config.disagreement.severe_threshold,
            severe=severe,
            conflicting_labels=conflicting_labels,
            labels={
                label: tuple(sorted(detector_ids))
                for label, detector_ids in sorted(label_groups.items())
            },
            reasons=tuple(disagreement_reasons),
        )

        disagreement_component = (
            _clip((max_delta or 0.0) / config.disagreement.severe_threshold)
            if config.disagreement.severe_threshold > 0
            else 0.0
        )
        uncertainty_weights = config.uncertainty
        uncertainty_score = _clip(
            uncertainty_weights.coverage_weight * (1.0 - coverage)
            + uncertainty_weights.disagreement_weight * disagreement_component
            + uncertainty_weights.ambiguity_weight * risk_ambiguity
            + uncertainty_weights.unknown_weight * unknown_mass
        )
        if uncertainty_score >= uncertainty_weights.high_threshold:
            tier = "high"
        elif uncertainty_score >= uncertainty_weights.moderate_threshold:
            tier = "moderate"
        else:
            tier = "low"
        uncertainty_reasons: list[str] = []
        if coverage < config.min_coverage:
            uncertainty_reasons.append(
                f"coverage={coverage:.4f} < min_coverage={config.min_coverage:.4f}"
            )
        if severe:
            uncertainty_reasons.append("severe_detector_disagreement")
        if unknown_mass >= 0.5:
            uncertainty_reasons.append(f"unknown_mass={unknown_mass:.4f} >= 0.5")
        if tier == "high":
            uncertainty_reasons.append(
                f"uncertainty={uncertainty_score:.4f} >= "
                f"high_threshold={uncertainty_weights.high_threshold:.4f}"
            )
        forces_unknown = bool(
            tier == "high" and uncertainty_weights.unknown_on_high
        )
        uncertainty = UncertaintyReport(
            tier=tier,
            score=uncertainty_score,
            coverage=coverage,
            mean_confidence=mean_confidence,
            unknown_mass=unknown_mass,
            risk_ambiguity=risk_ambiguity,
            disagreement_component=disagreement_component,
            moderate_threshold=uncertainty_weights.moderate_threshold,
            high_threshold=uncertainty_weights.high_threshold,
            forces_unknown=forces_unknown,
            reasons=tuple(uncertainty_reasons),
        )

        evidence_sufficient = bool(
            coverage + 1e-12 >= config.min_coverage and total_effective > 1e-12
        )
        if risk is None:
            label = "UNKNOWN"
            reasons.append("no_usable_risk_estimate")
        elif not evidence_sufficient:
            label = "UNKNOWN"
            reasons.append(
                f"insufficient_evidence:coverage={coverage:.4f}<"
                f"min_coverage={config.min_coverage:.4f}"
            )
        elif severe and config.disagreement.unknown_on_severe:
            label = "UNKNOWN"
            reasons.append("severe_disagreement_forces_unknown")
        elif forces_unknown:
            label = "UNKNOWN"
            reasons.append("high_uncertainty_forces_unknown")
        else:
            label = risk_to_label(risk, config.thresholds)
            if label == "BENIGN":
                reasons.append(
                    f"risk={risk:.4f} < benign_max={config.thresholds.benign_max:.4f}"
                )
            elif label == "SUSPICIOUS":
                reasons.append(
                    f"risk={risk:.4f} in "
                    f"[{config.thresholds.suspicious_min:.4f}, "
                    f"{config.thresholds.high_risk_min:.4f})"
                )
            elif label == "HIGH_RISK":
                reasons.append(
                    f"risk={risk:.4f} >= "
                    f"high_risk_min={config.thresholds.high_risk_min:.4f}"
                )
            else:
                reasons.append("risk_fell_inside_configured_unknown_band")

        confidence = 0.0
        if risk is not None and mean_confidence is not None:
            confidence = _clip(
                coverage
                * mean_confidence
                * (1.0 - 0.5 * disagreement_component)
            )

        contributions: list[Contribution] = []
        for slot, signal in slot_signals:
            if (
                signal.status is DetectorStatus.OK
                and signal.risk is not None
                and signal.confidence is not None
                and total_effective > 0.0
            ):
                effective_weight = slot.weight * float(signal.confidence)
                share = _clip(effective_weight / total_effective)
                contribution = _clip(share * float(signal.risk))
            else:
                effective_weight = 0.0
                share = 0.0
                contribution = None
            contributions.append(
                Contribution(
                    detector_id=slot.detector_id,
                    kind=signal.kind,
                    status=signal.status,
                    execution_mode=signal.execution_mode,
                    configured_weight=slot.weight,
                    effective_weight=_clip(effective_weight),
                    normalized_share=share,
                    risk=signal.risk,
                    confidence=signal.confidence,
                    label=signal.label,
                    native_label=signal.native_label,
                    contribution=contribution,
                    source_detector_id=signal.source_detector_id,
                    reasons=signal.reasons,
                    latency_ms=signal.latency_ms,
                )
            )
        if any(signal.source_detector_id for _, signal in slot_signals):
            reasons.append("fallback_evidence_used")

        health_ids = [slot.detector_id for slot, _ in slot_signals]
        for _, signal in slot_signals:
            if (
                signal.source_detector_id is not None
                and signal.source_detector_id not in health_ids
            ):
                health_ids.append(signal.source_detector_id)
        health = tuple(
            self._health_model(self._health[detector_id], now)
            for detector_id in health_ids
            if detector_id in self._health
        )

        return HybridAssessment(
            assessment_id=str(uuid4()),
            record_id=item.record_id,
            assessed_at=now,
            label=label,
            risk_score=risk,
            confidence=confidence,
            coverage=coverage,
            evidence_sufficient=evidence_sufficient,
            config_version=config.config_version,
            config_fingerprint=config.fingerprint(),
            contributions=tuple(contributions),
            signals=tuple(signal for _, signal in slot_signals),
            disagreement=disagreement,
            uncertainty=uncertainty,
            health=health,
            reasons=tuple(dict.fromkeys(reasons)),
        )
