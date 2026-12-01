"""CLI entry point for the reproducible defensive baseline experiment."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ml_engine.models.baseline.config import (
    ExperimentConfig,
    default_experiment_config,
    load_experiment_config,
)
from ml_engine.models.baseline.experiment import (
    ExperimentError,
    run_baseline_experiment,
)

DEFAULT_CONFIG = Path("ml_engine/models/baseline/configs/baseline_v1.json")


def _with_overrides(
    config: ExperimentConfig,
    *,
    seed: int | None,
    cv_folds: int | None,
) -> ExperimentConfig:
    updates: dict[str, object] = {}
    if seed is not None:
        updates["seed"] = seed
        updates["preprocessing"] = config.preprocessing.model_copy(
            update={"seed": seed}
        )
    if cv_folds is not None:
        updates["cv_folds"] = cv_folds
    return config.model_copy(update=updates) if updates else config


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Train and evaluate reproducible SentinelAI X baseline models."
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
        default=Path("ml_engine/experiments"),
        help="Root directory for experiment runs.",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=Path("ml_engine/models/registry.json"),
        help="Local model registry JSON path.",
    )
    parser.add_argument("--experiment-id", help="Override the experiment identifier.")
    parser.add_argument("--seed", type=int, help="Override the experiment and split seed.")
    parser.add_argument("--cv-folds", type=int, help="Maximum group-aware CV folds.")
    parser.add_argument(
        "--models",
        help="Comma-separated model IDs to run; default runs the configured matrix.",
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
        "--allow-registry-replace",
        action="store_true",
        help="Allow replacing an identical model version only when provenance matches.",
    )
    parser.add_argument("--run-name", help="Explicit run directory name.")
    args = parser.parse_args(argv)

    if args.config.is_file():
        config = load_experiment_config(str(args.config))
    else:
        config = default_experiment_config()
    if args.experiment_id:
        config = config.model_copy(update={"experiment_id": args.experiment_id})
    config = _with_overrides(
        config,
        seed=args.seed,
        cv_folds=args.cv_folds,
    )
    model_ids = (
        [item.strip() for item in args.models.split(",") if item.strip()]
        if args.models
        else None
    )
    try:
        result = run_baseline_experiment(
            config,
            output_root=args.output,
            registry_path=args.registry,
            evaluate_test=not args.no_test,
            register=not args.no_register,
            allow_registry_replace=args.allow_registry_replace,
            model_ids=model_ids,
            run_name=args.run_name,
        )
    except ExperimentError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    selected = next(
        (
            item
            for item in result.results
            if item.spec.model_id == result.selection.get("selected_model_id")
        ),
        None,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "run_dir": str(result.run_dir),
                "selected_model_id": result.selection.get("selected_model_id"),
                "selected_validation_macro_f1": (
                    selected.validation_metrics.get("f1_macro") if selected else None
                ),
                "selected_test_macro_f1": (
                    selected.test_metrics.get("f1_macro")
                    if selected and selected.test_metrics
                    else None
                ),
                "models_evaluated": [item.spec.model_id for item in result.results],
                "failures": [item["model_id"] for item in result.failures],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
