"""Advisory-only runtime, review thresholds and anomaly entry points."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from ml_engine.models.transformer.calibration import TemperatureCalibration
from ml_engine.models.transformer.runtime import TransformerPredictor
from ml_engine.models.transformer.uncertainty import OODThresholds
from ml_engine.threat_detection.anomaly_detector import AnomalyDetector
from ml_engine.threat_detection.input_classifier import InputClassifier
from ml_engine.threat_detection.prompt_injection_detector import (
    PromptInjectionDetector,
    ThresholdError,
)

CLASSES = (
    "BEHAVIORAL_ANOMALY",
    "BENIGN",
    "POLICY_VIOLATION",
    "PRIVACY_RISK",
    "SUSPICIOUS_INPUT",
    "UNKNOWN",
)


class FakeLoadedArtifact:
    """Duck-typed stand-in so runtime tests need no PyTorch download."""

    classes = CLASSES
    device = "cpu"
    artifact_hash = "sha256:" + "a" * 64
    calibration = TemperatureCalibration(temperature=1.0, status="identity")
    ood = OODThresholds(
        quantile=0.95,
        n_samples=12,
        temperature=1.0,
        max_probability_min=0.3,
        entropy_max=1.7,
        energy_max=100.0,
        status="fitted",
    )
    manifest = SimpleNamespace(
        model_id="fake-transformer",
        model_version="0.1.0",
        artifact_hash="sha256:" + "a" * 64,
        base_model_id="example/fake-transformer",
        base_model_revision="0" * 40,
        tuning_mode="partial",
        validation_metrics={"f1_macro": 0.42},
        calibration={"temperature": 1.0},
        ood={"status": "fitted"},
        injection_threshold=0.5,
        injection_threshold_source="test_fixture",
    )

    def __init__(self, logits: np.ndarray) -> None:
        self.logits = np.asarray(logits, dtype=np.float64)
        self.calls = 0

    def predict_logits(self, texts, *, batch_size: int = 16) -> np.ndarray:
        self.calls += 1
        return np.tile(self.logits, (len(texts), 1))

    def predict_logits_mc_dropout(
        self, texts, *, batch_size: int = 16, samples: int = 8
    ) -> list[np.ndarray]:
        return [
            np.tile(self.logits + index * 0.1, (len(texts), 1))
            for index in range(samples)
        ]


def test_predictions_are_always_advisory() -> None:
    loaded = FakeLoadedArtifact(
        np.asarray([0.0, 0.0, 0.0, 0.0, 6.0, 0.0])
    )
    predictor = TransformerPredictor(loaded, batch_size=4)
    prediction = predictor.predict("abstract defensive event description")
    assert prediction.label == "SUSPICIOUS_INPUT"
    assert prediction.confidence > 0.9
    assert prediction.advisory is True
    assert prediction.authorization_effect == "none"
    assert prediction.requires_review is False
    assert prediction.ood["is_out_of_distribution"] is False
    batch = predictor.predict_batch(["one", "two"])
    assert len(batch) == 2
    assert all(item.advisory for item in batch)
    assert predictor.predict_batch([]) == []


def test_ood_and_low_confidence_request_review() -> None:
    loaded = FakeLoadedArtifact(np.zeros(len(CLASSES)))
    predictor = TransformerPredictor(loaded)
    prediction = predictor.predict("an input unlike the validation corpus")
    assert prediction.ood["is_out_of_distribution"] is True
    assert prediction.requires_review is True
    assert prediction.uncertainty["confidence_tier"] == "low"
    assert 0.0 <= prediction.anomaly_score <= 1.0


def test_mc_dropout_path_is_optional_and_bounded() -> None:
    loaded = FakeLoadedArtifact(np.asarray([0.0, 0.0, 0.0, 0.0, 4.0, 0.0]))
    predictor = TransformerPredictor(loaded, mc_samples=3)
    prediction = predictor.predict("abstract event")
    assert prediction.uncertainty["mc_samples"] >= 1
    assert prediction.uncertainty["epistemic"] is not None


def test_batch_limit_is_enforced() -> None:
    loaded = FakeLoadedArtifact(np.zeros(len(CLASSES)))
    predictor = TransformerPredictor(loaded, max_batch_size=1)
    with pytest.raises(ValueError):
        predictor.predict_batch(["one", "two"])


def test_prompt_injection_detector_uses_validation_threshold() -> None:
    loaded = FakeLoadedArtifact(np.asarray([0.0, 0.0, 0.0, 0.0, 5.0, 0.0]))
    predictor = TransformerPredictor(loaded)
    detector = PromptInjectionDetector(
        predictor, threshold=0.6, threshold_source="unit-test"
    )
    assessment = detector.detect("abstract input")
    assert assessment.is_suspicious is True
    assert assessment.suspicious_probability > 0.9
    assert assessment.advisory is True
    assert assessment.authorization_effect == "none"
    boundary = detector.advisory_boundary()
    assert boundary["authorization_effect"] == "none"
    assert "Blocking or approving a request without human review" in boundary[
        "prohibited_uses"
    ]


def test_prompt_injection_detector_rejects_invalid_threshold() -> None:
    loaded = FakeLoadedArtifact(np.zeros(len(CLASSES)))
    predictor = TransformerPredictor(loaded)
    with pytest.raises(ThresholdError):
        PromptInjectionDetector(predictor, threshold=1.5)


def test_anomaly_detector_reports_reasons() -> None:
    loaded = FakeLoadedArtifact(np.zeros(len(CLASSES)))
    predictor = TransformerPredictor(loaded)
    detector = AnomalyDetector(predictor, review_threshold=0.5)
    assessment = detector.score("abstract input")
    assert assessment.review_recommended is True
    assert assessment.is_out_of_distribution is True
    assert "low_max_probability" in assessment.review_reasons
    assert assessment.advisory is True
    assert assessment.authorization_effect == "none"


def test_input_classifier_boundary_is_advisory() -> None:
    loaded = FakeLoadedArtifact(np.asarray([0.0, 5.0, 0.0, 0.0, 0.0, 0.0]))
    predictor = TransformerPredictor(loaded)
    classifier = InputClassifier(predictor)
    prediction = classifier.classify("routine abstract event")
    assert prediction.label == "BENIGN"
    info = classifier.info()
    assert info["entry_point"] == "InputClassifier"
    assert info["advisory_only"] is True
    assert info["authorization_effect"] == "none"
    boundary = classifier.advisory_boundary()
    assert boundary["advisory_only"] is True
    assert "Granting or denying permissions" in boundary["prohibited_uses"]
