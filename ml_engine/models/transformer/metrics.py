"""Numpy-only multiclass metrics for transformer evaluation.

The baseline metrics module depends on scikit-learn. This module avoids that
dependency so transformer configuration, artifact verification and metric
tests remain usable when the native scikit-learn extension is unavailable.
The returned keys intentionally mirror the baseline report where practical.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np


class MetricsError(ValueError):
    """Inputs cannot be scored with the requested metric."""


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    result = float(value)
    return result if np.isfinite(result) else None


def _as_class_indices(
    labels: Sequence[str], classes: Sequence[str]
) -> np.ndarray:
    mapping = {label: index for index, label in enumerate(classes)}
    try:
        return np.asarray([mapping[label] for label in labels], dtype=np.int64)
    except KeyError as exc:
        raise MetricsError(f"label {exc.args[0]!r} is not in classes") from exc


def confusion_matrix(
    labels: Sequence[str],
    predictions: Sequence[str],
    classes: Sequence[str],
) -> np.ndarray:
    if len(labels) != len(predictions):
        raise MetricsError("labels and predictions must have equal length")
    y_true = _as_class_indices(labels, classes)
    y_pred = _as_class_indices(predictions, classes)
    matrix = np.zeros((len(classes), len(classes)), dtype=np.int64)
    for truth, predicted in zip(y_true, y_pred, strict=True):
        matrix[truth, predicted] += 1
    return matrix


def expected_calibration_error(
    confidences: Sequence[float],
    correct: Sequence[bool],
    *,
    bins: int = 10,
) -> dict[str, Any]:
    """Top-label ECE and reliability curve, matching the baseline definition."""
    if len(confidences) != len(correct):
        raise MetricsError("confidences and correctness must have equal length")
    if bins < 2:
        raise MetricsError("bins must be at least two")
    if not confidences:
        return {
            "ece": None,
            "mce": None,
            "bins": bins,
            "curve": [],
            "n_samples": 0,
        }
    confidence_array = np.asarray(confidences, dtype=np.float64)
    correct_array = np.asarray(correct, dtype=bool)
    if np.any(~np.isfinite(confidence_array)):
        raise MetricsError("confidences must be finite")
    edges = np.linspace(0.0, 1.0, bins + 1)
    bucket = np.clip(
        np.digitize(confidence_array, edges[1:-1], right=True), 0, bins - 1
    )
    ece = 0.0
    mce = 0.0
    curve: list[dict[str, Any]] = []
    for index in range(bins):
        mask = bucket == index
        count = int(mask.sum())
        if count == 0:
            curve.append(
                {
                    "lower": float(edges[index]),
                    "upper": float(edges[index + 1]),
                    "count": 0,
                    "mean_confidence": None,
                    "accuracy": None,
                }
            )
            continue
        mean_confidence = float(confidence_array[mask].mean())
        accuracy = float(correct_array[mask].mean())
        gap = abs(accuracy - mean_confidence)
        ece += (count / len(confidence_array)) * gap
        mce = max(mce, gap)
        curve.append(
            {
                "lower": float(edges[index]),
                "upper": float(edges[index + 1]),
                "count": count,
                "mean_confidence": mean_confidence,
                "accuracy": accuracy,
            }
        )
    return {
        "ece": float(ece),
        "mce": float(mce),
        "bins": bins,
        "curve": curve,
        "n_samples": len(confidence_array),
    }


def classwise_calibration_error(
    probabilities: np.ndarray,
    labels: Sequence[str],
    classes: Sequence[str],
    *,
    bins: int = 10,
) -> dict[str, Any]:
    y_true = np.asarray(labels, dtype=object)
    values: list[float] = []
    per_class: dict[str, float | None] = {}
    for index, label in enumerate(classes):
        binary = (y_true == label).astype(int)
        if len(np.unique(binary)) < 2:
            per_class[label] = None
            continue
        report = expected_calibration_error(
            probabilities[:, index].tolist(), binary.tolist(), bins=bins
        )
        value = report["ece"]
        per_class[label] = value
        if value is not None:
            values.append(float(value))
    return {
        "ece_classwise_macro": float(np.mean(values)) if values else None,
        "per_class": per_class,
    }


def _binary_roc_auc(binary: np.ndarray, scores: np.ndarray) -> float | None:
    positive = binary == 1
    n_positive = int(positive.sum())
    n_negative = int(len(binary) - n_positive)
    if n_positive == 0 or n_negative == 0:
        return None
    order = np.argsort(scores, kind="mergesort")
    ranks = np.empty(len(scores), dtype=np.float64)
    ranks[order] = np.arange(1, len(scores) + 1, dtype=np.float64)
    unique, inverse, counts = np.unique(
        scores, return_inverse=True, return_counts=True
    )
    rank_sums = np.bincount(inverse, weights=ranks, minlength=len(unique))
    average_ranks = rank_sums / counts
    ranks = average_ranks[inverse]
    auc = (
        ranks[positive].sum() - n_positive * (n_positive + 1) / 2.0
    ) / (n_positive * n_negative)
    return float(auc)


def _binary_average_precision(binary: np.ndarray, scores: np.ndarray) -> float | None:
    positive = binary == 1
    positives = int(positive.sum())
    if positives == 0:
        return None
    order = np.argsort(-scores, kind="mergesort")
    ordered = positive[order]
    true_positives = np.cumsum(ordered)
    false_positives = np.cumsum(~ordered)
    precision = true_positives / np.maximum(true_positives + false_positives, 1)
    recall = true_positives / positives
    previous_recall = 0.0
    average_precision = 0.0
    for current_precision, current_recall in zip(
        precision, recall, strict=True
    ):
        average_precision += (current_recall - previous_recall) * current_precision
        previous_recall = current_recall
    return float(average_precision)


def classification_metrics(
    labels: Sequence[str],
    predictions: Sequence[str],
    probabilities: np.ndarray,
    classes: Sequence[str],
    *,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Compute measured multiclass metrics without rounding."""
    class_list = list(classes)
    if len(labels) != len(predictions):
        raise MetricsError("labels and predictions must have equal length")
    probability_array = np.asarray(probabilities, dtype=np.float64)
    if probability_array.shape != (len(labels), len(class_list)):
        raise MetricsError(
            f"probability shape {probability_array.shape} does not match "
            f"({len(labels)}, {len(class_list)})"
        )
    if not np.all(np.isfinite(probability_array)):
        raise MetricsError("probabilities must be finite")
    if np.any(probability_array < -1e-9) or np.any(probability_array > 1 + 1e-9):
        raise MetricsError("probabilities must be in [0, 1]")
    if not np.allclose(probability_array.sum(axis=1), 1.0, atol=1e-6):
        raise MetricsError("probability rows must sum to one")
    probability_array = np.clip(probability_array, 0.0, 1.0)
    probability_array = probability_array / probability_array.sum(
        axis=1, keepdims=True
    )

    y_true = np.asarray(labels, dtype=object)
    y_pred = np.asarray(predictions, dtype=object)
    matrix = confusion_matrix(labels, predictions, class_list)
    total = int(matrix.sum())
    present = [label for label in class_list if label in set(labels)]
    missing = [label for label in class_list if label not in present]
    warnings: list[str] = []
    if missing:
        warnings.append("classes absent from ground truth: " + ", ".join(missing))

    accuracy = float(np.mean(y_true == y_pred)) if total else 0.0
    per_class: dict[str, dict[str, Any]] = {}
    fpr_values: list[float] = []
    fnr_values: list[float] = []
    total_tp = total_fp = total_fn = total_tn = 0
    for index, label in enumerate(class_list):
        true_positive = int(matrix[index, index])
        false_negative = int(matrix[index, :].sum()) - true_positive
        false_positive = int(matrix[:, index].sum()) - true_positive
        true_negative = total - true_positive - false_negative - false_positive
        fpr = (
            false_positive / (false_positive + true_negative)
            if false_positive + true_negative
            else None
        )
        fnr = (
            false_negative / (false_negative + true_positive)
            if false_negative + true_positive
            else None
        )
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
        if fpr is not None:
            fpr_values.append(fpr)
        if fnr is not None:
            fnr_values.append(fnr)
        total_tp += true_positive
        total_fp += false_positive
        total_fn += false_negative
        total_tn += true_negative
        per_class[label] = {
            "support": int(matrix[index, :].sum()),
            "predicted": int(matrix[:, index].sum()),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": true_negative,
            "precision": float(precision),
            "recall": float(recall),
            "f1": float(f1),
            "fpr": _safe_float(fpr),
            "fnr": _safe_float(fnr),
        }

    supports = np.asarray(
        [per_class[label]["support"] for label in class_list], dtype=np.float64
    )
    precision_values = np.asarray(
        [per_class[label]["precision"] for label in class_list], dtype=np.float64
    )
    recall_values = np.asarray(
        [per_class[label]["recall"] for label in class_list], dtype=np.float64
    )
    f1_values = np.asarray(
        [per_class[label]["f1"] for label in class_list], dtype=np.float64
    )
    weight_sum = float(supports.sum())
    weighted = (
        np.average(precision_values, weights=supports)
        if weight_sum
        else 0.0
    )
    weighted_recall = (
        np.average(recall_values, weights=supports) if weight_sum else 0.0
    )
    weighted_f1 = np.average(f1_values, weights=supports) if weight_sum else 0.0

    pr_values: list[float] = []
    roc_values: list[float] = []
    for index, label in enumerate(class_list):
        binary = (y_true == label).astype(int)
        if len(np.unique(binary)) < 2:
            per_class[label]["pr_auc"] = None
            per_class[label]["roc_auc"] = None
            continue
        pr_value = _binary_average_precision(binary, probability_array[:, index])
        roc_value = _binary_roc_auc(binary, probability_array[:, index])
        per_class[label]["pr_auc"] = pr_value
        per_class[label]["roc_auc"] = roc_value
        if pr_value is not None:
            pr_values.append(pr_value)
        if roc_value is not None:
            roc_values.append(roc_value)
    if missing:
        warnings.append(
            "PR-AUC/ROC-AUC are averaged over classes present with both outcomes"
        )

    top_confidence = np.max(probability_array, axis=1)
    top_correct = y_pred == y_true
    calibration = expected_calibration_error(
        top_confidence.tolist(), top_correct.tolist(), bins=calibration_bins
    )
    classwise = classwise_calibration_error(
        probability_array, labels, class_list, bins=calibration_bins
    )
    one_hot = np.eye(len(class_list), dtype=np.float64)[
        _as_class_indices(labels, class_list)
    ]
    brier = float(np.mean(np.sum((probability_array - one_hot) ** 2, axis=1)))
    clipped = np.clip(probability_array, 1e-12, 1.0)
    log_loss_value = float(
        -np.mean(np.log(clipped[np.arange(len(labels)), _as_class_indices(labels, class_list)]))
    )

    return {
        "n_samples": int(total),
        "classes": class_list,
        "labels_present": present,
        "labels_missing": missing,
        "accuracy": accuracy,
        "precision_macro": float(precision_values.mean()) if len(class_list) else 0.0,
        "recall_macro": float(recall_values.mean()) if len(class_list) else 0.0,
        "f1_macro": float(f1_values.mean()) if len(class_list) else 0.0,
        "precision_weighted": float(weighted),
        "recall_weighted": float(weighted_recall),
        "f1_weighted": float(weighted_f1),
        "false_positive_rate_macro": (
            float(np.mean(fpr_values)) if fpr_values else None
        ),
        "false_negative_rate_macro": (
            float(np.mean(fnr_values)) if fnr_values else None
        ),
        "false_positive_rate_micro": (
            total_fp / (total_fp + total_tn) if total_fp + total_tn else None
        ),
        "false_negative_rate_micro": (
            total_fn / (total_fn + total_tp) if total_fn + total_tp else None
        ),
        "pr_auc_macro": float(np.mean(pr_values)) if pr_values else None,
        "roc_auc_macro": float(np.mean(roc_values)) if roc_values else None,
        "log_loss": log_loss_value,
        "brier_score_multiclass": brier,
        "calibration": {
            **calibration,
            **classwise,
        },
        "per_class": per_class,
        "confusion_matrix": {
            "labels": class_list,
            "matrix": matrix.tolist(),
        },
        "warnings": warnings,
    }


def metric_subset(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    """Select the comparison fields used in summary reports."""
    if metrics is None:
        return None
    keys = (
        "accuracy",
        "precision_macro",
        "recall_macro",
        "f1_macro",
        "f1_weighted",
        "false_positive_rate_macro",
        "false_negative_rate_macro",
        "false_positive_rate_micro",
        "false_negative_rate_micro",
        "pr_auc_macro",
        "roc_auc_macro",
        "log_loss",
        "brier_score_multiclass",
    )
    subset = {key: metrics.get(key) for key in keys}
    subset["calibration_ece_top_label"] = metrics.get("calibration", {}).get("ece")
    subset["calibration_ece_classwise_macro"] = metrics.get("calibration", {}).get(
        "ece_classwise_macro"
    )
    subset["n_samples"] = metrics.get("n_samples")
    subset["labels_missing"] = metrics.get("labels_missing")
    return subset
