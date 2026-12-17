"""Adapters for the frozen transformer and hybrid comparisons (2 and 3).

These runs are not retrained. The adapters read committed prediction files and
run.json records, align records by ``record_id``, and label the trial
``completed_frozen``. Record-level intervals are descriptive because the
artifacts represent one training seed, not repeated independent training runs.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ml_engine.research_evaluation.adapters.shared import (
    baseline_metrics,
    hybrid_metrics,
)
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    load_json,
    load_jsonl,
    record_comparison,
    system_record,
    trial_record,
)
from ml_engine.research_evaluation.metrics import resolve_labels

BASELINE_RUN_ID = "baseline-v1-20261201T031226Z-27ad1293"
TRANSFORMER_RUN_ID = "transformer-v1-20261201T152139Z-aaafd37b"
HYBRID_RUN_ID = "hybrid-v1-20261201T154500Z-measured"


def _frozen_dir(settings: Any, run_id: str) -> Path:
    override = settings.extra.get("frozen_run_ids", {})
    resolved = override.get(run_id, run_id) if isinstance(override, dict) else run_id
    path = settings.frozen_root / str(resolved)
    if not (path / "run.json").is_file():
        raise ExperimentSkipped(
            f"required frozen artifact is unavailable: {path / 'run.json'}"
        )
    return path


def _rows_by_record(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        raise ExperimentSkipped(f"required prediction file is unavailable: {path}")
    return {str(row["record_id"]): row for row in load_jsonl(path)}


def _aligned_rows(
    left_path: Path,
    right_path: Path,
) -> tuple[list[str], list[str], list[str], int]:
    left = _rows_by_record(left_path)
    right = _rows_by_record(right_path)
    if set(left) != set(right):
        raise ExperimentSkipped(
            "prediction files do not cover the same record ids: "
            f"{left_path} vs {right_path}"
        )
    record_ids = list(left)
    y_true = [str(left[record_id]["true_label"]) for record_id in record_ids]
    pred_a = [str(left[record_id]["predicted_label"]) for record_id in record_ids]
    pred_b = [str(right[record_id]["predicted_label"]) for record_id in record_ids]
    return y_true, pred_a, pred_b, len(record_ids)


def _transformer_system(
    model: dict[str, Any],
    *,
    selected: bool,
) -> dict[str, Any]:
    model_id = str(model["model_id"])
    metrics = baseline_metrics(
        model.get("test_metrics") or {},
        latency=model.get("test_latency"),
        memory=model.get("test_memory"),
    )
    metrics["artifact_bytes"] = model.get("artifact_bytes")
    validation_f1 = (model.get("validation_metrics") or {}).get("f1_macro")
    test_f1 = (model.get("test_metrics") or {}).get("f1_macro")
    gap = (
        float(validation_f1) - float(test_f1)
        if validation_f1 is not None and test_f1 is not None
        else None
    )
    system_id = f"transformer:{model_id}"
    return system_record(
        system_id,
        metrics,
        meta={
            "family": "transformer",
            "model_id": model_id,
            "selected_by_validation": selected,
            "validation_f1_macro": validation_f1,
            "test_f1_macro": test_f1,
            "validation_test_f1_gap": gap,
            "artifact_dir": model.get("artifact_dir"),
            "artifact_hash": model.get("artifact_hash"),
            "artifact_bytes": model.get("artifact_bytes"),
            "architecture": model.get("architecture"),
            "frozen": True,
        },
    )


def _baseline_system(model: dict[str, Any], *, prefix: str) -> dict[str, Any]:
    model_id = str(model["model_id"])
    metrics = baseline_metrics(
        model.get("test_metrics") or {},
        latency=model.get("test_latency"),
        memory=model.get("test_memory"),
    )
    validation_f1 = (model.get("validation_metrics") or {}).get("f1_macro")
    test_f1 = (model.get("test_metrics") or {}).get("f1_macro")
    gap = (
        float(validation_f1) - float(test_f1)
        if validation_f1 is not None and test_f1 is not None
        else None
    )
    system_id = f"{prefix}:{model_id}"
    return system_record(
        system_id,
        metrics,
        meta={
            "family": model.get("family"),
            "feature_set": model.get("feature_set"),
            "model_id": model_id,
            "validation_f1_macro": validation_f1,
            "test_f1_macro": test_f1,
            "validation_test_f1_gap": gap,
            "artifact_dir": model.get("artifact_dir"),
            "artifact_hash": model.get("artifact_hash"),
            "frozen": True,
        },
    )


def run_experiment_2(seed: int, settings: Any) -> dict[str, Any]:
    """Frozen transformer candidates versus frozen traditional classifiers."""
    started = time.perf_counter()
    baseline_dir = _frozen_dir(settings, BASELINE_RUN_ID)
    transformer_dir = _frozen_dir(settings, TRANSFORMER_RUN_ID)
    baseline_run = load_json(baseline_dir / "run.json")
    transformer_run = load_json(transformer_dir / "run.json")

    transformer_models = {
        str(model["model_id"]): model for model in transformer_run.get("models", [])
    }
    selected = str((transformer_run.get("selection") or {}).get("selected_model_id"))
    if selected not in transformer_models:
        raise ExperimentSkipped(
            f"selected transformer artifact is missing from run.json: {selected}"
        )
    baseline_models = {
        str(model["model_id"]): model for model in baseline_run.get("models", [])
    }
    required = ("logreg-tfidf", "svm-tfidf", "rf-metadata")
    missing = [model_id for model_id in required if model_id not in baseline_models]
    if missing:
        raise ExperimentSkipped(
            "frozen baseline run is missing models: " + ", ".join(missing)
        )

    systems: dict[str, dict[str, Any]] = {
        f"transformer:{selected}": _transformer_system(
            transformer_models[selected], selected=True
        ),
        "transformer:distilbert-base-uncased": _transformer_system(
            transformer_models["distilbert-base-uncased"], selected=False
        ),
        "traditional:logreg-tfidf": _baseline_system(
            baseline_models["logreg-tfidf"], prefix="traditional"
        ),
        "traditional:svm-tfidf": _baseline_system(
            baseline_models["svm-tfidf"], prefix="traditional"
        ),
        "traditional:rf-metadata": _baseline_system(
            baseline_models["rf-metadata"], prefix="traditional"
        ),
    }
    if "rule-keyword-tfidf" in baseline_models:
        systems["rules:rule-keyword-tfidf"] = _baseline_system(
            baseline_models["rule-keyword-tfidf"], prefix="rules"
        )

    comparisons: list[dict[str, Any]] = []
    transformer_predictions = transformer_dir / "predictions" / f"{selected}.test.jsonl"
    for comparator in (
        "traditional:logreg-tfidf",
        "traditional:svm-tfidf",
        "traditional:rf-metadata",
        "rules:rule-keyword-tfidf",
    ):
        if comparator not in systems:
            continue
        model_id = comparator.split(":", 1)[1]
        baseline_predictions = (
            baseline_dir / "predictions" / f"{model_id}.test.jsonl"
        )
        y_true, pred_a, pred_b, n_records = _aligned_rows(
            transformer_predictions, baseline_predictions
        )
        labels = resolve_labels(y_true, pred_a + pred_b)
        comparisons.append(
            record_comparison(
                experiment_id="exp02-traditional-vs-transformer",
                system_a=f"transformer:{selected}",
                system_b=comparator,
                split="test",
                y_true=y_true,
                pred_a=pred_a,
                pred_b=pred_b,
                labels=labels,
                n_boot=settings.bootstrap_resamples,
                seed=seed,
            )
        )

    validation_gaps = [
        system["meta"].get("validation_test_f1_gap")
        for system in systems.values()
        if system["meta"].get("validation_test_f1_gap") is not None
    ]
    return trial_record(
        experiment_id="exp02-traditional-vs-transformer",
        seed=seed,
        status="completed_frozen",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        comparisons=comparisons,
        meta={
            "fresh_measurement": False,
            "frozen_artifacts": {
                "baseline_run": str(baseline_dir),
                "transformer_run": str(transformer_dir),
                "baseline_seed": (baseline_run.get("config") or {}).get("seed"),
                "transformer_seed": (transformer_run.get("config") or {}).get("seed"),
                "selected_transformer": selected,
                "test_records": len(
                    load_jsonl(transformer_predictions)
                ),
            },
            "selection": transformer_run.get("selection"),
            "test_evaluation_policy": transformer_run.get(
                "test_evaluation_policy"
            ),
            "validation_test_gap_range": (
                [min(validation_gaps), max(validation_gaps)]
                if validation_gaps
                else None
            ),
        },
    )


def run_experiment_3(seed: int, settings: Any) -> dict[str, Any]:
    """Frozen individual detectors and ablations versus the hybrid ensemble."""
    started = time.perf_counter()
    hybrid_dir = _frozen_dir(settings, HYBRID_RUN_ID)
    run = load_json(hybrid_dir / "run.json")
    prediction_path = hybrid_dir / "predictions.jsonl"
    if not prediction_path.is_file():
        raise ExperimentSkipped(
            f"required hybrid prediction file is unavailable: {prediction_path}"
        )
    rows = load_jsonl(prediction_path)
    by_key: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for row in rows:
        split = str(row["split"])
        candidate = str(row["candidate_id"])
        by_key.setdefault((split, candidate), {})[str(row["record_id"])] = row

    systems: dict[str, dict[str, Any]] = {}
    for split in ("validation", "test"):
        candidates = (run.get("splits", {}).get(split) or {}).get("candidates") or {}
        metadata = (
            (run.get("splits", {}).get(split) or {}).get("candidate_metadata") or {}
        )
        for candidate_id, evaluation in candidates.items():
            system_id = f"{candidate_id}@{split}"
            systems[system_id] = system_record(
                system_id,
                hybrid_metrics(evaluation),
                meta={
                    "candidate_id": candidate_id,
                    "split": split,
                    "candidate_type": (metadata.get(candidate_id) or {}).get(
                        "candidate_type"
                    ),
                    "withheld_detector": (metadata.get(candidate_id) or {}).get(
                        "withheld_detector"
                    ),
                    "frozen": True,
                },
            )

    comparisons: list[dict[str, Any]] = []
    for split in ("validation", "test"):
        candidates = (run.get("splits", {}).get(split) or {}).get("candidates") or {}
        reference = by_key.get((split, "hybrid:full"))
        if not reference:
            continue
        for candidate_id in candidates:
            if candidate_id == "hybrid:full":
                continue
            comparator = by_key.get((split, candidate_id))
            if not comparator or set(reference) != set(comparator):
                continue
            record_ids = list(reference)
            y_true = [str(reference[record_id]["true_label"]) for record_id in record_ids]
            pred_a = [
                str(reference[record_id]["predicted_label"]) for record_id in record_ids
            ]
            pred_b = [
                str(comparator[record_id]["predicted_label"]) for record_id in record_ids
            ]
            labels = resolve_labels(y_true, pred_a + pred_b)
            comparisons.append(
                record_comparison(
                    experiment_id="exp03-individual-vs-hybrid",
                    system_a="hybrid:full",
                    system_b=candidate_id,
                    split=split,
                    y_true=y_true,
                    pred_a=pred_a,
                    pred_b=pred_b,
                    labels=labels,
                    n_boot=settings.bootstrap_resamples,
                    seed=seed,
                )
            )

    hybrid_full = {}
    for split in ("validation", "test"):
        candidate = (
            ((run.get("splits", {}).get(split) or {}).get("candidates") or {}).get(
                "hybrid:full"
            )
        )
        if candidate:
            hybrid_full[split] = {
                "f1_macro": candidate.get("macro_f1"),
                "accuracy": candidate.get("accuracy"),
                "unknown_rate": candidate.get("unknown_rate"),
                "high_risk_recall": candidate.get("high_risk_recall"),
                "false_benign_on_high_risk": candidate.get(
                    "false_benign_on_high_risk"
                ),
            }
    return trial_record(
        experiment_id="exp03-individual-vs-hybrid",
        seed=seed,
        status="completed_frozen",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        comparisons=comparisons,
        meta={
            "fresh_measurement": False,
            "frozen_artifacts": {
                "hybrid_run": str(hybrid_dir),
                "hybrid_seed": (run.get("config") or {}).get("seed"),
                "prediction_rows": len(rows),
            },
            "selection": run.get("selection"),
            "hybrid_full": hybrid_full,
            "authorization_effect": run.get("authorization_effect"),
            "advisory_only": run.get("advisory_only", True),
        },
    )


EXP2 = ExperimentSpec(
    experiment_id="exp02-traditional-vs-transformer",
    title="Experiment 2 - Traditional machine learning versus transformers",
    hypothesis=(
        "A fine-tuned transformer will exceed traditional classifiers on the "
        "frozen synthetic test split, but its validation-to-test gap may be "
        "larger than the traditional models' gap."
    ),
    default_seeds=(42,),
    quick_seeds=(42,),
    run_trial=run_experiment_2,
    order=2,
    protocol={
        "fresh_measurement": False,
        "artifact_policy": (
            "The transformer training runtime (transformers) is unavailable in "
            "this environment. The committed transformer and baseline artifacts "
            "are read as frozen evidence; no retraining is claimed."
        ),
        "systems": (
            "Selected transformer, DistilBERT compute floor, logistic TF-IDF, "
            "linear SVM TF-IDF, random-forest metadata, and keyword rules."
        ),
        "split": "seed-42 grouped synthetic test split (12 records)",
        "primary_metric": "test macro-F1",
        "inference": (
            "Record-level paired bootstrap is descriptive; exact McNemar tests "
            "paired correctness on the same 12 records."
        ),
    },
    limitations=(
        "transformers is not installed, so transformer training and inference "
        "were not rerun; only committed predictions and metrics are used.",
        "The frozen test split has 12 records; one changed prediction moves "
        "accuracy by about 0.083.",
        "The transformer validation predictions were not committed, so "
        "record-level validation comparisons are unavailable.",
    ),
)


EXP3 = ExperimentSpec(
    experiment_id="exp03-individual-vs-hybrid",
    title="Experiment 3 - Individual detectors versus the hybrid ensemble",
    hypothesis=(
        "The hybrid ensemble will improve high-risk recall or macro-F1 over "
        "individual detectors and leave-one-out ablations on the frozen splits."
    ),
    default_seeds=(42,),
    quick_seeds=(42,),
    run_trial=run_experiment_3,
    order=3,
    protocol={
        "fresh_measurement": False,
        "artifact_policy": (
            "The committed hybrid run is read as frozen evidence. It contains "
            "validation and test predictions for every candidate, so paired "
            "record comparisons are available on both splits."
        ),
        "candidates": (
            "hybrid:full, five individual detectors, five single-detector "
            "variants, and five leave-one-out ablations."
        ),
        "split": "seed-42 grouped synthetic validation and test splits (12 each)",
        "primary_metric": "macro-F1 and false-benign-on-high-risk count",
        "inference": (
            "Paired record bootstrap and exact McNemar; these are descriptive "
            "because the run is a single frozen training seed."
        ),
    },
    limitations=(
        "The hybrid run is a single frozen artifact; no seed-level interval or "
        "training-variance estimate is available.",
        "Validation and test splits contain 12 records each.",
        "Several candidates emit UNKNOWN for most records, so selective and "
        "full-coverage metrics tell different stories.",
    ),
)
