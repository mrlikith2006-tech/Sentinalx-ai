"""Measured classification metrics and paired record-level resampling.

The functions in this module are deliberately explicit about missing data.
They return ``None`` when a metric is undefined instead of inventing a value.
The probabilistic path reuses the committed baseline metric implementation so
the research-evaluation report and the baseline report cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from ml_engine.models.baseline.metrics import (
    classification_metrics as _baseline_classification_metrics,
)


def _objects(values: Sequence[Any]) -> np.ndarray:
    return np.asarray(values, dtype=object)


def resolve_labels(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> tuple[str, ...]:
    """Return a stable label order, rejecting empty inputs."""
    if labels is not None:
        resolved = tuple(str(label) for label in labels)
    else:
        resolved = tuple(sorted({str(value) for value in y_true} | {str(value) for value in y_pred}))
    if not resolved:
        raise ValueError("at least one label is required")
    if len(set(resolved)) != len(resolved):
        raise ValueError("labels must be unique")
    return resolved


def accuracy(y_true: Sequence[str], y_pred: Sequence[str]) -> float:
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    if len(truth) != len(predicted):
        raise ValueError("y_true and y_pred must have equal length")
    if len(truth) == 0:
        return 0.0
    return float(np.mean(truth == predicted))


def macro_f1(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> float:
    """Macro-F1 over the supplied labels, with zero for absent predictions."""
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    if len(truth) != len(predicted):
        raise ValueError("y_true and y_pred must have equal length")
    scores: list[float] = []
    for label in labels:
        true_positive = float(np.sum((truth == label) & (predicted == label)))
        false_positive = float(np.sum((truth != label) & (predicted == label)))
        false_negative = float(np.sum((truth == label) & (predicted != label)))
        denominator = 2.0 * true_positive + false_positive + false_negative
        scores.append(0.0 if denominator == 0.0 else 2.0 * true_positive / denominator)
    return float(np.mean(scores)) if scores else 0.0


def macro_precision(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> float:
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    scores: list[float] = []
    for label in labels:
        true_positive = float(np.sum((truth == label) & (predicted == label)))
        false_positive = float(np.sum((truth != label) & (predicted == label)))
        denominator = true_positive + false_positive
        scores.append(0.0 if denominator == 0.0 else true_positive / denominator)
    return float(np.mean(scores)) if scores else 0.0


def macro_recall(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> float:
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    scores: list[float] = []
    for label in labels:
        true_positive = float(np.sum((truth == label) & (predicted == label)))
        false_negative = float(np.sum((truth == label) & (predicted != label)))
        denominator = true_positive + false_negative
        scores.append(0.0 if denominator == 0.0 else true_positive / denominator)
    return float(np.mean(scores)) if scores else 0.0


def weighted_f1(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> float:
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    if len(truth) == 0:
        return 0.0
    total = 0.0
    for label in labels:
        support = float(np.sum(truth == label))
        if support == 0.0:
            continue
        true_positive = float(np.sum((truth == label) & (predicted == label)))
        false_positive = float(np.sum((truth != label) & (predicted == label)))
        false_negative = float(np.sum((truth == label) & (predicted != label)))
        denominator = 2.0 * true_positive + false_positive + false_negative
        f1 = 0.0 if denominator == 0.0 else 2.0 * true_positive / denominator
        total += support * f1
    return total / len(truth)


def _per_class(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    labels: Sequence[str],
) -> dict[str, dict[str, Any]]:
    total = len(y_true)
    result: dict[str, dict[str, Any]] = {}
    for label in labels:
        true_positive = int(np.sum((y_true == label) & (y_pred == label)))
        false_positive = int(np.sum((y_true != label) & (y_pred == label)))
        false_negative = int(np.sum((y_true == label) & (y_pred != label)))
        true_negative = total - true_positive - false_positive - false_negative
        support = true_positive + false_negative
        predicted = true_positive + false_positive
        result[label] = {
            "support": support,
            "predicted": predicted,
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": true_negative,
            "precision": (
                true_positive / predicted if predicted else 0.0
            ),
            "recall": true_positive / support if support else 0.0,
            "f1": (
                2.0 * true_positive / (2.0 * true_positive + false_positive + false_negative)
                if 2.0 * true_positive + false_positive + false_negative
                else 0.0
            ),
            "fpr": (
                false_positive / (false_positive + true_negative)
                if false_positive + true_negative
                else None
            ),
            "fnr": false_negative / support if support else None,
        }
    return result


def _distribution(values: np.ndarray, labels: Sequence[str]) -> dict[str, int]:
    return {label: int(np.sum(values == label)) for label in labels}


def categorical_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Metrics for categorical predictions without probability scores."""
    resolved = resolve_labels(y_true, y_pred, labels)
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    if len(truth) != len(predicted):
        raise ValueError("y_true and y_pred must have equal length")
    if len(truth) == 0:
        raise ValueError("metrics require at least one record")
    per_class = _per_class(truth, predicted, resolved)
    fpr_values = [
        value["fpr"] for value in per_class.values() if value["fpr"] is not None
    ]
    fnr_values = [
        value["fnr"] for value in per_class.values() if value["fnr"] is not None
    ]
    unknown_mask = predicted == "UNKNOWN"
    known_mask = ~unknown_mask
    selective_accuracy: float | None = None
    selective_macro_f1: float | None = None
    if bool(np.any(known_mask)):
        selective_accuracy = accuracy(truth[known_mask], predicted[known_mask])
        selective_macro_f1 = macro_f1(truth[known_mask], predicted[known_mask], resolved)
    high_risk_support = int(np.sum(truth == "HIGH_RISK"))
    high_risk_recall: float | None = None
    false_benign = 0
    if high_risk_support:
        high_risk_recall = float(
            np.sum((truth == "HIGH_RISK") & (predicted == "HIGH_RISK"))
        ) / high_risk_support
        false_benign = int(np.sum((truth == "HIGH_RISK") & (predicted == "BENIGN")))
    return {
        "n_samples": len(truth),
        "labels": list(resolved),
        "accuracy": accuracy(truth, predicted),
        "precision_macro": macro_precision(truth, predicted, resolved),
        "recall_macro": macro_recall(truth, predicted, resolved),
        "f1_macro": macro_f1(truth, predicted, resolved),
        "f1_weighted": weighted_f1(truth, predicted, resolved),
        "false_positive_rate_macro": (
            float(np.mean(fpr_values)) if fpr_values else None
        ),
        "false_negative_rate_macro": (
            float(np.mean(fnr_values)) if fnr_values else None
        ),
        "unknown_rate": float(np.mean(unknown_mask)),
        "prediction_coverage": float(np.mean(known_mask)),
        "selective_accuracy": selective_accuracy,
        "selective_macro_f1": selective_macro_f1,
        "false_benign_on_high_risk": false_benign,
        "high_risk_recall": high_risk_recall,
        "high_risk_support": high_risk_support,
        "predicted_distribution": _distribution(predicted, resolved),
        "true_distribution": _distribution(truth, resolved),
        "per_class": per_class,
    }


def probabilistic_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    probabilities: np.ndarray,
    classes: Sequence[str],
    *,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Flatten the committed baseline metric report into research fields."""
    report = _baseline_classification_metrics(
        y_true,
        y_pred,
        np.asarray(probabilities, dtype=np.float64),
        classes,
        calibration_bins=calibration_bins,
    )
    calibration = report["calibration"]
    return {
        "n_samples": report["n_samples"],
        "labels": list(report["classes"]),
        "accuracy": report["accuracy"],
        "precision_macro": report["precision_macro"],
        "recall_macro": report["recall_macro"],
        "f1_macro": report["f1_macro"],
        "f1_weighted": report["f1_weighted"],
        "false_positive_rate_macro": report["false_positive_rate_macro"],
        "false_negative_rate_macro": report["false_negative_rate_macro"],
        "false_positive_rate_micro": report["false_positive_rate_micro"],
        "false_negative_rate_micro": report["false_negative_rate_micro"],
        "pr_auc_macro": report["pr_auc_macro"],
        "roc_auc_macro": report["roc_auc_macro"],
        "log_loss": report["log_loss"],
        "brier_score_multiclass": report["brier_score_multiclass"],
        "ece_top_label": calibration.get("ece"),
        "ece_classwise_macro": calibration.get("ece_classwise_macro"),
        "details": {
            "per_class": report["per_class"],
            "confusion_matrix": report["confusion_matrix"],
            "calibration": calibration,
            "warnings": report["warnings"],
        },
    }


def bootstrap_interval(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
    *,
    statistic: Callable[[Sequence[str], Sequence[str], Sequence[str]], float] = macro_f1,
    n_boot: int = 2_000,
    seed: int = 0,
) -> dict[str, Any]:
    """Percentile bootstrap interval over records for a classification metric."""
    truth = _objects(y_true)
    predicted = _objects(y_pred)
    if len(truth) != len(predicted):
        raise ValueError("y_true and y_pred must have equal length")
    if len(truth) == 0:
        raise ValueError("bootstrap requires at least one record")
    if n_boot < 1:
        raise ValueError("n_boot must be positive")
    rng = np.random.default_rng(seed)
    values = np.empty(n_boot, dtype=np.float64)
    for index in range(n_boot):
        sample = rng.integers(0, len(truth), len(truth))
        values[index] = statistic(truth[sample], predicted[sample], labels)
    return {
        "value": statistic(truth, predicted, labels),
        "ci_low": float(np.percentile(values, 2.5)),
        "ci_high": float(np.percentile(values, 97.5)),
        "n_boot": n_boot,
        "n_samples": len(truth),
    }


def paired_bootstrap_difference(
    y_true: Sequence[str],
    pred_a: Sequence[str],
    pred_b: Sequence[str],
    labels: Sequence[str],
    *,
    metric: Callable[[Sequence[str], Sequence[str], Sequence[str]], float] = macro_f1,
    n_boot: int = 2_000,
    seed: int = 0,
) -> dict[str, Any]:
    """Paired record bootstrap for the difference ``metric(a) - metric(b)``."""
    truth = _objects(y_true)
    a_values = _objects(pred_a)
    b_values = _objects(pred_b)
    if not (len(truth) == len(a_values) == len(b_values)):
        raise ValueError("y_true and both prediction vectors must have equal length")
    if len(truth) == 0:
        raise ValueError("bootstrap requires at least one record")
    if n_boot < 1:
        raise ValueError("n_boot must be positive")
    observed = metric(truth, a_values, labels) - metric(truth, b_values, labels)
    rng = np.random.default_rng(seed)
    differences = np.empty(n_boot, dtype=np.float64)
    for index in range(n_boot):
        sample = rng.integers(0, len(truth), len(truth))
        differences[index] = metric(
            truth[sample], a_values[sample], labels
        ) - metric(truth[sample], b_values[sample], labels)
    lower = float(np.mean(differences <= 0.0))
    upper = float(np.mean(differences >= 0.0))
    p_value = min(1.0, 2.0 * min(lower, upper))
    wins = int(np.sum((a_values == truth) & (b_values != truth)))
    losses = int(np.sum((a_values != truth) & (b_values == truth)))
    ties = int(len(truth) - wins - losses)
    return {
        "difference": float(observed),
        "ci_low": float(np.percentile(differences, 2.5)),
        "ci_high": float(np.percentile(differences, 97.5)),
        "p_value": float(p_value),
        "n_boot": n_boot,
        "n_samples": len(truth),
        "wins": wins,
        "losses": losses,
        "ties": ties,
    }
