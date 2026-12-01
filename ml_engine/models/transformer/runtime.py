"""Advisory inference runtime for a saved transformer artifact."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.artifacts import (
    LoadedTransformerArtifact,
    load_transformer_artifact,
)
from ml_engine.models.transformer.calibration import softmax
from ml_engine.models.transformer.dependencies import resolve_device
from ml_engine.models.transformer.uncertainty import (
    UncertaintySignals,
    anomaly_score,
    mc_dropout_signals,
    summarize_probabilities,
)


class RuntimeError(ValueError):
    """The runtime cannot score the supplied input."""


class Prediction(BaseModel):
    """One advisory classification result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    artifact_hash: str
    label: str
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


class TransformerPredictor:
    """Calibrated, uncertainty-aware batch inference.

    This class has no method that grants, denies or changes permissions. Every
    result carries ``advisory=True`` and ``authorization_effect="none"``.
    """

    def __init__(
        self,
        loaded: LoadedTransformerArtifact,
        *,
        batch_size: int = 16,
        mc_samples: int = 0,
        max_batch_size: int = 1_024,
    ) -> None:
        if batch_size < 1:
            raise RuntimeError("batch_size must be at least one")
        if mc_samples < 0:
            raise RuntimeError("mc_samples must be non-negative")
        if max_batch_size < 1:
            raise RuntimeError("max_batch_size must be at least one")
        self.loaded = loaded
        self.batch_size = batch_size
        self.mc_samples = mc_samples
        self.max_batch_size = max_batch_size

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        device: str = "auto",
        batch_size: int = 16,
        mc_samples: int = 0,
        max_batch_size: int = 1_024,
    ) -> TransformerPredictor:
        resolved = resolve_device(device)
        loaded = load_transformer_artifact(directory, device=resolved)
        return cls(
            loaded,
            batch_size=batch_size,
            mc_samples=mc_samples,
            max_batch_size=max_batch_size,
        )

    @property
    def classes(self) -> tuple[str, ...]:
        return self.loaded.classes

    @property
    def model_id(self) -> str:
        return self.loaded.manifest.model_id

    @property
    def model_version(self) -> str:
        return self.loaded.manifest.model_version

    def info(self) -> dict[str, Any]:
        manifest = self.loaded.manifest
        return {
            "model_id": manifest.model_id,
            "model_version": manifest.model_version,
            "base_model_id": manifest.base_model_id,
            "base_model_revision": manifest.base_model_revision,
            "artifact_hash": manifest.artifact_hash,
            "classes": list(self.classes),
            "device": self.loaded.device,
            "advisory": True,
            "authorization_effect": "none",
            "tuning_mode": manifest.tuning_mode,
            "validation_metrics": manifest.validation_metrics,
            "calibration": manifest.calibration,
            "ood": manifest.ood,
            "injection_threshold": manifest.injection_threshold,
            "injection_threshold_source": manifest.injection_threshold_source,
        }

    def predict_batch(self, texts: Sequence[str]) -> list[Prediction]:
        if not isinstance(texts, Sequence) or isinstance(texts, (str, bytes)):
            raise RuntimeError("texts must be a sequence of strings")
        if len(texts) > self.max_batch_size:
            raise RuntimeError(
                f"batch contains {len(texts)} inputs; maximum is {self.max_batch_size}"
            )
        if not texts:
            return []
        logits = self.loaded.predict_logits(texts, batch_size=self.batch_size)
        probabilities = self.loaded.calibration.apply(logits)
        mc_logits: list[np.ndarray] | None = None
        if self.mc_samples > 0:
            mc_logits = self.loaded.predict_logits_mc_dropout(
                texts,
                batch_size=self.batch_size,
                samples=self.mc_samples,
            )
        results: list[Prediction] = []
        for index, row in enumerate(probabilities):
            if mc_logits is not None:
                samples = np.stack(
                    [
                        softmax(
                            (sample[index] / self.loaded.calibration.temperature)[
                                None, :
                            ]
                        )[0]
                        for sample in mc_logits
                    ],
                    axis=0,
                )
                uncertainty = mc_dropout_signals(samples)
            else:
                uncertainty = summarize_probabilities(row)
            ood = self.loaded.ood.score(logits[index])
            score = anomaly_score(ood, uncertainty)
            predicted_index = int(np.argmax(row))
            results.append(
                Prediction(
                    model_id=self.model_id,
                    model_version=self.model_version,
                    artifact_hash=self.loaded.artifact_hash,
                    label=self.classes[predicted_index],
                    confidence=float(row[predicted_index]),
                    probabilities={
                        label: float(probability)
                        for label, probability in zip(
                            self.classes, row, strict=True
                        )
                    },
                    uncertainty=uncertainty.model_dump(mode="json"),
                    ood=ood,
                    anomaly_score=score,
                    requires_review=bool(
                        ood.get("is_out_of_distribution")
                        or uncertainty.confidence_tier == "low"
                    ),
                )
            )
        return results

    def predict(self, text: str) -> Prediction:
        return self.predict_batch([text])[0]


def uncertainty_for_logits(
    logits: np.ndarray,
    calibration_temperature: float,
) -> list[UncertaintySignals]:
    """Convenience helper for tests and calibration diagnostics."""
    probabilities = softmax(np.asarray(logits, dtype=np.float64) / calibration_temperature)
    return [summarize_probabilities(row) for row in probabilities]
