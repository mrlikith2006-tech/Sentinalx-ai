"""Measured classification, calibration, latency and memory metrics."""
from __future__ import annotations

import gc
import time
import tracemalloc
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_fscore_support,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.preprocessing import label_binarize

from ml_engine.models.baseline.training import ModelPredictor
from ml_engine.training.schema import ProcessedRecord


class MetricsError(ValueError):
    """Inputs cannot be scored with the requested metric."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    result = float(value)
    return result if np.isfinite(result) else None


def expected_calibration_error(
    confidences: Sequence[float],
    correct: Sequence[bool],
    *,
    bins: int = 10,
) -> dict[str, Any]:
    """Top-label expected calibration error and reliability-curve data."""
    if len(confidences) != len(correct):
        raise MetricsError("confidences and correctness must have equal length")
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
    edges = np.linspace(0.0, 1.0, bins + 1)
    bucket = np.clip(np.digitize(confidence_array, edges[1:-1], right=True), 0, bins - 1)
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
    """Mean one-vs-rest ECE across classes with both outcomes present."""
    y = np.asarray(labels, dtype=object)
    values: list[float] = []
    per_class: dict[str, float | None] = {}
    for index, label in enumerate(classes):
        binary = (y == label).astype(int)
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


def classification_metrics(
    labels: Sequence[str],
    predictions: Sequence[str],
    probabilities: np.ndarray,
    classes: Sequence[str],
    *,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Compute measured multiclass metrics without rounding."""
    y_true = np.asarray(labels, dtype=object)
    y_pred = np.asarray(predictions, dtype=object)
    class_list = list(classes)
    if len(y_true) != len(y_pred):
        raise MetricsError("labels and predictions must have equal length")
    if probabilities.shape != (len(y_true), len(class_list)):
        raise MetricsError(
            f"probability shape {probabilities.shape} does not match "
            f"({len(y_true)}, {len(class_list)})"
        )
    if not np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-8):
        raise MetricsError("probability rows must sum to one")
    present = [label for label in class_list if label in set(y_true.tolist())]
    missing = [label for label in class_list if label not in present]
    warnings: list[str] = []
    if missing:
        warnings.append("classes absent from ground truth: " + ", ".join(missing))

    accuracy = float(accuracy_score(y_true, y_pred))
    precision_macro = float(
        precision_score(y_true, y_pred, labels=class_list, average="macro", zero_division=0)
    )
    recall_macro = float(
        recall_score(y_true, y_pred, labels=class_list, average="macro", zero_division=0)
    )
    f1_macro = float(
        f1_score(y_true, y_pred, labels=class_list, average="macro", zero_division=0)
    )
    precision_weighted = float(
        precision_score(y_true, y_pred, labels=class_list, average="weighted", zero_division=0)
    )
    recall_weighted = float(
        recall_score(y_true, y_pred, labels=class_list, average="weighted", zero_division=0)
    )
    f1_weighted = float(
        f1_score(y_true, y_pred, labels=class_list, average="weighted", zero_division=0)
    )

    cm = confusion_matrix(y_true, y_pred, labels=class_list)
    total = int(cm.sum())
    per_class: dict[str, dict[str, Any]] = {}
    macro_fpr_values: list[float] = []
    macro_fnr_values: list[float] = []
    total_fp = 0
    total_tn = 0
    total_fn = 0
    total_tp = 0
    for index, label in enumerate(class_list):
        true_positive = int(cm[index, index])
        false_negative = int(cm[index, :].sum()) - true_positive
        false_positive = int(cm[:, index].sum()) - true_positive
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
        if fpr is not None:
            macro_fpr_values.append(fpr)
        if fnr is not None:
            macro_fnr_values.append(fnr)
        total_fp += false_positive
        total_tn += true_negative
        total_fn += false_negative
        total_tp += true_positive
        per_class[label] = {
            "support": int(cm[index, :].sum()),
            "predicted": int(cm[:, index].sum()),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": true_negative,
            "fpr": _safe_float(fpr),
            "fnr": _safe_float(fnr),
        }
    macro_fpr = float(np.mean(macro_fpr_values)) if macro_fpr_values else None
    macro_fnr = float(np.mean(macro_fnr_values)) if macro_fnr_values else None
    micro_fpr = total_fp / (total_fp + total_tn) if total_fp + total_tn else None
    micro_fnr = total_fn / (total_fn + total_tp) if total_fn + total_tp else None

    precision_per_class, recall_per_class, f1_per_class, support_per_class = (
        precision_recall_fscore_support(
            y_true, y_pred, labels=class_list, zero_division=0
        )
    )
    for index, label in enumerate(class_list):
        per_class[label].update(
            {
                "precision": float(precision_per_class[index]),
                "recall": float(recall_per_class[index]),
                "f1": float(f1_per_class[index]),
                "support_from_sklearn": int(support_per_class[index]),
            }
        )

    y_binary = label_binarize(y_true, classes=class_list)
    if len(class_list) == 2 and y_binary.shape[1] == 1:
        y_binary = np.hstack([1 - y_binary, y_binary])
    pr_auc_per_class: dict[str, float | None] = {}
    roc_auc_per_class: dict[str, float | None] = {}
    pr_values: list[float] = []
    roc_values: list[float] = []
    for index, label in enumerate(class_list):
        binary = y_binary[:, index]
        if len(np.unique(binary)) < 2:
            pr_auc_per_class[label] = None
            roc_auc_per_class[label] = None
            continue
        pr_value = float(
            average_precision_score(binary, probabilities[:, index])
        )
        roc_value = float(roc_auc_score(binary, probabilities[:, index]))
        pr_auc_per_class[label] = pr_value
        roc_auc_per_class[label] = roc_value
        pr_values.append(pr_value)
        roc_values.append(roc_value)
    for label in class_list:
        per_class[label]["pr_auc"] = pr_auc_per_class.get(label)
        per_class[label]["roc_auc"] = roc_auc_per_class.get(label)
    if missing:
        warnings.append("PR-AUC/ROC-AUC are averaged over classes present with both outcomes")

    top_confidence = np.max(probabilities, axis=1)
    top_correct = y_pred == y_true
    calibration = expected_calibration_error(
        top_confidence.tolist(), top_correct.tolist(), bins=calibration_bins
    )
    classwise = classwise_calibration_error(
        probabilities, y_true.tolist(), class_list, bins=calibration_bins
    )
    one_hot = np.eye(len(class_list), dtype=np.float64)[
        [class_list.index(label) for label in y_true]
    ]
    multiclass_brier = float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1)))
    try:
        log_loss_value: float | None = float(
            log_loss(y_true, probabilities, labels=class_list)
        )
    except ValueError as exc:  # pragma: no cover - defensive
        log_loss_value = None
        warnings.append(f"log loss unavailable: {exc}")

    return {
        "n_samples": len(y_true),
        "classes": class_list,
        "labels_present": present,
        "labels_missing": missing,
        "accuracy": accuracy,
        "precision_macro": precision_macro,
        "recall_macro": recall_macro,
        "f1_macro": f1_macro,
        "precision_weighted": precision_weighted,
        "recall_weighted": recall_weighted,
        "f1_weighted": f1_weighted,
        "false_positive_rate_macro": _safe_float(macro_fpr),
        "false_negative_rate_macro": _safe_float(macro_fnr),
        "false_positive_rate_micro": _safe_float(micro_fpr),
        "false_negative_rate_micro": _safe_float(micro_fnr),
        "pr_auc_macro": float(np.mean(pr_values)) if pr_values else None,
        "roc_auc_macro": float(np.mean(roc_values)) if roc_values else None,
        "log_loss": log_loss_value,
        "brier_score_multiclass": multiclass_brier,
        "calibration": {
            **calibration,
            **classwise,
        },
        "per_class": per_class,
        "confusion_matrix": {
            "labels": class_list,
            "matrix": cm.tolist(),
        },
        "warnings": warnings,
    }


def measure_inference_latency(
    predictor: ModelPredictor,
    records: Sequence[ProcessedRecord],
    *,
    repeats: int = 20,
) -> dict[str, Any]:
    """Measure per-record and batch inference latency on this host."""
    if not records:
        return {
            "n_records": 0,
            "repeats": repeats,
            "per_record_ms": {},
            "batch_ms": {},
            "throughput_records_per_second": None,
        }
    if repeats < 1:
        raise MetricsError("repeats must be at least one")
    predictor.predict_proba(records)
    predictor.predict(records)
    per_record_ms: list[float] = []
    batch_ms: list[float] = []
    total_records = 0
    total_seconds = 0.0
    for _ in range(repeats):
        start = time.perf_counter()
        predictor.predict_proba(records)
        batch_ms.append((time.perf_counter() - start) * 1_000.0)
        for record in records:
            start = time.perf_counter()
            predictor.predict_proba([record])
            per_record_ms.append((time.perf_counter() - start) * 1_000.0)
            total_records += 1
            total_seconds += time.perf_counter() - start
    per_record_array = np.asarray(per_record_ms, dtype=np.float64)
    batch_array = np.asarray(batch_ms, dtype=np.float64)

    def summarize(values: np.ndarray) -> dict[str, float]:
        return {
            "mean": float(values.mean()),
            "median": float(np.median(values)),
            "p95": float(np.percentile(values, 95)),
            "min": float(values.min()),
            "max": float(values.max()),
        }

    return {
        "n_records": len(records),
        "repeats": repeats,
        "per_record_ms": summarize(per_record_array),
        "batch_ms": summarize(batch_array),
        "throughput_records_per_second": (
            total_records / total_seconds if total_seconds > 0 else None
        ),
    }


def measure_callable_memory(function: Callable[[], Any]) -> dict[str, int]:
    """Peak Python allocation for a callable, measured with tracemalloc."""
    gc.collect()
    tracemalloc.start()
    try:
        function()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {"peak_bytes": int(peak)}
