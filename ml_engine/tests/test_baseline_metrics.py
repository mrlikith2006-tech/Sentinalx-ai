"""Measured classification and calibration metric tests."""
from __future__ import annotations

import numpy as np
import pytest

from ml_engine.models.baseline.metrics import (
    MetricsError,
    classification_metrics,
    classwise_calibration_error,
    expected_calibration_error,
)
from ml_engine.models.baseline.training import CalibrationMethod, fit_temperature


def test_expected_calibration_error_is_measured_from_bins() -> None:
    report = expected_calibration_error([0.9, 0.9], [True, True], bins=10)
    assert report["ece"] == pytest.approx(0.1)
    assert report["mce"] == pytest.approx(0.1)
    assert report["n_samples"] == 2
    report = expected_calibration_error([1.0, 1.0], [True, False], bins=10)
    assert report["ece"] == pytest.approx(0.5)
    assert report["mce"] == pytest.approx(0.5)
    empty = expected_calibration_error([], [], bins=10)
    assert empty["ece"] is None
    assert empty["mce"] is None
    assert empty["n_samples"] == 0
    with pytest.raises(MetricsError):
        expected_calibration_error([0.5], [], bins=10)


def test_classification_metrics_are_hand_computed() -> None:
    classes = ["a", "b", "c"]
    labels = ["a", "b", "c", "a"]
    predictions = ["a", "b", "c", "b"]
    probabilities = np.eye(3)[[0, 1, 2, 1]]
    metrics = classification_metrics(
        labels, predictions, probabilities, classes, calibration_bins=10
    )
    assert metrics["accuracy"] == pytest.approx(0.75)
    assert metrics["f1_macro"] == pytest.approx((2 / 3 + 2 / 3 + 1) / 3)
    assert metrics["false_positive_rate_macro"] == pytest.approx(1 / 9)
    assert metrics["false_negative_rate_macro"] == pytest.approx(1 / 6)
    assert metrics["pr_auc_macro"] == pytest.approx((0.75 + 0.5 + 1.0) / 3)
    assert metrics["roc_auc_macro"] == pytest.approx(
        (0.75 + (2.5 / 3) + 1.0) / 3
    )
    assert metrics["brier_score_multiclass"] == pytest.approx(0.5)
    assert metrics["confusion_matrix"]["matrix"] == [
        [1, 1, 0],
        [0, 1, 0],
        [0, 0, 1],
    ]
    per_class = metrics["per_class"]
    assert per_class["a"]["true_positive"] == 1
    assert per_class["a"]["false_negative"] == 1
    assert per_class["a"]["false_positive"] == 0
    assert per_class["b"]["false_positive"] == 1
    assert per_class["c"]["f1"] == pytest.approx(1.0)
    assert metrics["labels_missing"] == []


def test_classification_metrics_reject_invalid_probabilities() -> None:
    with pytest.raises(MetricsError):
        classification_metrics(
            ["a"], ["a"], np.asarray([[0.2, 0.2]]), ["a", "b"]
        )
    with pytest.raises(MetricsError):
        classification_metrics(
            ["a", "b"], ["a"], np.eye(2), ["a", "b"]
        )
    with pytest.raises(MetricsError):
        classification_metrics(
            ["a"], ["a"], np.asarray([[0.5, 0.5, 0.0]]), ["a", "b"]
        )


def test_classwise_calibration_reports_per_class() -> None:
    probabilities = np.asarray(
        [
            [0.7, 0.2, 0.1],
            [0.1, 0.8, 0.1],
            [0.2, 0.2, 0.6],
            [0.3, 0.3, 0.4],
        ]
    )
    report = classwise_calibration_error(
        probabilities, ["a", "b", "c", "a"], ["a", "b", "c"], bins=5
    )
    assert report["ece_classwise_macro"] is not None
    assert set(report["per_class"]) == {"a", "b", "c"}


def test_temperature_calibration_is_bounded_and_normalized() -> None:
    raw = np.asarray(
        [
            [0.99, 0.005, 0.005],
            [0.98, 0.01, 0.01],
            [0.97, 0.02, 0.01],
            [0.4, 0.3, 0.3],
            [0.35, 0.35, 0.3],
            [0.3, 0.35, 0.35],
        ]
    )
    labels = ["a", "a", "a", "b", "b", "c"]
    classes = ["a", "b", "c"]
    result = fit_temperature(raw, labels, classes, score_kind="probability")
    assert result.status in {"fitted", "not_needed"}
    assert result.temperature > 0.0
    calibrated = result.apply(raw)
    assert np.isfinite(calibrated).all()
    assert np.allclose(calibrated.sum(axis=1), 1.0)
    if result.status == "fitted":
        assert result.validation_log_loss_after is not None
        assert result.validation_log_loss_before is not None
        assert (
            result.validation_log_loss_after
            < result.validation_log_loss_before
        )
    disabled = fit_temperature(
        raw,
        labels,
        classes,
        score_kind="probability",
        method=CalibrationMethod.NONE,
    )
    assert disabled.status == "disabled"
    assert disabled.temperature == 1.0
    skipped = fit_temperature(
        raw[:1], labels[:1], classes, score_kind="probability"
    )
    assert skipped.status == "skipped_insufficient_validation_classes"
