"""Reproducible training CLI for the SentinelAI X ML pipeline.

The default ``gpu_standard`` profile preserves the full pre-registered baseline
matrix and four group-aware folds. The current estimators are CPU scikit-learn
models, so CUDA availability is recorded but GPU training is not claimed.

Examples::

    python -m ml_engine.training.train --profile cpu_dev --dry-run
    python -m ml_engine.training.train --profile cpu_dev --models rule-keyword-tfidf,logreg-tfidf
    python -m ml_engine.training.train --profile gpu_standard --run-id baseline-check
    python -m ml_engine.training.train --profile research_extended --tuning auto --n-trials 10
    python -m ml_engine.training.train --profile gpu_standard --resume --run-id baseline-check
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ml_engine.models.baseline.config import (
    default_experiment_config,
    load_experiment_config,
)
from ml_engine.models.baseline.experiment import ExperimentError
from ml_engine.training.checkpointing import CheckpointError
from ml_engine.training.pipeline import PipelineError, TrainingPipeline
from ml_engine.training.profiles import (
    CheckpointConfig,
    EarlyStoppingConfig,
    ProfileError,
    TrackingBackend,
    TrainingProfile,
    TuningConfig,
    default_training_profiles,
    get_training_profile,
    load_training_profile,
    load_training_profiles,
    profile_summary,
)
from ml_engine.training.tracking import TrackingError

DEFAULT_CONFIG = Path("ml_engine/models/baseline/configs/baseline_v1.json")


def _parse_model_ids(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def _resolve_profile(args: argparse.Namespace) -> TrainingProfile:
    if args.profile_file is not None:
        return load_training_profile(args.profile, path=args.profile_file)
    return get_training_profile(args.profile)


def _resolve_tuning(
    profile: TrainingProfile, args: argparse.Namespace
) -> TuningConfig:
    updates: dict[str, object] = {}
    if args.tuning is not None:
        updates["strategy"] = args.tuning
    if args.n_trials is not None:
        updates["n_trials"] = args.n_trials
    if args.tuning_timeout is not None:
        updates["timeout_seconds"] = args.tuning_timeout
    if not updates:
        return profile.tuning
    payload = profile.tuning.model_dump(mode="json")
    payload.update(updates)
    if payload.get("strategy") == "optuna" and int(payload.get("n_trials", 0)) < 1:
        payload["n_trials"] = 20
    return TuningConfig.model_validate(payload)


def _resolve_early_stopping(
    profile: TrainingProfile, args: argparse.Namespace
) -> EarlyStoppingConfig:
    updates: dict[str, object] = {}
    if args.no_early_stopping:
        updates["enabled"] = False
    if args.early_stopping_patience is not None:
        updates["patience"] = args.early_stopping_patience
        updates["enabled"] = True
    if not updates:
        return profile.early_stopping
    return EarlyStoppingConfig.model_validate(
        {**profile.early_stopping.model_dump(mode="json"), **updates}
    )


def _resolve_checkpointing(
    profile: TrainingProfile, args: argparse.Namespace
) -> CheckpointConfig:
    if not args.no_checkpoint:
        return profile.checkpointing
    return CheckpointConfig.model_validate(
        {**profile.checkpointing.model_dump(mode="json"), "enabled": False}
    )


def _list_profiles(path: Path | None) -> int:
    profiles = (
        load_training_profiles(path)
        if path is not None
        else default_training_profiles()
    )
    print(
        json.dumps(
            {
                "ok": True,
                "profiles": {
                    name: profile_summary(profile)
                    for name, profile in sorted(profiles.items())
                },
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Train reproducible SentinelAI X models with tracking and recovery."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="JSON experiment configuration; falls back to built-in defaults.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Root directory for experiment runs (profile default when omitted).",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        help="Local model registry JSON path (profile default when omitted).",
    )
    parser.add_argument(
        "--profile",
        default="gpu_standard",
        help="Training profile name or a name defined in --profile-file.",
    )
    parser.add_argument(
        "--profile-file",
        type=Path,
        help="Optional JSON file containing one or more training profiles.",
    )
    parser.add_argument(
        "--list-profiles",
        action="store_true",
        help="Print the available profiles and exit.",
    )
    parser.add_argument("--experiment-id", help="Override the experiment identifier.")
    parser.add_argument("--seed", type=int, help="Override the experiment and split seed.")
    parser.add_argument("--cv-folds", type=int, help="Maximum group-aware CV folds.")
    parser.add_argument(
        "--models",
        help="Comma-separated model IDs to run; default uses the profile selection.",
    )
    parser.add_argument(
        "--no-test",
        action="store_true",
        help="Stop after validation selection; do not touch the test split.",
    )
    parser.add_argument(
        "--no-register",
        action="store_true",
        help="Write artifacts and reports without updating the model registry.",
    )
    parser.add_argument(
        "--register",
        action="store_true",
        help="Force registry updates even when the profile disables them.",
    )
    parser.add_argument(
        "--allow-registry-replace",
        action="store_true",
        help="Allow replacing an identical model version only when provenance matches.",
    )
    parser.add_argument(
        "--tracking",
        choices=("auto", "local", "mlflow"),
        help="Experiment tracking backend (profile default when omitted).",
    )
    parser.add_argument(
        "--tuning",
        choices=("grid", "optuna", "auto"),
        help="Hyperparameter search strategy (profile default when omitted).",
    )
    parser.add_argument(
        "--n-trials",
        type=int,
        help="Maximum tuning trials; 0 means all configured candidates.",
    )
    parser.add_argument(
        "--tuning-timeout",
        type=float,
        help="Optional tuning timeout in seconds.",
    )
    parser.add_argument(
        "--early-stopping-patience",
        type=int,
        help="Patience for trial/model early stopping.",
    )
    parser.add_argument(
        "--no-early-stopping",
        action="store_true",
        help="Disable patience-based early stopping.",
    )
    parser.add_argument(
        "--no-checkpoint",
        action="store_true",
        help="Disable per-model checkpoints and resume support.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume the latest compatible incomplete run, or --run-id when supplied.",
    )
    parser.add_argument(
        "--run-id",
        help="Explicit run directory name; required with --resume to select a run.",
    )
    parser.add_argument(
        "--run-name",
        help="Deprecated alias for --run-id.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate the profile/config and print the plan without training.",
    )
    args = parser.parse_args(argv)

    if args.list_profiles:
        return _list_profiles(args.profile_file)
    if args.no_register and args.register:
        parser.error("--no-register and --register are mutually exclusive")

    try:
        profile = _resolve_profile(args)
    except (ProfileError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    if args.config.is_file():
        config = load_experiment_config(str(args.config))
    else:
        config = default_experiment_config()
    if args.experiment_id:
        config = config.model_copy(update={"experiment_id": args.experiment_id})

    try:
        tuning = _resolve_tuning(profile, args)
        early_stopping = _resolve_early_stopping(profile, args)
        checkpointing = _resolve_checkpointing(profile, args)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    register_models: bool | None = None
    if args.no_register:
        register_models = False
    elif args.register:
        register_models = True

    run_id = args.run_id or args.run_name
    if args.resume and run_id is None and not args.dry_run:
        # The pipeline will search for the latest compatible checkpoint.
        pass
    try:
        result = TrainingPipeline(
            profile=profile,
            config=config,
            output_root=args.output,
            registry_path=args.registry,
            tracking_backend=(
                TrackingBackend(args.tracking) if args.tracking else None
            ),
            tuning=tuning,
            early_stopping=early_stopping,
            checkpointing=checkpointing,
            evaluate_test=False if args.no_test else None,
            register_models=register_models,
            model_ids=_parse_model_ids(args.models),
            seed=args.seed,
            cv_folds=args.cv_folds,
            resume=args.resume,
            run_id=run_id,
            allow_registry_replace=args.allow_registry_replace,
            dry_run=args.dry_run,
        ).run()
    except (PipelineError, ExperimentError, TrackingError, CheckpointError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result.summary(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
