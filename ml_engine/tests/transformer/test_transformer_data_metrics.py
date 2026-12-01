"""Exact split reuse, numpy metrics, calibration, uncertainty and OOD tests."""
from __future__ import annotations

import numpy as np
import pytest

from ml_engine.models.transformer.calibration import (
    CalibrationError,
    fit_temperature,
    negative_log_likelihood,
    softmax,
)
from ml_engine.models.transformer.data import (
    REFERENCE_LABELS,
    load_transformer_dataset,
)
from ml_engine.models.transformer.metrics import (
    MetricsError,
    classification_metrics,
    expected_calibration_error,
)
from ml_engine.models.transformer.uncertainty import (
    fit_ood_thresholds,
    mc_dropout_signals,
    summarize_probabilities,
)
from ml_engine.threat_detection.prompt_injection_detector import (
    ThresholdError,
    select_review_threshold,
)

EXPECTED_TEST_IDS = (
    "synth-behavioral_anomaly-004",
    "synth-behavioral_anomaly-005",
    "synth-benign-002",
    "synth-benign-003",
    "synth-policy_violation-002",
    "synth-policy_violation-003",
    "synth-privacy_risk-002",
    "synth-privacy_risk-003",
    "synth-suspicious_input-010",
    "synth-suspicious_input-011",
    "synth-unknown-004",
    "synth-unknown-005",
)

CLASSES = REFERENCE_LABELS


def test_dataset_reuses_the_frozen_baseline_split() -> None:
    dataset = load_transformer_dataset()
    dataset.assert_reference_split()
    assert len(dataset.train.records) == 48
    assert len(dataset.validation.records) == 12
    assert len(dataset.test.records) == 12
    assert dataset.test.record_ids == EXPECTED_TEST_IDS
    assert dataset.classes == CLASSES
    assert dataset.result.manifest.content_hash == (
        "sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f"
    )
    assert dataset.summary()["leakage_clean"] is True


def test_perfect_classification_metrics() -> None:
    labels = ["BENIGN", "PRIVACY_RISK", "UNKNOWN"]
    probabilities = np.eye(3, dtype=np.float64)
    metrics = classification_metrics(labels, labels, probabilities, labels)
    assert metrics["accuracy"] == 1.0
    assert metrics["f1_macro"] == 1.0
    assert metrics["log_loss"] < 1e-9
    assert metrics["calibration"]["ece"] == pytest.approx(0.0)
    assert metrics["pr_auc_macro"] == pytest.approx(1.0)
    assert metrics["roc_auc_macro"] == pytest.approx(1.0)


def test_metrics_reject_malformed_probabilities() -> None:
    with pytest.raises(MetricsError):
        classification_metrics(
            ["BENIGN"],
            ["BENIGN"],
            np.asarray([[0.4, 0.4]]),
            ["BENIGN", "UNKNOWN"],
        )
    with pytest.raises(MetricsError):
        classification_metrics(
            ["BENIGN"],
            ["BENIGN"],
            np.asarray([[1.5, -0.5]]),
            ["BENIGN", "UNKNOWN"],
        )


def test_expected_calibration_error_definition() -> None:
    report = expected_calibration_error(
        [0.9, 0.9, 0.1, 0.1], [True, True, False, False], bins=10
    )
    assert report["ece"] == pytest.approx(0.1)
    report = expected_calibration_error([], [], bins=10)
    assert report["ece"] is None
    assert report["n_samples"] == 0


def test_temperature_scaling_never_increases_validation_nll() -> None:
    logits = np.asarray(
        [
            [4.0, 0.0, 0.0],
            [0.0, 4.0, 0.0],
            [0.0, 0.0, 4.0],
            [3.0, 0.5, 0.0],
            [0.5, 3.0, 0.0],
            [0.0, 0.5, 3.0],
        ]
    )
    labels = ["BENIGN", "PRIVACY_RISK", "UNKNOWN", "BENIGN", "PRIVACY_RISK", "UNKNOWN"]
    classes = ["BENIGN", "PRIVACY_RISK", "UNKNOWN"]
    calibration = fit_temperature(logits, labels, classes)
    assert calibration.status in {"fitted", "identity"}
    before = negative_log_likelihood(logits, labels, classes)
    after = negative_log_likelihood(
        logits / calibration.temperature, labels, classes
    )
    assert after <= before + 1e-9
    probabilities = calibration.apply(logits)
    assert np.allclose(probabilities.sum(axis=1), 1.0)
    with pytest.raises(CalibrationError):
        softmax(np.zeros((2, 2, 2)))


def test_temperature_insufficient_data_keeps_identity() -> None:
    calibration = fit_temperature(
        np.zeros((1, 3)), ["BENIGN"], ["BENIGN", "PRIVACY_RISK", "UNKNOWN"]
    )
    assert calibration.temperature == 1.0
    assert calibration.status == "insufficient_data"


def test_uncertainty_signals_are_bounded() -> None:
    uniform = summarize_probabilities([1 / 6] * 6)
    assert uniform.normalized_entropy == pytest.approx(1.0)
    assert uniform.confidence_tier == "low"
    confident = summarize_probabilities([0.97, 0.01, 0.01, 0.005, 0.005, 0.0])
    assert confident.confidence_tier == "high"
    assert confident.margin > 0.9
    samples = [[0.8, 0.2], [0.7, 0.3], [0.75, 0.25]]
    mc = mc_dropout_signals(samples)
    assert mc.mc_samples == 3
    assert mc.epistemic is not None and mc.epistemic >= 0.0
    assert mc.aleatoric is not None and mc.aleatoric >= 0.0


def test_ood_thresholds_are_validation_quantiles() -> None:
    rng = np.random.default_rng(42)
    logits = rng.normal(size=(12, 6)) * 2.0
    thresholds = fit_ood_thresholds(logits, quantile=0.95)
    assert thresholds.status == "fitted"
    assert thresholds.n_samples == 12
    assert thresholds.max_probability_min is not None
    assert thresholds.entropy_max is not None
    assert thresholds.energy_max is not None
    in_distribution = thresholds.score(logits[0])
    assert in_distribution["thresholds_available"] is True
    extreme = thresholds.score(np.zeros(6))
    assert extreme["flags"]["low_max_probability"] is True
    assert extreme["is_out_of_distribution"] is True
    insufficient = fit_ood_thresholds(np.zeros((2, 6)))
    assert insufficient.status == "insufficient_data"
    assert insufficient.score(np.zeros(6))["is_out_of_distribution"] is False


def test_review_threshold_selection() -> None:
    probabilities = [0.9, 0.8, 0.2, 0.1, 0.7, 0.3]
    labels = [
        "SUSPICIOUS_INPUT",
        "SUSPICIOUS_INPUT",
        "BENIGN",
        "BENIGN",
        "SUSPICIOUS_INPUT",
        "BENIGN",
    ]
    result = select_review_threshold(probabilities, labels)
    assert result["status"] == "fitted"
    assert result["f1"] == pytest.approx(1.0)
    assert 0.5 <= result["threshold"] <= 0.7
    insufficient = select_review_threshold([0.9, 0.8], ["SUSPICIOUS_INPUT"] * 2)
    assert insufficient["status"] == "insufficient_data"
    with pytest.raises(ThresholdError):
        select_review_threshold([1.5], ["SUSPICIOUS_INPUT"])
