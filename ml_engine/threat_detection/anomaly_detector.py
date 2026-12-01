"""Advisory out-of-distribution and uncertainty detection.

The detector combines energy, entropy and maximum-probability signals fit on
the validation split. It is a review aid for inputs that look unlike the
approved synthetic distribution; it is not an attack detector and cannot
authorize or deny a protected action.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.runtime import Prediction, TransformerPredictor


class AnomalyThresholdError(ValueError):
    """The anomaly detector configuration is invalid."""


class AnomalyAssessment(BaseModel):
    """One advisory OOD/anomaly review result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    artifact_hash: str
    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    anomaly_score: float = Field(ge=0.0, le=1.0)
    review_threshold: float = Field(ge=0.0, le=1.0)
    is_out_of_distribution: bool
    review_recommended: bool
    review_reasons: tuple[str, ...]
    signals: dict[str, Any]
    uncertainty: dict[str, Any]
    probabilities: dict[str, float]
    advisory: bool = True
    authorization_effect: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class AnomalyDetector:
    """OOD and uncertainty review signal over a verified artifact."""

    ADVISORY_ONLY = True
    AUTHORIZATION_EFFECT = "none"

    def __init__(
        self,
        predictor: TransformerPredictor,
        *,
        review_threshold: float = 0.5,
    ) -> None:
        if not 0.0 <= review_threshold <= 1.0:
            raise AnomalyThresholdError("review_threshold must be in [0, 1]")
        self.predictor = predictor
        self.review_threshold = float(review_threshold)

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        device: str = "auto",
        batch_size: int = 16,
        mc_samples: int = 0,
        review_threshold: float = 0.5,
    ) -> AnomalyDetector:
        predictor = TransformerPredictor.from_artifact(
            directory,
            device=device,
            batch_size=batch_size,
            mc_samples=mc_samples,
        )
        return cls(predictor, review_threshold=review_threshold)

    def info(self) -> dict[str, Any]:
        info = self.predictor.info()
        info.update(
            {
                "entry_point": "AnomalyDetector",
                "review_threshold": self.review_threshold,
                "advisory_only": self.ADVISORY_ONLY,
                "authorization_effect": self.AUTHORIZATION_EFFECT,
            }
        )
        return info

    def _assessment(self, prediction: Prediction) -> AnomalyAssessment:
        reasons: list[str] = []
        flags = prediction.ood.get("flags", {})
        for name, active in flags.items():
            if active:
                reasons.append(str(name))
        if prediction.uncertainty.get("confidence_tier") == "low":
            reasons.append("low_confidence")
        if prediction.anomaly_score >= self.review_threshold:
            reasons.append("anomaly_score_threshold")
        if prediction.ood.get("is_out_of_distribution"):
            reasons.append("out_of_distribution")
        # Preserve order while removing duplicates.
        reasons = list(dict.fromkeys(reasons))
        return AnomalyAssessment(
            model_id=prediction.model_id,
            model_version=prediction.model_version,
            artifact_hash=prediction.artifact_hash,
            label=prediction.label,
            confidence=prediction.confidence,
            anomaly_score=prediction.anomaly_score,
            review_threshold=self.review_threshold,
            is_out_of_distribution=bool(
                prediction.ood.get("is_out_of_distribution", False)
            ),
            review_recommended=bool(reasons),
            review_reasons=tuple(reasons),
            signals={
                "max_probability": prediction.ood.get("max_probability"),
                "entropy": prediction.ood.get("entropy"),
                "energy": prediction.ood.get("energy"),
                "flags": flags,
                "thresholds_available": prediction.ood.get("thresholds_available"),
            },
            uncertainty=prediction.uncertainty,
            probabilities=prediction.probabilities,
        )

    def score(self, text: str) -> AnomalyAssessment:
        return self._assessment(self.predictor.predict(text))

    def score_batch(self, texts: Sequence[str]) -> list[AnomalyAssessment]:
        return [
            self._assessment(prediction)
            for prediction in self.predictor.predict_batch(texts)
        ]

    @staticmethod
    def advisory_boundary() -> dict[str, Any]:
        return {
            "advisory_only": True,
            "authorization_effect": "none",
            "allowed_uses": (
                "Review triage",
                "Distribution-shift monitoring",
                "Uncertainty reporting",
            ),
            "prohibited_uses": (
                "Autonomous blocking or quarantine",
                "Replacing gateway authorization",
                "Treating an OOD flag as proof of malicious intent",
            ),
        }
