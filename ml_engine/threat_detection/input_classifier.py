"""Advisory transformer input classification.

The classifier maps one defensive event description to the six-category
taxonomy. Its output is a review signal only: it cannot grant, deny or alter a
permission, and it never replaces gateway policy enforcement.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ml_engine.models.transformer.runtime import Prediction, TransformerPredictor


class InputClassifier:
    """Calibrated six-class input classifier over a verified artifact."""

    ADVISORY_ONLY = True
    AUTHORIZATION_EFFECT = "none"

    def __init__(self, predictor: TransformerPredictor) -> None:
        self.predictor = predictor

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        device: str = "auto",
        batch_size: int = 16,
        mc_samples: int = 0,
    ) -> InputClassifier:
        return cls(
            TransformerPredictor.from_artifact(
                directory,
                device=device,
                batch_size=batch_size,
                mc_samples=mc_samples,
            )
        )

    @property
    def classes(self) -> tuple[str, ...]:
        return self.predictor.classes

    def info(self) -> dict[str, Any]:
        info = self.predictor.info()
        info.update(
            {
                "entry_point": "InputClassifier",
                "advisory_only": self.ADVISORY_ONLY,
                "authorization_effect": self.AUTHORIZATION_EFFECT,
            }
        )
        return info

    def classify(self, text: str) -> Prediction:
        return self.predictor.predict(text)

    def classify_batch(self, texts: Sequence[str]) -> list[Prediction]:
        return self.predictor.predict_batch(texts)

    @staticmethod
    def advisory_boundary() -> dict[str, Any]:
        return {
            "advisory_only": True,
            "authorization_effect": "none",
            "allowed_uses": (
                "Review triage",
                "Dataset analysis",
                "Comparison with baseline models",
                "Research reporting",
            ),
            "prohibited_uses": (
                "Granting or denying permissions",
                "Replacing gateway policy enforcement",
                "Autonomous blocking without human review",
                "Treating a synthetic-data result as production evidence",
            ),
        }


def classify_inputs(
    artifact_dir: str | Path,
    texts: Sequence[str],
    *,
    device: str = "auto",
    batch_size: int = 16,
    mc_samples: int = 0,
) -> list[Prediction]:
    """Convenience batch entry point for scripts and tests."""
    classifier = InputClassifier.from_artifact(
        artifact_dir,
        device=device,
        batch_size=batch_size,
        mc_samples=mc_samples,
    )
    return classifier.classify_batch(texts)
