"""Metric mappers shared by the experiment adapters.

Each adapter translates a module's native result schema into a flat
``metrics`` dictionary. The mapping is intentionally lossless for the fields
the research report uses; it never fills a missing measurement with a default.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any


def number(value: Any) -> float | None:
    """Return a finite float or ``None`` for a missing/non-finite value."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def integer(value: Any) -> int | None:
    numeric = number(value)
    return None if numeric is None else int(numeric)


def _mean(values: Sequence[float]) -> float | None:
    return float(sum(values) / len(values)) if values else None


def _median(values: Sequence[float]) -> float | None:
    return float(statistics.median(values)) if values else None


def _finite(values: Iterable[Any]) -> list[float]:
    return [numeric for value in values if (numeric := number(value)) is not None]


def baseline_metrics(
    metrics: dict[str, Any],
    *,
    latency: dict[str, Any] | None = None,
    memory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Flatten a baseline or transformer metric report into research fields."""
    result: dict[str, Any] = {
        "accuracy": number(metrics.get("accuracy")),
        "precision_macro": number(metrics.get("precision_macro")),
        "recall_macro": number(metrics.get("recall_macro")),
        "f1_macro": number(metrics.get("f1_macro")),
        "f1_weighted": number(metrics.get("f1_weighted")),
        "fpr_macro": number(metrics.get("false_positive_rate_macro")),
        "fnr_macro": number(metrics.get("false_negative_rate_macro")),
        "pr_auc_macro": number(metrics.get("pr_auc_macro")),
        "roc_auc_macro": number(metrics.get("roc_auc_macro")),
        "log_loss": number(metrics.get("log_loss")),
        "brier_score": number(metrics.get("brier_score_multiclass")),
        "ece_top_label": number(metrics.get("calibration_ece_top_label")),
        "ece_classwise_macro": number(metrics.get("calibration_ece_classwise_macro")),
    }
    if latency:
        per_record = latency.get("per_record_ms") or {}
        batch = latency.get("batch_ms") or {}
        result.update(
            {
                "latency_mean_ms": number(per_record.get("mean")),
                "latency_p95_ms": number(per_record.get("p95")),
                "batch_latency_mean_ms": number(batch.get("mean")),
                "throughput_rps": number(
                    latency.get("throughput_records_per_second")
                ),
            }
        )
    if memory:
        result["peak_memory_bytes"] = number(memory.get("peak_bytes"))
    return result


def hybrid_metrics(candidate: dict[str, Any]) -> dict[str, Any]:
    """Flatten a hybrid candidate evaluation."""
    return {
        "accuracy": number(candidate.get("accuracy")),
        "f1_macro": number(candidate.get("macro_f1")),
        "high_risk_recall": number(candidate.get("high_risk_recall")),
        "false_benign_on_high_risk": number(
            candidate.get("false_benign_on_high_risk")
        ),
        "unknown_rate": number(candidate.get("unknown_rate")),
        "prediction_coverage": number(candidate.get("prediction_coverage")),
        "selective_accuracy": number(candidate.get("selective_accuracy")),
        "mean_confidence": number(candidate.get("mean_confidence")),
        "mean_evidence_coverage": number(candidate.get("mean_evidence_coverage")),
        "mean_risk": number(candidate.get("mean_risk")),
        "majority_class_accuracy": number(
            candidate.get("majority_class_accuracy")
        ),
    }


def graph_metrics(
    evaluation: dict[str, Any],
    *,
    edge_auroc: float | None = None,
) -> dict[str, Any]:
    """Flatten one graph candidate evaluation."""
    return {
        "accuracy": number(evaluation.get("accuracy")),
        "balanced_accuracy": number(evaluation.get("balanced_accuracy")),
        "f1_macro": number(evaluation.get("macro_f1")),
        "selective_f1_macro": number(evaluation.get("selective_macro_f1")),
        "selective_accuracy": number(evaluation.get("selective_accuracy")),
        "unknown_rate": number(evaluation.get("unknown_rate")),
        "ece_top_label": number(evaluation.get("ece")),
        "log_loss": number(evaluation.get("log_loss")),
        "high_risk_auroc": number(evaluation.get("high_risk_auroc")),
        "false_benign_on_high_risk": number(
            evaluation.get("false_benign_on_high_risk")
        ),
        "mean_confidence": number(evaluation.get("mean_confidence")),
        "edge_auroc": number(edge_auroc),
    }


def multi_agent_metrics(scenario: dict[str, Any]) -> dict[str, Any]:
    """Flatten a multi-agent scenario summary."""
    classification = scenario.get("classification") or {}
    latency = scenario.get("latency_ms") or {}
    return {
        "accuracy": number(classification.get("accuracy_scored")),
        "f1_macro": number(classification.get("f1")),
        "precision_macro": number(classification.get("precision")),
        "recall_macro": number(classification.get("recall")),
        "auroc": number(classification.get("auroc")),
        "unknown_rate": number(classification.get("unknown_rate")),
        "scored_fraction": number(classification.get("scored_fraction")),
        "fail_closed_accuracy": number(
            classification.get("fail_closed_accuracy")
        ),
        "fail_open_accuracy": number(classification.get("fail_open_accuracy")),
        "review_rate": number(scenario.get("review_rate")),
        "severe_disagreement_rate": number(
            scenario.get("severe_disagreement_rate")
        ),
        "mean_max_pairwise_delta": number(
            scenario.get("mean_max_pairwise_delta")
        ),
        "mean_coverage": number(scenario.get("mean_coverage")),
        "mean_confidence": number(scenario.get("mean_confidence")),
        "latency_mean_ms": number(latency.get("mean")),
        "latency_p95_ms": number(latency.get("p95")),
        "agent_invocations_per_case": number(
            scenario.get("agent_invocations_per_case")
        ),
        "messages_per_case": number(scenario.get("messages_per_case")),
    }


def federated_metrics(run: dict[str, Any]) -> dict[str, Any]:
    """Flatten one federated or centralized run."""
    return {
        "accuracy": number(run.get("final_accuracy")),
        "f1_macro": number(run.get("final_macro_f1")),
        "best_accuracy": number(run.get("best_accuracy")),
        "convergence_round": number(run.get("convergence_round")),
        "completed_rounds": number(run.get("completed_rounds")),
        "wall_seconds": number(run.get("wall_seconds")),
        "client_train_seconds": number(run.get("total_client_train_seconds")),
        "aggregation_seconds": number(run.get("total_aggregation_seconds")),
        "mean_client_train_ms": number(run.get("mean_client_train_ms")),
        "bytes_up": number(run.get("bytes_up")),
        "bytes_down": number(run.get("bytes_down")),
        "model_payload_bytes": number(run.get("model_payload_bytes")),
        "client_failures": number(run.get("client_failures")),
        "failed_rounds": number(run.get("failed_rounds")),
        "rejected_updates": number(run.get("rejected_updates")),
        "failure_rate_measured": number(run.get("failure_rate")),
    }


def adaptive_policy_metrics(policy: dict[str, Any]) -> dict[str, Any]:
    """Flatten one static or adaptive policy summary.

    ``post_drift_f1`` is the post-promotion macro-F1 when the adaptive policy
    promoted a candidate, otherwise the post-drift value. The fallback is
    explicit because an unpromoted adaptive policy behaves exactly like the
    static policy for that seed.
    """
    post_promotion_f1 = number(policy.get("post_promotion_macro_f1"))
    post_drift_f1 = number(policy.get("post_drift_macro_f1"))
    post_promotion_accuracy = number(policy.get("post_promotion_accuracy"))
    post_drift_accuracy = number(policy.get("post_drift_accuracy"))
    retrains = policy.get("retrains") or []
    return {
        "pre_drift_f1": number(policy.get("pre_drift_macro_f1")),
        "pre_drift_accuracy": number(policy.get("pre_drift_accuracy")),
        "post_drift_f1": (
            post_promotion_f1 if post_promotion_f1 is not None else post_drift_f1
        ),
        "post_drift_accuracy": (
            post_promotion_accuracy
            if post_promotion_accuracy is not None
            else post_drift_accuracy
        ),
        "reported_post_drift_f1": post_drift_f1,
        "reported_post_promotion_f1": post_promotion_f1,
        "overall_accuracy": number(policy.get("overall_accuracy")),
        "recovery_samples": number(policy.get("recovery_samples_after_onset")),
        "retrain_count": float(len(retrains)),
        "post_promotion_batches": number(policy.get("post_promotion_batches")),
        "degradation_observed": (
            1.0 if policy.get("degradation_observed") else 0.0
        ),
    }


def aggregate_local_xai(results: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate local explanation results by method across model families."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for result in results:
        grouped.setdefault(str(result["method"]), []).append(result)
    return {
        method: _xai_metrics(method, items, local=True)
        for method, items in sorted(grouped.items())
    }


def aggregate_global_xai(
    results: Sequence[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Aggregate global explanation results by method across model families."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for result in results:
        grouped.setdefault(str(result["method"]), []).append(result)
    return {
        method: _xai_metrics(method, items, local=False)
        for method, items in sorted(grouped.items())
    }


def _xai_metrics(
    method: str,
    items: Sequence[dict[str, Any]],
    *,
    local: bool,
) -> dict[str, Any]:
    fidelity = _finite(item.get("fidelity_ratio") for item in items)
    elapsed = _finite(item.get("elapsed_ms") for item in items)
    evaluations = _finite(item.get("n_model_evaluations") for item in items)
    stability = _finite(
        item.get("stability_background_spearman")
        if local
        else item.get("stability_mean_spearman")
        for item in items
    )
    minimum = _finite(
        item.get("stability_background_min_spearman")
        if local
        else item.get("stability_min_spearman")
        for item in items
    )
    jaccard = _finite(
        item.get("stability_background_top_k_jaccard")
        if local
        else item.get("stability_top_k_jaccard")
        for item in items
    )
    perturbation = _finite(
        item.get("stability_perturbation_spearman") for item in items if local
    )
    perturbation_jaccard = _finite(
        item.get("stability_perturbation_top_k_jaccard")
        for item in items
        if local
    )
    return {
        "fidelity_ratio_mean": _mean(fidelity),
        "fidelity_ratio_median": _median(fidelity),
        "stability_spearman_mean": _mean(stability),
        "stability_min_spearman_mean": _mean(minimum),
        "stability_jaccard_mean": _mean(jaccard),
        "stability_perturbation_spearman_mean": _mean(perturbation),
        "stability_perturbation_jaccard_mean": _mean(perturbation_jaccard),
        "comprehensiveness_mean": _mean(
            _finite(item.get("comprehensiveness") for item in items)
        ),
        "sufficiency_mean": _mean(
            _finite(item.get("sufficiency") for item in items)
        ),
        "additivity_ratio_mean": _mean(
            _finite(item.get("additivity_ratio") for item in items)
        ),
        "elapsed_ms_mean": _mean(elapsed),
        "elapsed_ms_median": _median(elapsed),
        "model_evaluations_mean": _mean(evaluations),
        "top_k_jaccard_vs_exact_mean": _mean(
            _finite(item.get("top_k_jaccard_vs_exact") for item in items)
        ),
        "spearman_vs_exact_mean": _mean(
            _finite(item.get("spearman_vs_exact") for item in items)
        ),
        "n_models": len(items),
        "method": method,
        "scope": "local" if local else "global",
    }


def tree_bytes(path: str | Path) -> int | None:
    """Total bytes of regular files under a directory, or ``None``."""
    root = Path(path)
    if not root.exists():
        return None
    return int(
        sum(item.stat().st_size for item in root.rglob("*") if item.is_file())
    )
