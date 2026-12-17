"""Hyperparameter optimisation with optional Optuna and a local fallback.

Optuna is optional. ``auto`` uses Optuna when it is importable and otherwise
falls back to a deterministic, seed-shuffled evaluation of the configured grid.
``grid`` evaluates the configured parameter grid deterministically through the
same fold-local preprocessing path used by the baseline experiment.

All search and early stopping happens on the training split with group-aware,
fold-local feature preprocessing. The validation split is reserved for
calibration and the test split is never touched here.
"""
from __future__ import annotations

import hashlib
import itertools
import random
import time
import tracemalloc
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.metrics import f1_score

from ml_engine.models.baseline.config import ModelFamily, ModelSpec
from ml_engine.models.baseline.data import FoldAssignment
from ml_engine.models.baseline.features import FeatureBundle, build_feature_bundle
from ml_engine.models.baseline.training import (
    BalancedWeightClassifier,
    TuningResult,
    build_estimator,
    tune_model,
)
from ml_engine.training.profiles import (
    EarlyStoppingConfig,
    TuningConfig,
    TuningStrategy,
)
from ml_engine.training.schema import ProcessedRecord, stable_seed

OPTIMIZATION_SCHEMA_VERSION = "1.0.0"


class OptimizationError(RuntimeError):
    """Hyperparameter optimisation could not proceed."""


@dataclass(frozen=True)
class OptimizationResult(TuningResult):
    """A TuningResult plus reproducible search provenance."""

    strategy: str = "grid"
    backend: str = "sklearn_grid_search"
    trials: tuple[dict[str, Any], ...] = ()
    early_stopped: bool = False
    n_trials_requested: int = 0
    timeout_seconds: float | None = None
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload.update(
            {
                "optimization_schema_version": OPTIMIZATION_SCHEMA_VERSION,
                "strategy": self.strategy,
                "backend": self.backend,
                "trials": list(self.trials),
                "early_stopped": self.early_stopped,
                "n_trials_requested": self.n_trials_requested,
                "timeout_seconds": self.timeout_seconds,
                "fallback_reason": self.fallback_reason,
            }
        )
        return payload


class PatienceEarlyStopping:
    """Stop after ``patience`` evaluations without a meaningful improvement."""

    def __init__(self, config: EarlyStoppingConfig) -> None:
        self.config = config
        self.best_value: float | None = None
        self.best_iteration: int | None = None
        self.evaluations = 0
        self.stale = 0
        self.stopped = False

    def update(self, value: float) -> bool:
        self.evaluations += 1
        if not self.config.enabled:
            return False
        if self.best_value is None or self.config.improved(self.best_value, value):
            self.best_value = value
            self.best_iteration = self.evaluations
            self.stale = 0
            return False
        self.stale += 1
        self.stopped = self.stale >= self.config.patience
        return self.stopped

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.config.enabled,
            "patience": self.config.patience,
            "min_delta": self.config.min_delta,
            "monitor": self.config.monitor,
            "mode": self.config.mode,
            "best_value": self.best_value,
            "best_iteration": self.best_iteration,
            "evaluations": self.evaluations,
            "stale_evaluations": self.stale,
            "stopped": self.stopped,
        }


def _grid_candidates(param_grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    if not param_grid:
        return [{}]
    keys = sorted(param_grid)
    return [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(param_grid[key] for key in keys))
    ]


def _evaluate_candidate(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    folds: FoldAssignment,
    spec: ModelSpec,
    params: dict[str, Any],
) -> tuple[list[float], bool]:
    y = np.asarray(labels, dtype=object)
    scores: list[float] = []
    weighting_applied = True
    for fold in folds.folds:
        fold_train = [records[index] for index in fold.train_indices]
        fold_validation = [records[index] for index in fold.validation_indices]
        fold_features = build_feature_bundle(
            features.feature_set, features.config, fold_train
        )
        X_train = fold_features.transform(fold_train)
        X_validation = fold_features.transform(fold_validation)
        train_indices = np.asarray(fold.train_indices, dtype=int)
        validation_indices = np.asarray(fold.validation_indices, dtype=int)
        estimator = build_estimator(spec)
        if params:
            estimator.set_params(**params)
        wrapper = BalancedWeightClassifier(estimator)
        wrapper.fit(X_train, y[train_indices])
        predictions = wrapper.predict(X_validation)
        scores.append(
            float(
                f1_score(
                    y[validation_indices],
                    predictions,
                    average="macro",
                    zero_division=0,
                )
            )
        )
        weighting_applied = weighting_applied and bool(
            getattr(wrapper, "weighting_applied_", False)
        )
    return scores, weighting_applied


def _cv_feature_fit_manifest(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    folds: FoldAssignment,
) -> tuple[dict[str, Any], ...]:
    """Describe the feature pipelines fitted exclusively within CV folds."""
    manifests: list[dict[str, Any]] = []
    for fold in folds.folds:
        fold_train = [records[index] for index in fold.train_indices]
        fitted = build_feature_bundle(features.feature_set, features.config, fold_train)
        manifests.append(
            {
                "fold": fold.index,
                "training_records": len(fold_train),
                "validation_records": len(fold.validation_indices),
                "training_groups": len(fold.train_groups),
                "validation_groups": len(fold.validation_groups),
                "feature_set": fitted.feature_set.value,
                "n_features": fitted.n_features,
                "tfidf_vocabulary_size": fitted.tfidf_vocabulary_size,
                "vocabulary_hash": fitted.vocabulary_hash,
                "fit_record_ids_sha256": hashlib.sha256(
                    "\n".join(record.record_id for record in fold_train).encode(
                        "utf-8"
                    )
                ).hexdigest(),
            }
        )
    return tuple(manifests)


def _fit_best(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    spec: ModelSpec,
    params: dict[str, Any],
) -> tuple[Any, bool]:
    X = features.transform(records)
    y = np.asarray(labels, dtype=object)
    estimator = build_estimator(spec)
    if params:
        estimator.set_params(**params)
    wrapper = BalancedWeightClassifier(estimator)
    wrapper.fit(X, y)
    return wrapper.estimator_, bool(getattr(wrapper, "weighting_applied_", False))


def _trial_row(
    index: int,
    params: dict[str, Any],
    scores: list[float],
    *,
    duration_seconds: float,
    state: str = "complete",
) -> dict[str, Any]:
    mean = float(np.mean(scores)) if scores else None
    std = float(np.std(scores)) if scores else None
    return {
        "trial": index,
        "params": params,
        "mean_test_score": mean,
        "std_test_score": std,
        "split_scores": scores,
        "state": state,
        "duration_seconds": round(duration_seconds, 6),
    }


def _rank_trials(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    complete = [item for item in trials if item.get("mean_test_score") is not None]
    ranked = sorted(
        complete,
        key=lambda item: (
            -float(item["mean_test_score"]),
            int(item["trial"]),
        ),
    )
    for rank, item in enumerate(ranked, start=1):
        item["rank_test_score"] = rank
    for item in trials:
        item.setdefault("rank_test_score", None)
    return trials


def _result_from_trials(
    *,
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    spec: ModelSpec,
    trials: list[dict[str, Any]],
    best_trial: dict[str, Any],
    strategy: str,
    backend: str,
    early_stopped: bool,
    n_trials_requested: int,
    timeout_seconds: float | None,
    fallback_reason: str | None,
    search_seconds: float,
    fit_peak_bytes: int,
    warnings: list[str],
    folds: FoldAssignment,
) -> OptimizationResult:
    estimator, weighting_applied = _fit_best(
        features, records, labels, spec, dict(best_trial["params"])
    )
    ranked = _rank_trials(trials)
    best = next(item for item in ranked if item["rank_test_score"] == 1)
    scores = [float(item) for item in best["split_scores"]]
    return OptimizationResult(
        estimator=estimator,
        best_params=dict(best["params"]),
        cv_mean=float(best["mean_test_score"]) if best["mean_test_score"] is not None else None,
        cv_std=float(best["std_test_score"]) if best["std_test_score"] is not None else None,
        cv_scores=tuple(scores),
        n_candidates=len([item for item in trials if item["state"] == "complete"]),
        n_splits=len(scores),
        weighting_applied=weighting_applied,
        fit_peak_bytes=int(fit_peak_bytes),
        search_seconds=float(search_seconds),
        cv_results=tuple(dict(item) for item in ranked),
        warnings=tuple(dict.fromkeys(warnings)),
        cv_feature_fits=_cv_feature_fit_manifest(features, records, folds),
        strategy=strategy,
        backend=backend,
        trials=tuple(dict(item) for item in ranked),
        early_stopped=early_stopped,
        n_trials_requested=n_trials_requested,
        timeout_seconds=timeout_seconds,
        fallback_reason=fallback_reason,
    )


def _optimize_local(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    folds: FoldAssignment,
    spec: ModelSpec,
    *,
    tuning: TuningConfig,
    early_stopping: EarlyStoppingConfig,
    seed: int,
    fallback_reason: str | None = None,
) -> OptimizationResult:
    candidates = _grid_candidates(spec.param_grid)
    if tuning.n_trials > 0 and tuning.n_trials < len(candidates):
        shuffled = list(candidates)
        random.Random(seed).shuffle(shuffled)
        candidates = shuffled[: tuning.n_trials]
    elif tuning.n_trials > 0:
        # Deterministic order for a full grid is easier to audit than a shuffle.
        candidates = candidates[: tuning.n_trials]
    warnings: list[str] = []
    if fallback_reason:
        warnings.append(fallback_reason)
    if tuning.n_trials > 0 and tuning.n_trials < len(_grid_candidates(spec.param_grid)):
        warnings.append(
            f"local search evaluated {len(candidates)} of "
            f"{len(_grid_candidates(spec.param_grid))} configured candidates"
        )
    early = PatienceEarlyStopping(early_stopping)
    trials: list[dict[str, Any]] = []
    best_trial: dict[str, Any] | None = None
    start = time.perf_counter()
    tracemalloc.start()
    for index, params in enumerate(candidates, start=1):
        elapsed = time.perf_counter() - start
        if tuning.timeout_seconds is not None and elapsed >= tuning.timeout_seconds:
            warnings.append(
                f"search stopped after {tuning.timeout_seconds:.1f}s timeout"
            )
            break
        candidate_start = time.perf_counter()
        scores, _ = _evaluate_candidate(
            features, records, labels, folds, spec, params
        )
        row = _trial_row(
            index,
            params,
            scores,
            duration_seconds=time.perf_counter() - candidate_start,
        )
        trials.append(row)
        if row["mean_test_score"] is not None:
            if best_trial is None or row["mean_test_score"] > best_trial["mean_test_score"]:
                best_trial = row
            if early.update(float(row["mean_test_score"])):
                warnings.append(
                    f"early stopping after {early.config.patience} trials without "
                    f"improvement in {early.config.monitor}"
                )
                break
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if not trials or best_trial is None:
        raise OptimizationError(
            f"no candidate could be evaluated for {spec.model_id}"
        )
    return _result_from_trials(
        features=features,
        records=records,
        labels=labels,
        spec=spec,
        trials=trials,
        best_trial=best_trial,
        strategy="local_grid",
        backend="local",
        early_stopped=early.stopped,
        n_trials_requested=tuning.n_trials,
        timeout_seconds=tuning.timeout_seconds,
        fallback_reason=fallback_reason,
        search_seconds=time.perf_counter() - start,
        fit_peak_bytes=peak,
        warnings=warnings,
        folds=folds,
    )


def _optimize_optuna(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    folds: FoldAssignment,
    spec: ModelSpec,
    *,
    tuning: TuningConfig,
    early_stopping: EarlyStoppingConfig,
    seed: int,
) -> OptimizationResult:
    try:
        import optuna
    except ImportError:
        return _optimize_local(
            features,
            records,
            labels,
            folds,
            spec,
            tuning=tuning,
            early_stopping=early_stopping,
            seed=seed,
            fallback_reason="optuna is not installed; deterministic local search used",
        )
    except Exception as exc:  # noqa: BLE001 - optional dependency
        return _optimize_local(
            features,
            records,
            labels,
            folds,
            spec,
            tuning=tuning,
            early_stopping=early_stopping,
            seed=seed,
            fallback_reason=(
                f"optuna import failed: {type(exc).__name__}; local search used"
            ),
        )

    n_trials = tuning.n_trials or max(1, len(_grid_candidates(spec.param_grid)))
    sampler = optuna.samplers.TPESampler(seed=seed)
    study = optuna.create_study(direction=tuning.direction, sampler=sampler)
    early = PatienceEarlyStopping(early_stopping)
    trials: list[dict[str, Any]] = []
    best_trial: dict[str, Any] | None = None
    warnings: list[str] = []
    start = time.perf_counter()
    tracemalloc.start()
    timed_out = False
    choices = {key: list(values) for key, values in spec.param_grid.items()}
    for index in range(1, n_trials + 1):
        elapsed = time.perf_counter() - start
        if tuning.timeout_seconds is not None and elapsed >= tuning.timeout_seconds:
            timed_out = True
            warnings.append(
                f"search stopped after {tuning.timeout_seconds:.1f}s timeout"
            )
            break
        trial = study.ask()
        params = {
            key: choices[key][
                trial.suggest_categorical(f"{key}__index", list(range(len(choices[key]))))
            ]
            for key in sorted(choices)
        }
        candidate_start = time.perf_counter()
        try:
            scores, _ = _evaluate_candidate(
                features, records, labels, folds, spec, params
            )
            mean = float(np.mean(scores)) if scores else 0.0
            study.tell(trial, mean)
            row = _trial_row(
                index,
                params,
                scores,
                duration_seconds=time.perf_counter() - candidate_start,
            )
        except Exception as exc:  # noqa: BLE001 - one trial must not abort the study
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
            row = _trial_row(
                index,
                params,
                [],
                duration_seconds=time.perf_counter() - candidate_start,
                state=f"failed:{type(exc).__name__}",
            )
            warnings.append(f"trial {index} failed: {type(exc).__name__}: {exc}")
        trials.append(row)
        if row["mean_test_score"] is not None:
            if best_trial is None or row["mean_test_score"] > best_trial["mean_test_score"]:
                best_trial = row
            if early.update(float(row["mean_test_score"])):
                warnings.append(
                    f"early stopping after {early.config.patience} trials without "
                    f"improvement in {early.config.monitor}"
                )
                break
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if not trials or best_trial is None:
        raise OptimizationError(
            f"no Optuna trial could be evaluated for {spec.model_id}"
        )
    if timed_out:
        warnings.append("Optuna study was stopped by the configured timeout")
    return _result_from_trials(
        features=features,
        records=records,
        labels=labels,
        spec=spec,
        trials=trials,
        best_trial=best_trial,
        strategy="optuna",
        backend="optuna",
        early_stopped=early.stopped,
        n_trials_requested=n_trials,
        timeout_seconds=tuning.timeout_seconds,
        fallback_reason=None,
        search_seconds=time.perf_counter() - start,
        fit_peak_bytes=peak,
        warnings=warnings,
        folds=folds,
    )


def optimize_model(
    features: FeatureBundle,
    records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
    labels: tuple[str, ...] | list[str],
    folds: FoldAssignment,
    spec: ModelSpec,
    *,
    tuning: TuningConfig,
    early_stopping: EarlyStoppingConfig | None = None,
    seed: int = 42,
) -> OptimizationResult:
    """Tune one model on the training split only."""
    resolved_early = early_stopping or EarlyStoppingConfig()
    if spec.family is ModelFamily.RULE_BASED:
        base = tune_model(features, records, labels, folds, spec)
        return OptimizationResult(
            estimator=base.estimator,
            best_params=dict(base.best_params),
            cv_mean=base.cv_mean,
            cv_std=base.cv_std,
            cv_scores=base.cv_scores,
            n_candidates=base.n_candidates,
            n_splits=base.n_splits,
            weighting_applied=base.weighting_applied,
            fit_peak_bytes=base.fit_peak_bytes,
            search_seconds=base.search_seconds,
            cv_results=base.cv_results,
            warnings=base.warnings,
            cv_feature_fits=base.cv_feature_fits,
            strategy="none",
            backend="rule_based",
            trials=(),
            early_stopped=False,
            n_trials_requested=0,
            timeout_seconds=None,
            fallback_reason=None,
        )
    if tuning.strategy is TuningStrategy.GRID:
        base = tune_model(features, records, labels, folds, spec)
        return OptimizationResult(
            estimator=base.estimator,
            best_params=dict(base.best_params),
            cv_mean=base.cv_mean,
            cv_std=base.cv_std,
            cv_scores=base.cv_scores,
            n_candidates=base.n_candidates,
            n_splits=base.n_splits,
            weighting_applied=base.weighting_applied,
            fit_peak_bytes=base.fit_peak_bytes,
            search_seconds=base.search_seconds,
            cv_results=base.cv_results,
            warnings=base.warnings,
            cv_feature_fits=base.cv_feature_fits,
            strategy="grid",
            backend="sklearn_grid_search",
            trials=tuple(dict(item) for item in base.cv_results),
            early_stopped=False,
            n_trials_requested=base.n_candidates,
            timeout_seconds=None,
            fallback_reason=None,
        )
    sampler_seed = (
        tuning.sampler_seed
        if tuning.sampler_seed is not None
        else stable_seed(seed, spec.model_id, "tuning")
    )
    if tuning.strategy is TuningStrategy.AUTO:
        try:
            import importlib.util

            has_optuna = importlib.util.find_spec("optuna") is not None
        except (ImportError, ValueError):
            has_optuna = False
        if not has_optuna:
            return _optimize_local(
                features,
                records,
                labels,
                folds,
                spec,
                tuning=tuning,
                early_stopping=resolved_early,
                seed=sampler_seed,
                fallback_reason=(
                    "optuna is not installed; deterministic local search used"
                ),
            )
    return _optimize_optuna(
        features,
        records,
        labels,
        folds,
        spec,
        tuning=tuning,
        early_stopping=resolved_early,
        seed=sampler_seed,
    )


class TrackingTuner:
    """Callable tuner that records per-model optimisation provenance."""

    def __init__(
        self,
        *,
        tuning: TuningConfig,
        early_stopping: EarlyStoppingConfig,
        seed: int,
    ) -> None:
        self.tuning = tuning
        self.early_stopping = early_stopping
        self.seed = seed
        self.history: dict[str, OptimizationResult] = {}

    def __call__(
        self,
        features: FeatureBundle,
        records: tuple[ProcessedRecord, ...] | list[ProcessedRecord],
        labels: tuple[str, ...] | list[str],
        folds: FoldAssignment,
        spec: ModelSpec,
    ) -> OptimizationResult:
        result = optimize_model(
            features,
            records,
            labels,
            folds,
            spec,
            tuning=self.tuning,
            early_stopping=self.early_stopping,
            seed=self.seed,
        )
        self.history[spec.model_id] = result
        return result
