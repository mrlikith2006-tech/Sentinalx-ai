"""Standalone group-aware tuning on the training split only.

This entry point never reads the validation or test labels for model selection.
It is useful for auditing a single model's search space before a full run.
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
from ml_engine.models.baseline.data import (
    fold_class_coverage,
    load_synthetic_dataset,
    make_group_folds,
)
from ml_engine.models.baseline.experiment import ExperimentError
from ml_engine.models.baseline.features import build_feature_bundle
from ml_engine.models.baseline.training import tune_model


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Tune one baseline model on the training split with group-aware CV."
    )
    parser.add_argument("--model-id", required=True)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("ml_engine/models/baseline/configs/baseline_v1.json"),
    )
    parser.add_argument("--cv-folds", type=int)
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON output path for fold coverage and CV results.",
    )
    args = parser.parse_args(argv)
    config = (
        load_experiment_config(str(args.config))
        if args.config.is_file()
        else default_experiment_config()
    )
    if args.cv_folds is not None:
        config = config.model_copy(update={"cv_folds": args.cv_folds})
    spec = next(
        (item for item in config.selected_models() if item.model_id == args.model_id),
        None,
    )
    if spec is None:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"unknown or disabled model id {args.model_id!r}",
                },
                indent=2,
            )
        )
        return 1
    try:
        dataset = load_synthetic_dataset(config.preprocessing)
        dataset.assert_isolated()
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
        tuning = tune_model(
            features,
            dataset.train.records,
            dataset.train.labels,
            folds,
            spec,
        )
    except ExperimentError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    payload = {
        "ok": True,
        "model_id": spec.model_id,
        "family": spec.family.value,
        "feature_set": spec.feature_set.value,
        "folds": {
            "n_splits": folds.n_splits,
            "warnings": list(folds.warnings),
            "coverage": fold_class_coverage(dataset.train.labels, folds),
        },
        "tuning": tuning.to_dict(),
        "test_split_accessed": False,
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "ok": True,
                "model_id": spec.model_id,
                "best_params": tuning.best_params,
                "cv_mean_macro_f1": tuning.cv_mean,
                "cv_std_macro_f1": tuning.cv_std,
                "n_candidates": tuning.n_candidates,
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
