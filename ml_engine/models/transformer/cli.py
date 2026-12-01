"""CLI for the experimental transformer threat classifiers.

Examples:

    python -m ml_engine.models.transformer.cli --list-candidates
    python -m ml_engine.models.transformer.cli --check-runtime
    python -m ml_engine.models.transformer.cli --models distilbert-base-uncased
    python -m ml_engine.models.transformer.cli --verify-artifact PATH

The CLI never enables authorization behaviour: every artifact is advisory-only.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from ml_engine.models.transformer.artifacts import verify_transformer_artifact
from ml_engine.models.transformer.catalog import catalog_snapshot
from ml_engine.models.transformer.config import (
    TransformerExperimentConfig,
    default_experiment_config,
    load_experiment_config,
    write_experiment_config,
)
from ml_engine.models.transformer.dependencies import (
    TransformerDependencyError,
    is_available,
    runtime_versions,
)
from ml_engine.models.transformer.experiment import (
    DEFAULT_BASELINE_REPORT,
    DEFAULT_OUTPUT_ROOT,
    DEFAULT_TRANSFORMER_REGISTRY,
    TransformerExperimentError,
    run_transformer_experiment,
)


def _with_overrides(
    config: TransformerExperimentConfig,
    *,
    seed: int | None,
    epochs: int | None,
    batch_size: int | None,
    max_length: int | None,
    device: str | None,
    tuning_mode: str | None,
) -> TransformerExperimentConfig:
    updates: dict[str, object] = {}
    training_updates: dict[str, object] = {}
    if seed is not None:
        updates["seed"] = seed
        updates["preprocessing"] = config.preprocessing.model_copy(
            update={"seed": seed}
        )
        training_updates["seed"] = seed
    if epochs is not None:
        training_updates["epochs"] = epochs
    if batch_size is not None:
        training_updates["batch_size"] = batch_size
        training_updates["eval_batch_size"] = max(batch_size, 8)
    if max_length is not None:
        training_updates["max_length"] = max_length
    if device is not None:
        training_updates["device"] = device
    if tuning_mode is not None:
        training_updates["tuning_mode"] = tuning_mode
    if training_updates:
        updates["training"] = config.training.model_copy(update=training_updates)
    return config.model_copy(update=updates) if updates else config


def _print_json(value: object) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Fine-tune and evaluate advisory transformer threat classifiers on "
            "the approved synthetic corpus."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Optional JSON experiment config; defaults to the frozen built-in.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help="Root directory for experiment runs.",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_TRANSFORMER_REGISTRY,
        help="Local transformer registry JSON path.",
    )
    parser.add_argument(
        "--baseline-report",
        type=Path,
        default=DEFAULT_BASELINE_REPORT,
        help="Frozen baseline run.json used for comparison.",
    )
    parser.add_argument("--run-name", help="Explicit run directory name.")
    parser.add_argument("--seed", type=int, help="Override experiment and split seed.")
    parser.add_argument("--epochs", type=int, help="Override maximum epochs.")
    parser.add_argument("--batch-size", type=int, help="Override training batch size.")
    parser.add_argument("--max-length", type=int, help="Override tokenizer max length.")
    parser.add_argument(
        "--device", choices=("auto", "cpu", "cuda"), help="Override device."
    )
    parser.add_argument(
        "--tuning-mode",
        choices=("full", "partial", "lora"),
        help="Override the fine-tuning policy.",
    )
    parser.add_argument(
        "--models",
        help="Comma-separated candidate model IDs; default runs the shortlist.",
    )
    parser.add_argument(
        "--no-test",
        action="store_true",
        help="Stop after the validation selection lock; do not touch test data.",
    )
    parser.add_argument(
        "--no-register",
        action="store_true",
        help="Write artifacts and reports without updating the registry.",
    )
    parser.add_argument(
        "--allow-registry-replace",
        action="store_true",
        help="Allow replacing a version whose provenance is unchanged.",
    )
    parser.add_argument(
        "--write-config",
        type=Path,
        help="Write the resolved experiment config to this path and exit.",
    )
    parser.add_argument(
        "--list-candidates",
        action="store_true",
        help="Print the verified candidate catalogue and exit.",
    )
    parser.add_argument(
        "--check-runtime",
        action="store_true",
        help="Print runtime versions and exit.",
    )
    parser.add_argument(
        "--verify-artifact",
        type=Path,
        help="Verify checksums and the advisory boundary of one artifact.",
    )
    args = parser.parse_args(argv)

    base = load_experiment_config(args.config) if args.config else default_experiment_config()
    config = _with_overrides(
        base,
        seed=args.seed,
        epochs=args.epochs,
        batch_size=args.batch_size,
        max_length=args.max_length,
        device=args.device,
        tuning_mode=args.tuning_mode,
    )

    if args.write_config:
        write_experiment_config(config, args.write_config)
        print(f"wrote {args.write_config}")
        return 0
    if args.list_candidates:
        _print_json(
            {
                "config_fingerprint": config.fingerprint(),
                "candidates": catalog_snapshot(),
            }
        )
        return 0
    if args.check_runtime:
        versions = runtime_versions()
        versions["runtime_available"] = is_available()
        _print_json(versions)
        return 0 if is_available() else 1
    if args.verify_artifact:
        result = verify_transformer_artifact(args.verify_artifact)
        summary = {
            "ok": result["ok"],
            "errors": list(result["errors"]),
            "artifact_hash": result["artifact_hash"],
            "model_id": result["manifest"].model_id,
            "model_version": result["manifest"].model_version,
            "advisory_only": result["manifest"].advisory_only,
            "authorization_effect": result["manifest"].authorization_effect,
        }
        _print_json(summary)
        return 0 if result["ok"] else 1

    if not is_available():
        print(
            "The optional transformer runtime is unavailable. Install "
            "ml_engine/requirements-transformer.txt and a CPU PyTorch wheel.",
            file=sys.stderr,
        )
        return 1
    model_ids = (
        [item.strip() for item in args.models.split(",") if item.strip()]
        if args.models
        else None
    )
    try:
        result = run_transformer_experiment(
            config,
            output_root=args.output,
            registry_path=args.registry,
            evaluate_test=not args.no_test,
            register=not args.no_register,
            allow_registry_replace=args.allow_registry_replace,
            model_ids=model_ids,
            run_name=args.run_name,
            baseline_report=args.baseline_report,
        )
    except (TransformerDependencyError, TransformerExperimentError) as exc:
        print(f"transformer experiment failed: {exc}", file=sys.stderr)
        return 1
    selected = result.selection.get("selected_model_id")
    selected_result = next(
        (model for model in result.results if model.model_id == selected), None
    )
    _print_json(
        {
            "run_dir": str(result.run_dir),
            "config_hash": result.config_hash,
            "selected_model_id": selected,
            "selected_validation_macro_f1": (
                selected_result.validation_metrics.get("f1_macro")
                if selected_result
                else None
            ),
            "selected_test_macro_f1": (
                selected_result.test_metrics.get("f1_macro")
                if selected_result and selected_result.test_metrics
                else None
            ),
            "models_evaluated": len(result.results),
            "failures": [item["model_id"] for item in result.failures],
            "registry_errors": list(result.registry_errors),
            "advisory_only": True,
            "authorization_effect": "none",
        }
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
