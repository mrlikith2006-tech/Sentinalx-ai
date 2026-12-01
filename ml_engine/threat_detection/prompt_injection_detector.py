"""Advisory prompt-injection signal detection from the six-class model.

The detector derives a binary review signal from the calibrated
``SUSPICIOUS_INPUT`` probability. It does not generate, store or validate
operational injection payloads, and a positive result is not proof of an
attack. It cannot authorize or deny any protected action.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.runtime import Prediction, TransformerPredictor

POSITIVE_CLASS = "SUSPICIOUS_INPUT"


class ThresholdError(ValueError):
    """A review threshold cannot be selected from the supplied labels."""


def select_review_threshold(
    probabilities: Sequence[float],
    labels: Sequence[str],
    *,
    positive_label: str = POSITIVE_CLASS,
) -> dict[str, Any]:
    """Choose a validation-only F1 threshold for the positive class."""
    values = np.asarray(probabilities, dtype=np.float64)
    if values.ndim != 1 or len(values) != len(labels):
        raise ThresholdError("probabilities and labels must be equal-length vectors")
    if np.any(~np.isfinite(values)) or np.any(values < 0) or np.any(values > 1):
        raise ThresholdError("probabilities must be finite values in [0, 1]")
    binary = np.asarray([label == positive_label for label in labels], dtype=bool)
    positives = int(binary.sum())
    negatives = int(len(binary) - positives)
    if positives == 0 or negatives == 0:
        return {
            "threshold": 0.5,
            "status": "insufficient_data",
            "f1": None,
            "precision": None,
            "recall": None,
            "n_samples": len(binary),
            "positives": positives,
            "negatives": negatives,
            "note": "Both positive and negative validation examples are required.",
        }

    candidates = np.unique(np.concatenate(([0.5], values)))
    best: tuple[float, float, float, float] | None = None
    for threshold in candidates:
        predicted = values >= threshold
        true_positive = int(np.sum(predicted & binary))
        false_positive = int(np.sum(predicted & ~binary))
        false_negative = int(np.sum(~predicted & binary))
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        score = (f1, -abs(float(threshold) - 0.5), -float(threshold))
        if best is None or score > best[0]:
            best = (score, float(threshold), precision, recall, f1)
    assert best is not None
    _, threshold, precision, recall, f1 = best
    return {
        "threshold": float(threshold),
        "status": "fitted",
        "f1": float(f1),
        "precision": float(precision),
        "recall": float(recall),
        "n_samples": len(binary),
        "positives": positives,
        "negatives": negatives,
        "note": "Selected on validation data only; not an authorization rule.",
    }


class PromptInjectionAssessment(BaseModel):
    """One advisory prompt-injection review result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    artifact_hash: str
    suspicious_probability: float = Field(ge=0.0, le=1.0)
    threshold: float = Field(ge=0.0, le=1.0)
    threshold_source: str
    is_suspicious: bool
    predicted_label: str
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float]
    uncertainty: dict[str, Any]
    ood: dict[str, Any]
    anomaly_score: float = Field(ge=0.0, le=1.0)
    requires_review: bool
    advisory: bool = True
    authorization_effect: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class PromptInjectionDetector:
    """Binary review signal derived from a calibrated multiclass model."""

    ADVISORY_ONLY = True
    AUTHORIZATION_EFFECT = "none"

    def __init__(
        self,
        predictor: TransformerPredictor,
        *,
        threshold: float = 0.5,
        threshold_source: str = "fixed_0.5",
    ) -> None:
        if not 0.0 <= threshold <= 1.0:
            raise ThresholdError("threshold must be in [0, 1]")
        if POSITIVE_CLASS not in predictor.classes:
            raise ThresholdError(
                f"artifact does not contain the {POSITIVE_CLASS} class"
            )
        self.predictor = predictor
        self.threshold = float(threshold)
        self.threshold_source = threshold_source

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        device: str = "auto",
        batch_size: int = 16,
        mc_samples: int = 0,
        threshold: float | None = None,
    ) -> PromptInjectionDetector:
        predictor = TransformerPredictor.from_artifact(
            directory,
            device=device,
            batch_size=batch_size,
            mc_samples=mc_samples,
        )
        manifest_threshold = predictor.loaded.manifest.injection_threshold
        resolved = threshold
        source = "explicit_override"
        if resolved is None and manifest_threshold is not None:
            resolved = manifest_threshold
            source = predictor.loaded.manifest.injection_threshold_source
        if resolved is None:
            resolved = 0.5
            source = "fixed_0.5_default"
        return cls(
            predictor,
            threshold=resolved,
            threshold_source=source,
        )

    def info(self) -> dict[str, Any]:
        info = self.predictor.info()
        info.update(
            {
                "entry_point": "PromptInjectionDetector",
                "positive_class": POSITIVE_CLASS,
                "threshold": self.threshold,
                "threshold_source": self.threshold_source,
                "advisory_only": self.ADVISORY_ONLY,
                "authorization_effect": self.AUTHORIZATION_EFFECT,
            }
        )
        return info

    def _assessment(self, prediction: Prediction) -> PromptInjectionAssessment:
        probability = prediction.probabilities.get(POSITIVE_CLASS)
        if probability is None:
            raise ThresholdError(
                f"prediction did not include the {POSITIVE_CLASS} probability"
            )
        is_suspicious = probability >= self.threshold
        return PromptInjectionAssessment(
            model_id=prediction.model_id,
            model_version=prediction.model_version,
            artifact_hash=prediction.artifact_hash,
            suspicious_probability=float(probability),
            threshold=self.threshold,
            threshold_source=self.threshold_source,
            is_suspicious=bool(is_suspicious),
            predicted_label=prediction.label,
            confidence=prediction.confidence,
            probabilities=prediction.probabilities,
            uncertainty=prediction.uncertainty,
            ood=prediction.ood,
            anomaly_score=prediction.anomaly_score,
            requires_review=bool(is_suspicious or prediction.requires_review),
        )

    def detect(self, text: str) -> PromptInjectionAssessment:
        return self._assessment(self.predictor.predict(text))

    def detect_batch(self, texts: Sequence[str]) -> list[PromptInjectionAssessment]:
        return [
            self._assessment(prediction)
            for prediction in self.predictor.predict_batch(texts)
        ]

    @staticmethod
    def advisory_boundary() -> dict[str, Any]:
        return {
            "advisory_only": True,
            "authorization_effect": "none",
            "positive_class": POSITIVE_CLASS,
            "allowed_uses": (
                "Review triage",
                "Detection research",
                "Comparison with baseline models",
            ),
            "prohibited_uses": (
                "Blocking or approving a request without human review",
                "Changing gateway policy",
                "Generating or testing operational injection payloads",
                "Claiming proof of an attack from a model score",
            ),
        }
