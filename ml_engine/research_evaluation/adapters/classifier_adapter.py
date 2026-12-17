"""Adapters for the fresh baseline-classifier experiments (1 and 10)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from ml_engine.models.baseline.config import (
    ExperimentConfig as BaselineExperimentConfig,
)
from ml_engine.models.baseline.config import (
    default_model_specs,
)
from ml_engine.models.baseline.experiment import run_baseline_experiment
from ml_engine.models.baseline.metrics import (
    measure_callable_memory,
    measure_inference_latency,
)
from ml_engine.research_evaluation.adapters.shared import (
    baseline_metrics,
    tree_bytes,
)
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    system_record,
    trial_record,
)
from ml_engine.training.schema import PreprocessingConfig

EXP1_MODEL_IDS = (
    "rule-keyword-tfidf",
    "logreg-tfidf",
    "svm-tfidf",
    "rf-metadata",
)
EXP10_MODEL_IDS = ("logreg-tfidf", "svm-tfidf")


def _baseline_config(
    *,
    experiment_id: str,
    seed: int,
    model_ids: tuple[str, ...],
    latency_repeats: int,
    cv_folds: int = 4,
) -> BaselineExperimentConfig:
    available = {spec.model_id: spec for spec in default_model_specs()}
    missing = sorted(set(model_ids) - set(available))
    if missing:
        raise ExperimentSkipped(
            "baseline model specifications are unavailable: " + ", ".join(missing)
        )
    specs = tuple(
        available[model_id].model_copy(update={"random_state": seed})
        for model_id in model_ids
    )
    return BaselineExperimentConfig(
        experiment_id=experiment_id,
        seed=seed,
        preprocessing=PreprocessingConfig(seed=seed),
        models=specs,
        cv_folds=cv_folds,
        calibration_bins=10,
        latency_repeats=latency_repeats,
        limitations=(
            "Synthetic 72-record template corpus; not a production benchmark.",
            "Selection and calibration are frozen on validation before the test split.",
        ),
    )


def _run_baseline(
    *,
    experiment_id: str,
    seed: int,
    settings: Any,
    model_ids: tuple[str, ...],
    latency_repeats: int,
) -> tuple[Any, Path]:
    trial_dir = settings.trial_workdir(experiment_id, seed)
    run_name = (
        f"{experiment_id}-seed-{seed}-"
        f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:6]}"
    )
    config = _baseline_config(
        experiment_id=experiment_id,
        seed=seed,
        model_ids=model_ids,
        latency_repeats=latency_repeats,
    )
    result = run_baseline_experiment(
        config,
        output_root=trial_dir,
        registry_path=trial_dir / "registry.json",
        evaluate_test=True,
        register=False,
        run_name=run_name,
    )
    if not result.results:
        raise ExperimentSkipped(
            "baseline runner produced no successful models: "
            + "; ".join(str(item.get("error", item)) for item in result.failures)
        )
    return result, result.run_dir


def run_experiment_1(seed: int, settings: Any) -> dict[str, Any]:
    """Rules versus traditional classifiers on identical splits."""
    started = time.perf_counter()
    result, run_dir = _run_baseline(
        experiment_id="exp01-rules-vs-ml",
        seed=seed,
        settings=settings,
        model_ids=EXP1_MODEL_IDS,
        latency_repeats=5,
    )
    systems: dict[str, dict[str, Any]] = {}
    for model in result.results:
        metrics = baseline_metrics(
            model.test_metrics,
            latency=model.test_latency,
            memory=model.test_memory,
        )
        systems[model.spec.model_id] = system_record(
            model.spec.model_id,
            metrics,
            meta={
                "family": model.spec.family.value,
                "feature_set": model.spec.feature_set.value,
                "model_version": model.model_version,
                "artifact_dir": str(model.artifact_dir),
                "artifact_hash": model.artifact_manifest.artifact_hash,
                "validation_f1_macro": model.validation_metrics.get("f1_macro"),
                "best_params": model.tuning.best_params,
                "weighting_applied": model.tuning.weighting_applied,
            },
        )
    failures = [dict(item) for item in result.failures]
    return trial_record(
        experiment_id="exp01-rules-vs-ml",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "run_dir": str(run_dir),
            "config_hash": result.selection.get("config_hash"),
            "selected_model_id": result.selection.get("selected_model_id"),
            "selection_uses_test_metrics": result.selection.get(
                "selection_uses_test_metrics"
            ),
            "test_evaluation_policy": (
                "Per-seed validation selection and calibration are frozen before "
                "the test split is scored."
            ),
            "failures": failures,
            "test_records": len(result.dataset.test.records),
            "validation_records": len(result.dataset.validation.records),
        },
    )


def _time_condition(
    predictor: Any,
    records: Any,
    *,
    single_thread: bool,
) -> tuple[dict[str, Any], dict[str, int]]:
    if not single_thread:
        latency = measure_inference_latency(predictor, records, repeats=8)
        memory = measure_callable_memory(lambda: predictor.predict_proba(records))
        return latency, memory
    try:
        from threadpoolctl import threadpool_limits
    except ImportError as exc:  # pragma: no cover - dependency is present in CI
        raise ExperimentSkipped(
            "threadpoolctl is unavailable, so the single-thread condition "
            "cannot be measured"
        ) from exc
    with threadpool_limits(limits=1):
        latency = measure_inference_latency(predictor, records, repeats=8)
        memory = measure_callable_memory(lambda: predictor.predict_proba(records))
    return latency, memory


def run_experiment_10(seed: int, settings: Any) -> dict[str, Any]:
    """Inference latency, throughput and memory under default versus 1 thread."""
    started = time.perf_counter()
    result, run_dir = _run_baseline(
        experiment_id="exp10-resource-constraints",
        seed=seed,
        settings=settings,
        model_ids=EXP10_MODEL_IDS,
        latency_repeats=1,
    )
    records = result.dataset.test.records
    systems: dict[str, dict[str, Any]] = {}
    for model in result.results:
        for condition, single_thread in (
            ("default-threads", False),
            ("one-thread", True),
        ):
            latency, memory = _time_condition(
                model.predictor, records, single_thread=single_thread
            )
            metrics = baseline_metrics(
                model.test_metrics,
                latency=latency,
                memory=memory,
            )
            metrics["artifact_bytes"] = float(tree_bytes(model.artifact_dir) or 0)
            system_id = f"{model.spec.model_id}:{condition}"
            systems[system_id] = system_record(
                system_id,
                metrics,
                meta={
                    "model_id": model.spec.model_id,
                    "family": model.spec.family.value,
                    "feature_set": model.spec.feature_set.value,
                    "condition": condition,
                    "thread_limit": 1 if single_thread else None,
                    "artifact_bytes": tree_bytes(model.artifact_dir),
                    "test_records": len(records),
                },
            )
    failures = [dict(item) for item in result.failures]
    return trial_record(
        experiment_id="exp10-resource-constraints",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "run_dir": str(run_dir),
            "failures": failures,
            "measurement_note": (
                "Latency and tracemalloc peak memory were measured in-process "
                "on this host; no network stack or concurrent load is modeled."
            ),
        },
    )


EXP1 = ExperimentSpec(
    experiment_id="exp01-rules-vs-ml",
    title="Experiment 1 - Rules versus traditional machine learning",
    hypothesis=(
        "A non-learned keyword/regex detector will be less accurate than "
        "traditional classifiers on the same leakage-checked synthetic split."
    ),
    default_seeds=(101, 102, 103, 104, 105),
    quick_seeds=(101,),
    run_trial=run_experiment_1,
    order=1,
    comparisons=(
        (
            "logreg-tfidf",
            "rule-keyword-tfidf",
            "f1_macro",
            "Logistic TF-IDF minus keyword rules",
        ),
        (
            "svm-tfidf",
            "rule-keyword-tfidf",
            "f1_macro",
            "Linear SVM TF-IDF minus keyword rules",
        ),
        (
            "rf-metadata",
            "rule-keyword-tfidf",
            "f1_macro",
            "Random forest metadata minus keyword rules",
        ),
        (
            "logreg-tfidf",
            "rule-keyword-tfidf",
            "fpr_macro",
            "Logistic TF-IDF minus keyword rules (macro FPR)",
        ),
    ),
    protocol={
        "models": list(EXP1_MODEL_IDS),
        "model_note": (
            "The rule model is the baseline package's transparent keyword/regex "
            "detector. The three learned comparators span linear text, margin "
            "text and non-text metadata features."
        ),
        "split": "per-seed grouped synthetic train/validation/test",
        "selection": (
            "Validation macro-F1 selects one model per seed after calibration; "
            "the test split is scored only after the selection lock is written."
        ),
        "primary_metric": "test macro-F1",
        "secondary_metric": "test macro false-positive rate",
    },
)


EXP10 = ExperimentSpec(
    experiment_id="exp10-resource-constraints",
    title="Experiment 10 - Performance under resource constraints",
    hypothesis=(
        "Restricting inference to one compute thread will reduce throughput "
        "and increase latency for the two text classifiers."
    ),
    default_seeds=(101, 102, 103),
    quick_seeds=(101,),
    run_trial=run_experiment_10,
    order=10,
    comparisons=tuple(
        item
        for model_id in EXP10_MODEL_IDS
        for item in (
            (
                f"{model_id}:default-threads",
                f"{model_id}:one-thread",
                "throughput_rps",
                f"{model_id}: default threads minus one thread (throughput)",
            ),
            (
                f"{model_id}:default-threads",
                f"{model_id}:one-thread",
                "latency_p95_ms",
                f"{model_id}: default threads minus one thread (p95 latency)",
            ),
        )
    ),
    protocol={
        "models": list(EXP10_MODEL_IDS),
        "conditions": {
            "default-threads": "Library default thread pools.",
            "one-thread": "threadpoolctl limits all BLAS/OpenMP pools to one thread.",
        },
        "measurement": (
            "Eight repeated batch and per-record inference passes after one "
            "warm-up, plus tracemalloc peak allocation for a batch prediction."
        ),
        "primary_metric": "throughput records/second and p95 per-record latency",
        "limitations": (
            "In-process single-host measurement; it is not a concurrent service "
            "benchmark and does not include network or queueing effects."
        ),
    },
)
