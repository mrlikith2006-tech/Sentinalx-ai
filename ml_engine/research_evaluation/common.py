"""Shared records, comparisons and aggregation for experiment adapters."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ml_engine.research_evaluation.config import ResearchSettings
from ml_engine.research_evaluation.metrics import (
    paired_bootstrap_difference,
)
from ml_engine.research_evaluation.stats import (
    mcnemar_exact,
    paired_t_test,
    significance_label,
    summarize,
    wilcoxon_test,
)


class ExperimentSkipped(RuntimeError):
    """The experiment cannot run because a required artifact is unavailable."""


@dataclass(frozen=True)
class ExperimentSpec:
    """Static metadata and entry point for one experiment."""

    experiment_id: str
    title: str
    hypothesis: str
    default_seeds: tuple[int, ...]
    quick_seeds: tuple[int, ...]
    run_trial: Callable[[int, ResearchSettings], dict[str, Any]]
    limitations: tuple[str, ...] = ()
    protocol: dict[str, Any] = field(default_factory=dict)
    comparisons: tuple[tuple[str, str, str, str], ...] = ()
    order: int = 0

    def seeds(self, settings: ResearchSettings) -> tuple[int, ...]:
        return settings.resolved_seeds(self.default_seeds, self.quick_seeds)


def json_safe(value: Any) -> Any:
    """Convert numpy and path values into JSON-serializable objects."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return json_safe(value.model_dump(mode="json"))
    if hasattr(value, "item"):
        return json_safe(value.item())
    return str(value)


def canonical_hash(value: Any) -> str:
    payload = json.dumps(json_safe(value), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def system_record(
    system_id: str,
    metrics: dict[str, Any],
    *,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "system_id": system_id,
        "metrics": {key: json_safe(value) for key, value in metrics.items()},
        "meta": json_safe(meta or {}),
    }


def trial_record(
    *,
    experiment_id: str,
    seed: int,
    status: str,
    systems: dict[str, dict[str, Any]],
    duration_seconds: float,
    comparisons: Sequence[dict[str, Any]] = (),
    meta: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "experiment_id": experiment_id,
        "seed": seed,
        "status": status,
        "duration_seconds": float(duration_seconds),
        "systems": json_safe(systems),
        "comparisons": json_safe(list(comparisons)),
        "meta": json_safe(meta or {}),
        "error": error,
    }


def aggregate_systems(
    trials: Sequence[dict[str, Any]],
    metric_keys: Sequence[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Aggregate flat per-trial system metrics into mean and t interval."""
    values: dict[str, dict[str, list[float]]] = {}
    meta: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    for trial in trials:
        if trial.get("status") not in {"completed", "completed_frozen"}:
            continue
        for system_id, system in trial.get("systems", {}).items():
            entry = values.setdefault(system_id, {})
            meta.setdefault(system_id, system.get("meta", {}))
            counts[system_id] = counts.get(system_id, 0) + 1
            for key, value in system.get("metrics", {}).items():
                if metric_keys is not None and key not in metric_keys:
                    continue
                if value is None or isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)) and math.isfinite(float(value)):
                    entry.setdefault(key, []).append(float(value))
    result: dict[str, dict[str, Any]] = {}
    for system_id, metrics in values.items():
        result[system_id] = {
            "metrics": {
                key: summarize(items) for key, items in sorted(metrics.items())
            },
            "meta": json_safe(meta.get(system_id, {})),
            "n_trials": counts.get(system_id, 0),
        }
    return result


def seed_comparison(
    trials: Sequence[dict[str, Any]],
    *,
    experiment_id: str,
    system_a: str,
    system_b: str,
    metric: str,
    label: str | None = None,
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Paired comparison of two systems over seeds, using per-seed metrics."""
    seeds: list[int] = []
    a_values: list[float] = []
    b_values: list[float] = []
    for trial in trials:
        if trial.get("status") not in {"completed", "completed_frozen"}:
            continue
        systems = trial.get("systems", {})
        a_system = systems.get(system_a)
        b_system = systems.get(system_b)
        if not a_system or not b_system:
            continue
        a_value = a_system.get("metrics", {}).get(metric)
        b_value = b_system.get("metrics", {}).get(metric)
        if a_value is None or b_value is None:
            continue
        seeds.append(int(trial["seed"]))
        a_values.append(float(a_value))
        b_values.append(float(b_value))
    if not seeds:
        return None
    difference = [a - b for a, b in zip(a_values, b_values, strict=True)]
    interval = summarize(difference)
    t_result = paired_t_test(a_values, b_values)
    wilcoxon = wilcoxon_test(a_values, b_values)
    primary_p = t_result["p_value"]
    return {
        "comparison_id": (
            f"{experiment_id}:{system_a}_vs_{system_b}:{metric}"
        ),
        "label": label or f"{system_a} vs {system_b} ({metric})",
        "level": "seed",
        "system_a": system_a,
        "system_b": system_b,
        "metric": metric,
        "seeds": seeds,
        "n_seeds": len(seeds),
        "a_mean": float(sum(a_values) / len(a_values)),
        "b_mean": float(sum(b_values) / len(b_values)),
        "difference": interval["mean"],
        "ci_low": interval["ci_low"],
        "ci_high": interval["ci_high"],
        "paired_t_p": t_result["p_value"],
        "paired_t_statistic": t_result["t_statistic"],
        "cohens_dz": t_result["cohens_dz"],
        "wilcoxon_p": wilcoxon["p_value"],
        "p_value": primary_p,
        "significance": significance_label(primary_p, len(seeds), alpha=alpha),
        "test": "paired_t (primary), wilcoxon signed-rank (secondary)",
        "caveat": (
            "Five-seed exact Wilcoxon cannot reach p<0.05; interpret the "
            "t interval and effect size, not only the p-value."
            if len(seeds) == 5
            else ""
        ),
    }


def record_comparison(
    *,
    experiment_id: str,
    system_a: str,
    system_b: str,
    split: str,
    y_true: Sequence[str],
    pred_a: Sequence[str],
    pred_b: Sequence[str],
    labels: Sequence[str],
    n_boot: int,
    seed: int,
    metric_name: str = "f1_macro",
) -> dict[str, Any]:
    """Paired record bootstrap plus exact McNemar for one frozen split."""
    bootstrap = paired_bootstrap_difference(
        y_true,
        pred_a,
        pred_b,
        labels,
        n_boot=n_boot,
        seed=seed,
    )
    mcnemar = mcnemar_exact(
        [truth == predicted for truth, predicted in zip(y_true, pred_a, strict=True)],
        [truth == predicted for truth, predicted in zip(y_true, pred_b, strict=True)],
    )
    return {
        "comparison_id": (
            f"{experiment_id}:{system_a}_vs_{system_b}:{split}:{metric_name}"
        ),
        "label": f"{system_a} vs {system_b} ({split}, {metric_name})",
        "level": "record",
        "system_a": system_a,
        "system_b": system_b,
        "metric": metric_name,
        "split": split,
        "n_samples": bootstrap["n_samples"],
        "difference": bootstrap["difference"],
        "ci_low": bootstrap["ci_low"],
        "ci_high": bootstrap["ci_high"],
        "p_value": bootstrap["p_value"],
        "wins": bootstrap["wins"],
        "losses": bootstrap["losses"],
        "ties": bootstrap["ties"],
        "mcnemar_p": mcnemar["p_value"],
        "mcnemar_a_only": mcnemar["a_only"],
        "mcnemar_b_only": mcnemar["b_only"],
        "significance": significance_label(bootstrap["p_value"], len(y_true)),
        "test": "paired record bootstrap (descriptive), exact McNemar",
        "caveat": (
            "Record-level resampling treats records as exchangeable; it is "
            "descriptive and not a substitute for independent seeds."
        ),
    }


def comparison_text(comparison: dict[str, Any], digits: int = 4) -> str:
    """Render one comparison as a short, honest finding sentence."""
    difference = comparison.get("difference")
    ci_low = comparison.get("ci_low")
    ci_high = comparison.get("ci_high")
    p_value = comparison.get("paired_t_p", comparison.get("p_value"))
    n = comparison.get("n_seeds", comparison.get("n_samples"))
    label = comparison.get("label", comparison.get("comparison_id", "comparison"))
    if difference is None:
        return f"{label}: no measured difference."
    if ci_low is None or ci_high is None:
        interval = "CI unavailable"
    else:
        interval = f"95% CI {ci_low:+.{digits}f} to {ci_high:+.{digits}f}"
    p_text = "p=n/a" if p_value is None else f"p={p_value:.{digits}f}"
    return (
        f"{label}: {difference:+.{digits}f} ({interval}; {p_text}; "
        f"n={n}; {comparison.get('significance', 'inconclusive')})."
    )


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def prediction_arrays(
    rows: Sequence[dict[str, Any]],
    classes: Sequence[str],
) -> tuple[list[str], list[str], Any]:
    """Extract labels, predictions and a probability matrix from rows."""
    import numpy as np

    y_true = [str(row["true_label"]) for row in rows]
    y_pred = [str(row["predicted_label"]) for row in rows]
    probabilities = np.asarray(
        [
            [float(row["probabilities"].get(label, 0.0)) for label in classes]
            for row in rows
        ],
        dtype=np.float64,
    )
    return y_true, y_pred, probabilities


def chunked(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
