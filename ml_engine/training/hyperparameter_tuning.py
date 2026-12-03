"""Standalone hyperparameter tuning on the training split only.

This entry point never reads validation or test labels for model selection. It
uses the same group-aware folds and model factories as the baseline experiment,
with optional Optuna search and a deterministic local fallback.

Examples::

    python -m ml_engine.training.hyperparameter_tuning --model-id logreg-tfidf
    python -m ml_engine.training.hyperparameter_tuning --profile research_extended \
        --model-id logreg-combined --tuning auto --n-trials 10
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ml_engine.models.baseline.config import (
    default_experiment_config,
    load_experiment_config,
)
from ml_engine.models.baseline.data import (
    fold_class_coverage,
    load_synthetic_dataset,
    make_group_folds,
)
from ml_engine.models.baseline.experiment import ExperimentError
from ml_engine.models.baseline.features import build_feature_bundle
from ml_engine.training.optimization import (
    OptimizationError,
    OptimizationResult,
    optimize_model,
)
from ml_engine.training.profiles import (
    EarlyStoppingConfig,
    ProfileError,
    TrackingBackend,
    TrainingProfile,
    TuningConfig,
    get_training_profile,
    load_training_profile,
)
from ml_engine.training.tracking import (
    ExperimentTracker,
    TrackingError,
    tracker_summary,
)


def _parse_model_ids(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def _resolve_tuning(
    profile: TrainingProfile, args: argparse.Namespace
) -> TuningConfig:
    updates: dict[str, Any] = {}
    if args.tuning is not None:
        updates["strategy"] = args.tuning
    if args.n_trials is not None:
        updates["n_trials"] = args.n_trials
    if args.tuning_timeout is not None:
        updates["timeout_seconds"] = args.tuning_timeout
    payload = profile.tuning.model_dump(mode="json")
    payload.update(updates)
    if payload.get("strategy") == "optuna" and int(payload.get("n_trials", 0)) < 1:
        payload["n_trials"] = 20
    return TuningConfig.model_validate(payload)


def _resolve_early_stopping(
    profile: TrainingProfile, args: argparse.Namespace
) -> EarlyStoppingConfig:
    updates: dict[str, Any] = {}
    if args.no_early_stopping:
        updates["enabled"] = False
    if args.early_stopping_patience is not None:
        updates["patience"] = args.early_stopping_patience
        updates["enabled"] = True
    return EarlyStoppingConfig.model_validate(
        {**profile.early_stopping.model_dump(mode="json"), **updates}
    )


def _optimization_payload(result: OptimizationResult) -> dict[str, Any]:
    payload = result.to_dict()
    payload["strategy"] = result.strategy
    payload["backend"] = result.backend
    payload["early_stopped"] = result.early_stopped
    payload["fallback_reason"] = result.fallback_reason
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Tune one or more baseline models on the training split with "
            "group-aware CV."
        )
    )
    parser.add_argument("--model-id", help="Model ID to tune.")
    parser.add_argument(
        "--models",
        help="Comma-separated model IDs to tune (alternative to --model-id).",
    )
    parser.add_argument(
        "--all-models",
        action="store_true",
        help="Tune every enabled model in the configuration.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("ml_engine/models/baseline/configs/baseline_v1.json"),
    )
    parser.add_argument(
        "--profile",
        default="gpu_standard",
        help="Training profile that supplies the default tuning budget.",
    )
    parser.add_argument(
        "--profile-file",
        type=Path,
        help="Optional JSON file containing one or more training profiles.",
    )
    parser.add_argument("--cv-folds", type=int)
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--tuning",
        choices=("grid", "optuna", "auto"),
        help="Search strategy (profile default when omitted).",
    )
    parser.add_argument("--n-trials", type=int)
    parser.add_argument("--tuning-timeout", type=float)
    parser.add_argument("--early-stopping-patience", type=int)
    parser.add_argument("--no-early-stopping", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON output path for folds, trials and results.",
    )
    parser.add_argument(
        "--tracking",
        choices=("auto", "local", "mlflow"),
        help="Optional experiment tracking backend.",
    )
    parser.add_argument(
        "--tracking-dir",
        type=Path,
        help="Optional local tracking directory; defaults next to --output.",
    )
    args = parser.parse_args(argv)

    try:
        profile = (
            load_training_profile(args.profile, path=args.profile_file)
            if args.profile_file is not None
            else get_training_profile(args.profile)
        )
    except (ProfileError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    config = (
        load_experiment_config(str(args.config))
        if args.config.is_file()
        else default_experiment_config()
    )
    seed = args.seed if args.seed is not None else profile.seed
    if seed is not None and seed != config.seed:
        config = config.model_copy(
            update={
                "seed": seed,
                "preprocessing": config.preprocessing.model_copy(
                    update={"seed": seed}
                ),
            }
        )
    cv_folds = args.cv_folds if args.cv_folds is not None else profile.cv_folds
    if cv_folds is not None and cv_folds != config.cv_folds:
        config = config.model_copy(update={"cv_folds": cv_folds})

    try:
        tuning = _resolve_tuning(profile, args)
        early_stopping = _resolve_early_stopping(profile, args)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    requested = _parse_model_ids(args.models)
    if args.model_id:
        if requested is not None:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "--model-id and --models are mutually exclusive",
                    },
                    indent=2,
                )
            )
            return 1
        requested = [args.model_id]
    if args.all_models:
        requested = [spec.model_id for spec in config.selected_models()]
    if not requested:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "one of --model-id, --models or --all-models is required",
                },
                indent=2,
            )
        )
        return 1
    specs_by_id = {spec.model_id: spec for spec in config.selected_models()}
    unknown = sorted(set(requested) - set(specs_by_id))
    if unknown:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "unknown or disabled model ids: " + ", ".join(unknown),
                },
                indent=2,
            )
        )
        return 1

    tracker: ExperimentTracker | None = None
    try:
        dataset = load_synthetic_dataset(config.preprocessing)
        dataset.assert_isolated()
        models: dict[str, Any] = {}
        optimization_results: dict[str, OptimizationResult] = {}
        for model_id in requested:
            spec = specs_by_id[model_id]
            features = build_feature_bundle(
                spec.feature_set,
                spec.feature_config(config.features),
                dataset.train.records,
            )
            folds = make_group_folds(
                dataset.train.labels,
                dataset.train.groups,
                max_splits=config.cv_folds,
                seed=config.seed,
            )
            result = optimize_model(
                features,
                dataset.train.records,
                dataset.train.labels,
                folds,
                spec,
                tuning=tuning,
                early_stopping=early_stopping,
                seed=config.seed,
            )
            optimization_results[model_id] = result
            models[model_id] = {
                "model_id": model_id,
                "family": spec.family.value,
                "feature_set": spec.feature_set.value,
                "folds": {
                    "n_splits": folds.n_splits,
                    "warnings": list(folds.warnings),
                    "coverage": fold_class_coverage(dataset.train.labels, folds),
                },
                "tuning": _optimization_payload(result),
            }

        payload: dict[str, Any] = {
            "ok": True,
            "profile": profile.name,
            "experiment_id": config.experiment_id,
            "seed": config.seed,
            "cv_folds": config.cv_folds,
            "tuning": tuning.model_dump(mode="json"),
            "early_stopping": early_stopping.model_dump(mode="json"),
            "models": models,
            "test_split_accessed": False,
            "dataset_reference": dataset.result.manifest.research_reference.model_dump(
                mode="json"
            ),
        }
        if len(requested) == 1:
            only = optimization_results[requested[0]]
            payload.update(
                {
                    "model_id": requested[0],
                    "family": specs_by_id[requested[0]].family.value,
                    "feature_set": specs_by_id[requested[0]].feature_set.value,
                    "best_params": only.best_params,
                    "cv_mean_macro_f1": only.cv_mean,
                    "cv_std_macro_f1": only.cv_std,
                    "n_candidates": only.n_candidates,
                    "strategy": only.strategy,
                    "backend": only.backend,
                    "early_stopped": only.early_stopped,
                }
            )
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            payload["output"] = str(args.output)

        if args.tracking is not None:
            tracking_dir = (
                args.tracking_dir
                if args.tracking_dir is not None
                else (args.output.parent if args.output else Path("ml_engine/experiments"))
                / "tuning_tracking"
            )
            tracker = ExperimentTracker.create(
                tracking_dir,
                backend=TrackingBackend(args.tracking),
                experiment_name="sentinelai-x-tuning",
                run_id=f"tuning-{profile.name}-{config.fingerprint()[7:15]}",
            )
            tracker.start(
                params={
                    "profile": profile.name,
                    "config_hash": config.fingerprint(),
                    "seed": config.seed,
                    "cv_folds": config.cv_folds,
                    "tuning": tuning.model_dump(mode="json"),
                    "model_ids": requested,
                },
                tags={"kind": "training_only_tuning"},
            )
            for model_id, result in optimization_results.items():
                tracker.log_metrics(
                    {
                        f"model.{model_id}.cv_mean_macro_f1": result.cv_mean,
                        f"model.{model_id}.cv_std_macro_f1": result.cv_std,
                    }
                )
            if args.output is not None and args.output.is_file():
                tracker.log_artifact(args.output, artifact_path="tuning")
            payload["tracking"] = tracker_summary(tracker)
            tracker.end("FINISHED")
    except (OptimizationError, ExperimentError, TrackingError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "profile": profile.name,
                "models": requested,
                "best_params": {
                    model_id: result.best_params
                    for model_id, result in optimization_results.items()
                },
                "cv_mean_macro_f1": {
                    model_id: result.cv_mean
                    for model_id, result in optimization_results.items()
                },
                "cv_std_macro_f1": {
                    model_id: result.cv_std
                    for model_id, result in optimization_results.items()
                },
                "n_candidates": {
                    model_id: result.n_candidates
                    for model_id, result in optimization_results.items()
                },
                "strategy": {
                    model_id: result.strategy
                    for model_id, result in optimization_results.items()
                },
                "backend": {
                    model_id: result.backend
                    for model_id, result in optimization_results.items()
                },
                "early_stopped": {
                    model_id: result.early_stopped
                    for model_id, result in optimization_results.items()
                },
                "test_split_accessed": False,
                "output": str(args.output) if args.output else None,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
