"""Standardized detector adapters for the advisory hybrid ensemble.

Each adapter converts one independent evidence source into a
:class:`DetectorSignal`. Adapters are deliberately thin: they do not grant,
deny or alter permissions, and they never convert an unavailable source into a
benign score.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np

from ml_engine.models.baseline.rules import RULESET_VERSION, RuleBasedClassifier
from ml_engine.threat_detection.hybrid_contracts import (
    ADVISORY_EFFECT,
    DEFAULT_TAXONOMY_RISK,
    TAXONOMY_LABELS,
    DetectorKind,
    DetectorSignal,
    DetectorStatus,
    ExecutionMode,
    HybridInput,
    ThresholdConfig,
    VerifiedContextRiskConfig,
    risk_to_label,
    utc_now,
)
from ml_engine.training.schema import ProcessedRecord


class Detector(Protocol):
    """Minimal interface implemented by every hybrid evidence source."""

    detector_id: str
    kind: DetectorKind

    def score(self, item: HybridInput) -> DetectorSignal:
        """Return one advisory signal or an explicit unavailable signal."""
        ...

    def info(self) -> dict[str, Any]:
        """Return non-sensitive version and execution metadata."""
        ...


class ProbabilityModel(Protocol):
    """The subset of ``ModelPredictor`` used by the live adapter."""

    classes: Sequence[str]

    def predict_proba(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        ...


RecordFactory = Callable[[HybridInput], ProcessedRecord]


def _clip(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("detector produced a non-finite value")
    return max(0.0, min(1.0, float(value)))


def _elapsed_ms(start: float) -> float:
    return max(0.0, (time.perf_counter() - start) * 1000.0)


def _complete_probabilities(
    classes: Sequence[str], row: Sequence[float]
) -> dict[str, float]:
    values = {label: 0.0 for label in TAXONOMY_LABELS}
    for label, probability in zip(classes, row, strict=True):
        if label not in values:
            raise ValueError(f"unexpected taxonomy label {label!r}")
        values[label] = float(probability)
    if any(not 0.0 <= value <= 1.0 for value in values.values()):
        raise ValueError("probabilities must be in [0, 1]")
    total = sum(values.values())
    if total <= 0.0:
        raise ValueError("probabilities must have positive mass")
    if abs(total - 1.0) > 1e-6:
        values = {label: value / total for label, value in values.items()}
    return values


def signal_from_taxonomy(
    *,
    detector_id: str,
    kind: DetectorKind,
    probabilities: Mapping[str, float],
    confidence: float,
    thresholds: ThresholdConfig,
    taxonomy_risk: Mapping[str, float] | None = None,
    execution_mode: ExecutionMode = ExecutionMode.LIVE,
    native_label: str | None = None,
    evidence: Mapping[str, Any] | None = None,
    reasons: Sequence[str] = (),
    latency_ms: float | None = None,
    model_id: str | None = None,
    model_version: str | None = None,
    artifact_hash: str | None = None,
    source_detector_id: str | None = None,
) -> DetectorSignal:
    """Convert a six-class distribution into one standardized signal.

    The risk is the expected taxonomy risk. ``UNKNOWN`` receives a neutral
    risk and reduces confidence through the unknown mass, so a model that
    abstains cannot be mistaken for a benign model.
    """
    risk_map = taxonomy_risk or DEFAULT_TAXONOMY_RISK
    missing = set(TAXONOMY_LABELS) - set(probabilities)
    if missing:
        raise ValueError(f"missing taxonomy probabilities: {sorted(missing)}")
    values = {label: float(probabilities[label]) for label in TAXONOMY_LABELS}
    if any(not 0.0 <= value <= 1.0 for value in values.values()):
        raise ValueError("taxonomy probabilities must be in [0, 1]")
    total = sum(values.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError("taxonomy probabilities must sum to one")
    risk = sum(values[label] * float(risk_map[label]) for label in TAXONOMY_LABELS)
    unknown_mass = values["UNKNOWN"]
    effective_confidence = _clip(confidence) * (1.0 - unknown_mass)
    native = native_label or max(values, key=values.get)
    payload = dict(evidence or {})
    payload.setdefault("unknown_probability", unknown_mass)
    payload.setdefault("taxonomy_risk_used", dict(risk_map))
    return DetectorSignal(
        detector_id=detector_id,
        kind=kind,
        status=DetectorStatus.OK,
        execution_mode=execution_mode,
        risk=_clip(risk),
        confidence=_clip(effective_confidence),
        label=risk_to_label(_clip(risk), thresholds),
        native_label=native,
        taxonomy_probabilities=values,
        evidence=payload,
        reasons=tuple(reasons),
        latency_ms=latency_ms,
        model_id=model_id,
        model_version=model_version,
        artifact_hash=artifact_hash,
        source_detector_id=source_detector_id,
    )


def unavailable_signal(
    *,
    detector_id: str,
    kind: DetectorKind,
    reason: str,
    latency_ms: float | None = None,
    evidence: Mapping[str, Any] | None = None,
) -> DetectorSignal:
    """Build an explicit unavailable signal with no risk or label."""
    payload = dict(evidence or {})
    payload["reason"] = reason
    return DetectorSignal(
        detector_id=detector_id,
        kind=kind,
        status=DetectorStatus.UNAVAILABLE,
        execution_mode=ExecutionMode.NONE,
        evidence=payload,
        reasons=(reason,),
        latency_ms=latency_ms,
    )


class RuleDetector:
    """Live adapter over the transparent keyword/regex baseline."""

    kind = DetectorKind.RULE_BASED

    def __init__(
        self,
        classifier: RuleBasedClassifier,
        *,
        thresholds: ThresholdConfig,
        taxonomy_risk: Mapping[str, float] | None = None,
        detector_id: str = "rule_keyword",
    ) -> None:
        self.classifier = classifier
        self.thresholds = thresholds
        self.taxonomy_risk = dict(taxonomy_risk or DEFAULT_TAXONOMY_RISK)
        self.detector_id = detector_id

    def info(self) -> dict[str, Any]:
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "ruleset_version": getattr(
                self.classifier, "ruleset_version", RULESET_VERSION
            ),
            "classes": list(self.classifier.classes_),
            "execution_mode": ExecutionMode.LIVE.value,
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        # RuleBasedClassifier reads only ``record.text``; HybridInput is a
        # runtime-compatible duck type for that narrow use.
        record = cast(ProcessedRecord, item)
        row = self.classifier.predict_proba([record])[0]
        classes = tuple(str(label) for label in self.classifier.classes_)
        probabilities = _complete_probabilities(classes, row)
        native = classes[int(np.argmax(row))]
        matches = self.classifier.explain(record)
        reasons = tuple(f"rule_match:{label}" for label in sorted(matches))
        return signal_from_taxonomy(
            detector_id=self.detector_id,
            kind=self.kind,
            probabilities=probabilities,
            confidence=float(np.max(row)),
            thresholds=self.thresholds,
            taxonomy_risk=self.taxonomy_risk,
            execution_mode=ExecutionMode.LIVE,
            native_label=native,
            evidence={
                "ruleset_version": getattr(
                    self.classifier, "ruleset_version", RULESET_VERSION
                ),
                "matches": matches,
                "classifier_classes": list(classes),
            },
            reasons=reasons,
            latency_ms=_elapsed_ms(start),
        )


_WORD_PATTERN = re.compile(r"[A-Za-z0-9']+")
_FEATURE_NAMES: tuple[str, ...] = (
    "character_count",
    "word_count",
    "mean_word_length",
    "uppercase_ratio",
    "digit_ratio",
    "punctuation_ratio",
    "unique_word_ratio",
)


def _text_features(text: str) -> np.ndarray:
    words = _WORD_PATTERN.findall(text)
    character_count = len(text)
    word_count = len(words)
    lengths = [len(word) for word in words]
    letters = [character for character in text if character.isalpha()]
    uppercase = sum(1 for character in letters if character.isupper())
    digits = sum(1 for character in text if character.isdigit())
    punctuation = sum(
        1
        for character in text
        if not character.isalnum() and not character.isspace()
    )
    return np.asarray(
        [
            float(character_count),
            float(word_count),
            float(np.mean(lengths)) if lengths else 0.0,
            uppercase / len(letters) if letters else 0.0,
            digits / character_count if character_count else 0.0,
            punctuation / character_count if character_count else 0.0,
            len({word.lower() for word in words}) / word_count
            if word_count
            else 0.0,
        ],
        dtype=np.float64,
    )


class StatisticalAnomalyDetector:
    """Pure-NumPy text-statistic anomaly detector fit on unlabelled text.

    The detector fits robust feature medians and distances on training text
    only. It never reads labels, group identifiers or synthetic metadata.
    ``score`` is a bounded distance transform, not a calibrated probability;
    the detector therefore declares a fixed reliability below one.
    """

    kind = DetectorKind.STATISTICAL_ANOMALY

    def __init__(
        self,
        *,
        thresholds: ThresholdConfig,
        reliability: float = 0.65,
        detector_id: str = "statistical_anomaly",
    ) -> None:
        if not 0.0 < reliability <= 1.0:
            raise ValueError("reliability must be in (0, 1]")
        self.thresholds = thresholds
        self.reliability = float(reliability)
        self.detector_id = detector_id
        self._median: np.ndarray | None = None
        self._scale: np.ndarray | None = None
        self._p50_distance: float | None = None
        self._p95_distance: float | None = None
        self.fit_count = 0

    def info(self) -> dict[str, Any]:
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "method": "robust_diagonal_text_statistics",
            "feature_names": list(_FEATURE_NAMES),
            "fit_count": self.fit_count,
            "reliability": self.reliability,
            "labels_used": False,
            "metadata_used": False,
            "execution_mode": ExecutionMode.LIVE.value,
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def fit(self, texts: Sequence[str]) -> StatisticalAnomalyDetector:
        if not texts:
            raise ValueError("statistical anomaly detector requires training text")
        matrix = np.vstack([_text_features(text) for text in texts])
        median = np.median(matrix, axis=0)
        mad = np.median(np.abs(matrix - median), axis=0) * 1.4826
        std = np.std(matrix, axis=0)
        scale = np.where(mad > 1e-6, mad, np.where(std > 1e-6, std, 1.0))
        distances = np.sqrt(
            np.mean(np.square((matrix - median) / scale), axis=1)
        )
        self._median = median
        self._scale = scale
        self._p50_distance = float(np.quantile(distances, 0.50))
        self._p95_distance = float(np.quantile(distances, 0.95))
        self.fit_count = len(texts)
        return self

    def _distance(self, text: str) -> float:
        if self._median is None or self._scale is None:
            raise RuntimeError("statistical anomaly detector is not fitted")
        vector = _text_features(text)
        return float(
            np.sqrt(np.mean(np.square((vector - self._median) / self._scale)))
        )

    def _score(self, distance: float) -> float:
        if self._p50_distance is None or self._p95_distance is None:
            raise RuntimeError("statistical anomaly detector is not fitted")
        lower = self._p50_distance
        upper = self._p95_distance
        if distance <= lower:
            return 0.0
        if upper > lower:
            if distance <= upper:
                return 0.5 * (distance - lower) / (upper - lower)
            return min(1.0, 0.5 + 0.5 * (distance - upper) / max(upper, 1e-6))
        return min(1.0, 0.5 + 0.5 * (distance - upper) / max(upper, 1e-6))

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        distance = self._distance(item.text)
        score = _clip(self._score(distance))
        return DetectorSignal(
            detector_id=self.detector_id,
            kind=self.kind,
            status=DetectorStatus.OK,
            execution_mode=ExecutionMode.LIVE,
            risk=score,
            confidence=self.reliability,
            label=risk_to_label(score, self.thresholds),
            native_label="ANOMALY_SCORE",
            evidence={
                "distance": distance,
                "train_p50_distance": self._p50_distance,
                "train_p95_distance": self._p95_distance,
                "feature_values": dict(
                    zip(_FEATURE_NAMES, _text_features(item.text).tolist())
                ),
                "method": "robust_diagonal_text_statistics",
                "fit_count": self.fit_count,
                "labels_used": False,
                "metadata_used": False,
            },
            reasons=("statistical_anomaly_score",),
            latency_ms=_elapsed_ms(start),
        )


class TransformerDetector:
    """Live adapter over a calibrated transformer predictor."""

    kind = DetectorKind.TRANSFORMER

    def __init__(
        self,
        predictor: Any,
        *,
        thresholds: ThresholdConfig,
        taxonomy_risk: Mapping[str, float] | None = None,
        detector_id: str = "transformer",
    ) -> None:
        self.predictor = predictor
        self.thresholds = thresholds
        self.taxonomy_risk = dict(taxonomy_risk or DEFAULT_TAXONOMY_RISK)
        self.detector_id = detector_id

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        thresholds: ThresholdConfig,
        taxonomy_risk: Mapping[str, float] | None = None,
        detector_id: str = "transformer",
        device: str = "auto",
        batch_size: int = 16,
        mc_samples: int = 0,
    ) -> TransformerDetector:
        # Keep the optional PyTorch/Transformers import lazy.
        from ml_engine.models.transformer.runtime import TransformerPredictor

        predictor = TransformerPredictor.from_artifact(
            directory,
            device=device,
            batch_size=batch_size,
            mc_samples=mc_samples,
        )
        return cls(
            predictor,
            thresholds=thresholds,
            taxonomy_risk=taxonomy_risk,
            detector_id=detector_id,
        )

    def info(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "execution_mode": ExecutionMode.LIVE.value,
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }
        if hasattr(self.predictor, "info"):
            info.update(self.predictor.info())
        return info

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        prediction = self.predictor.predict(item.text)
        probabilities = {
            label: float(prediction.probabilities[label]) for label in TAXONOMY_LABELS
        }
        anomaly = _clip(float(prediction.anomaly_score))
        confidence = _clip(float(prediction.confidence) * (1.0 - 0.5 * anomaly))
        reasons: list[str] = []
        if prediction.ood.get("is_out_of_distribution"):
            reasons.append("out_of_distribution")
        if prediction.uncertainty.get("confidence_tier") == "low":
            reasons.append("low_confidence_tier")
        if prediction.requires_review:
            reasons.append("requires_review")
        if anomaly >= 0.5:
            reasons.append("anomaly_score_high")
        return signal_from_taxonomy(
            detector_id=self.detector_id,
            kind=self.kind,
            probabilities=probabilities,
            confidence=confidence,
            thresholds=self.thresholds,
            taxonomy_risk=self.taxonomy_risk,
            execution_mode=ExecutionMode.LIVE,
            native_label=str(prediction.label),
            evidence={
                "anomaly_score": anomaly,
                "ood": dict(prediction.ood),
                "uncertainty": dict(prediction.uncertainty),
                "requires_review": bool(prediction.requires_review),
                "base_confidence": float(prediction.confidence),
            },
            reasons=reasons,
            latency_ms=_elapsed_ms(start),
            model_id=str(prediction.model_id),
            model_version=str(prediction.model_version),
            artifact_hash=str(prediction.artifact_hash),
        )


class TraditionalMLDetector:
    """Live adapter over a fitted baseline ``ModelPredictor``.

    A caller must supply a factory that turns a minimized ``HybridInput`` into
    the processed record expected by the baseline feature pipeline. Keeping
    that conversion explicit avoids silently inventing features at inference
    time.
    """

    kind = DetectorKind.TRADITIONAL_ML

    def __init__(
        self,
        predictor: ProbabilityModel,
        record_factory: RecordFactory,
        *,
        thresholds: ThresholdConfig,
        taxonomy_risk: Mapping[str, float] | None = None,
        detector_id: str = "traditional_ml",
    ) -> None:
        self.predictor = predictor
        self.record_factory = record_factory
        self.thresholds = thresholds
        self.taxonomy_risk = dict(taxonomy_risk or DEFAULT_TAXONOMY_RISK)
        self.detector_id = detector_id

    def info(self) -> dict[str, Any]:
        classes = tuple(str(label) for label in self.predictor.classes)
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "classes": list(classes),
            "execution_mode": ExecutionMode.LIVE.value,
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        record = self.record_factory(item)
        row = self.predictor.predict_proba([record])[0]
        classes = tuple(str(label) for label in self.predictor.classes)
        probabilities = _complete_probabilities(classes, row)
        native = classes[int(np.argmax(row))]
        return signal_from_taxonomy(
            detector_id=self.detector_id,
            kind=self.kind,
            probabilities=probabilities,
            confidence=float(np.max(row)),
            thresholds=self.thresholds,
            taxonomy_risk=self.taxonomy_risk,
            execution_mode=ExecutionMode.LIVE,
            native_label=native,
            evidence={"model_classes": list(classes)},
            latency_ms=_elapsed_ms(start),
        )


class ReplayedTraditionalMLDetector:
    """Adapter over frozen baseline predictions.

    This path exists because scikit-learn native inference is blocked on the
    measurement host. Signals are explicitly marked ``replayed`` and are never
    described as live classifier inference.
    """

    kind = DetectorKind.TRADITIONAL_ML

    def __init__(
        self,
        predictions: Mapping[str, Mapping[str, Any]],
        *,
        thresholds: ThresholdConfig,
        taxonomy_risk: Mapping[str, float] | None = None,
        detector_id: str = "traditional_ml",
        source_experiment: str,
        source_model_id: str = "svm-tfidf",
    ) -> None:
        self.predictions = dict(predictions)
        self.thresholds = thresholds
        self.taxonomy_risk = dict(taxonomy_risk or DEFAULT_TAXONOMY_RISK)
        self.detector_id = detector_id
        self.source_experiment = source_experiment
        self.source_model_id = source_model_id

    @classmethod
    def load_predictions(cls, path: str | Path) -> dict[str, dict[str, Any]]:
        predictions: dict[str, dict[str, Any]] = {}
        with Path(path).open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise TypeError(f"prediction line {line_number} is not an object")
                record_id = payload.get("record_id")
                probabilities = payload.get("probabilities")
                if not isinstance(record_id, str) or not isinstance(
                    probabilities, dict
                ):
                    raise TypeError(
                        f"prediction line {line_number} lacks record_id or probabilities"
                    )
                if set(probabilities) != set(TAXONOMY_LABELS):
                    raise ValueError(
                        f"prediction line {line_number} does not cover the taxonomy"
                    )
                predictions[record_id] = {
                    "probabilities": {
                        label: float(probabilities[label])
                        for label in TAXONOMY_LABELS
                    },
                    "confidence": float(
                        payload.get(
                            "confidence",
                            max(float(value) for value in probabilities.values()),
                        )
                    ),
                    "predicted_label": str(
                        payload.get(
                            "predicted_label",
                            max(probabilities, key=probabilities.get),
                        )
                    ),
                }
        return predictions

    def info(self) -> dict[str, Any]:
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "source_experiment": self.source_experiment,
            "source_model_id": self.source_model_id,
            "execution_mode": ExecutionMode.REPLAYED.value,
            "live_inference": False,
            "prediction_count": len(self.predictions),
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        payload = self.predictions.get(item.record_id)
        if payload is None:
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="replayed_prediction_missing",
                latency_ms=_elapsed_ms(start),
                evidence={
                    "source_experiment": self.source_experiment,
                    "source_model_id": self.source_model_id,
                    "record_id": item.record_id,
                },
            )
        probabilities = {
            label: float(payload["probabilities"][label])
            for label in TAXONOMY_LABELS
        }
        return signal_from_taxonomy(
            detector_id=self.detector_id,
            kind=self.kind,
            probabilities=probabilities,
            confidence=float(payload["confidence"]),
            thresholds=self.thresholds,
            taxonomy_risk=self.taxonomy_risk,
            execution_mode=ExecutionMode.REPLAYED,
            native_label=str(payload["predicted_label"]),
            evidence={
                "source_experiment": self.source_experiment,
                "source_model_id": self.source_model_id,
                "live_inference": False,
                "limitation": (
                    "Frozen baseline predictions replayed from a saved "
                    "experiment; not live scikit-learn inference."
                ),
            },
            reasons=("replayed_prediction",),
            latency_ms=_elapsed_ms(start),
            model_id=self.source_model_id,
        )


class VerifiedContextDetector:
    """Adapter over explicitly verified contextual security metadata.

    The adapter consumes only :class:`VerifiedContext` supplied by a trusted
    upstream component. It ignores free-form record metadata, including the
    synthetic ``event_family`` and ``severity`` fields that encode labels.
    """

    kind = DetectorKind.VERIFIED_CONTEXT

    def __init__(
        self,
        *,
        thresholds: ThresholdConfig,
        context_risk: VerifiedContextRiskConfig | None = None,
        detector_id: str = "verified_context",
        max_future_skew_seconds: float = 60.0,
        clock: Callable[[], Any] = utc_now,
    ) -> None:
        self.thresholds = thresholds
        self.context_risk = context_risk or VerifiedContextRiskConfig()
        self.detector_id = detector_id
        self.max_future_skew_seconds = float(max_future_skew_seconds)
        self.clock = clock

    def info(self) -> dict[str, Any]:
        return {
            "detector_id": self.detector_id,
            "kind": self.kind.value,
            "reliability": self.context_risk.reliability,
            "free_form_metadata_used": False,
            "execution_mode": ExecutionMode.LIVE.value,
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def score(self, item: HybridInput) -> DetectorSignal:
        start = time.perf_counter()
        context = item.verified_context
        if context is None:
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="verified_context_not_supplied",
                latency_ms=_elapsed_ms(start),
                evidence={"free_form_metadata_used": False},
            )
        if not context.signature_verified:
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="verified_context_signature_not_verified",
                latency_ms=_elapsed_ms(start),
                evidence={
                    "context_id": context.context_id,
                    "issuer": context.issuer,
                },
            )
        now = self.clock()
        if context.expires_at <= now:
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="verified_context_expired",
                latency_ms=_elapsed_ms(start),
                evidence={
                    "context_id": context.context_id,
                    "issuer": context.issuer,
                    "expires_at": context.expires_at.isoformat(),
                },
            )
        if context.issued_at > now + timedelta(
            seconds=self.max_future_skew_seconds
        ):
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="verified_context_not_yet_valid",
                latency_ms=_elapsed_ms(start),
                evidence={
                    "context_id": context.context_id,
                    "issuer": context.issuer,
                    "issued_at": context.issued_at.isoformat(),
                },
            )

        components: list[tuple[str, str, float]] = []
        mappings: tuple[tuple[str, Any, Mapping[str, float]], ...] = (
            (
                "data_classification",
                context.data_classification,
                self.context_risk.data_classification,
            ),
            ("access_scope", context.access_scope, self.context_risk.access_scope),
            (
                "agent_trust_tier",
                context.agent_trust_tier,
                self.context_risk.agent_trust_tier,
            ),
        )
        for name, value, mapping in mappings:
            if value is not None:
                components.append((name, str(value), float(mapping[str(value)])))
        if context.known_threat_indicator is not None:
            key = str(bool(context.known_threat_indicator)).lower()
            components.append(
                (
                    "known_threat_indicator",
                    key,
                    float(self.context_risk.known_threat_indicator[key]),
                )
            )
        if not components:
            return unavailable_signal(
                detector_id=self.detector_id,
                kind=self.kind,
                reason="verified_context_has_no_supported_items",
                latency_ms=_elapsed_ms(start),
                evidence={
                    "context_id": context.context_id,
                    "issuer": context.issuer,
                },
            )

        risk = max(component[2] for component in components)
        # More independent verified dimensions produce more confidence.
        coverage = len(components) / 4.0
        confidence = self.context_risk.reliability * (0.5 + 0.5 * coverage)
        return DetectorSignal(
            detector_id=self.detector_id,
            kind=self.kind,
            status=DetectorStatus.OK,
            execution_mode=ExecutionMode.LIVE,
            risk=_clip(risk),
            confidence=_clip(confidence),
            label=risk_to_label(_clip(risk), self.thresholds),
            native_label="VERIFIED_CONTEXT",
            evidence={
                "context_id": context.context_id,
                "issuer": context.issuer,
                "expires_at": context.expires_at.isoformat(),
                "signature_verified": True,
                "components": [
                    {"name": name, "value": value, "risk": component_risk}
                    for name, value, component_risk in components
                ],
                "component_count": len(components),
                "free_form_metadata_used": False,
            },
            reasons=tuple(
                f"verified_context:{name}={value}"
                for name, value, _ in components
            ),
            latency_ms=_elapsed_ms(start),
        )
