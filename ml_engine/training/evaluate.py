"""Evaluate frozen artifacts and generate automated evaluation reports.

Two modes are supported:

``--artifact``
    Evaluate one hash-verified artifact, preserving the original CLI contract.
``--run-dir``
    Evaluate every artifact in a completed run (or only the validation-selected
    model), verify the selection lock first, and write an aggregate report.

Evaluation never retrains or tunes. A test-split evaluation is descriptive and
must not be fed back into model selection.
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ml_engine.models.baseline.data import load_synthetic_dataset
from ml_engine.models.baseline.experiment import (
    ExperimentError,
    evaluate_saved_artifact,
    validate_selection_lock,
)
from ml_engine.training.profiles import TrackingBackend
from ml_engine.training.tracking import (
    ExperimentTracker,
    TrackingError,
    collect_hardware,
    collect_software_versions,
    tracker_summary,
)


def _metric(value: Any, digits: int = 6) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _render_markdown(metrics: dict[str, Any]) -> str:
    lines = [
        (f"# Artifact evaluation — {metrics.get('model_id')} "
        f"v{metrics.get('model_version')}"),
        "",
        f"- Split: `{metrics.get('split')}`",
        f"- Artifact hash: `{metrics.get('artifact_hash')}`",
        f"- Records: {metrics.get('n_samples')}",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    for key in (
        "accuracy",
        "precision_macro",
        "recall_macro",
        "f1_macro",
        "precision_weighted",
        "recall_weighted",
        "f1_weighted",
        "false_positive_rate_macro",
        "false_negative_rate_macro",
        "false_positive_rate_micro",
        "false_negative_rate_micro",
        "pr_auc_macro",
        "roc_auc_macro",
        "log_loss",
        "brier_score_multiclass",
    ):
        lines.append(f"| {key} | {_metric(metrics.get(key))} |")
    calibration = metrics.get("calibration", {})
    lines.extend(
        [
            f"| calibration_ece_top_label | {_metric(calibration.get('ece'))} |",
            (f"| calibration_ece_classwise_macro | "
            f"{_metric(calibration.get('ece_classwise_macro'))} |"),
            "",
            "## Confusion matrix",
            "",
            "```json",
            json.dumps(metrics.get("confusion_matrix"), indent=2, sort_keys=True),
            "```",
            "",
        ]
    )
    latency = metrics.get("latency", {})
    per_record = latency.get("per_record_ms", {})
    lines.extend(
        [
            "## Latency",
            "",
            f"- Mean per-record: {_metric(per_record.get('mean'))} ms",
            f"- p95 per-record: {_metric(per_record.get('p95'))} ms",
            f"- Throughput: {_metric(latency.get('throughput_records_per_second'))} records/s",
            "",
            ("This evaluation does not tune or retrain the artifact. Test output "
            "must not be fed back into model selection."),
            "",
        ]
    )
    return "\n".join(lines)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None


def _render_run_report(summary: dict[str, Any]) -> str:
    selection = summary.get("selection") or {}
    lines = [
        f"# Evaluation report — `{summary.get('run_id')}`",
        "",
        f"- Split: `{summary.get('split')}`",
        f"- Selection lock valid: {summary.get('selection_lock_valid')}",
        f"- Selected model (validation): `{selection.get('selected_model_id')}`",
        f"- Selection uses test metrics: {selection.get('selection_uses_test_metrics')}",
        (
            f"- Dataset: `{summary.get('dataset_reference', {}).get('dataset_id')}` "
            f"v{summary.get('dataset_reference', {}).get('version')}"
        ),
        f"- Dataset content hash: `{summary.get('dataset_reference', {}).get('content_hash')}`",
        "",
        "## Model metrics",
        "",
        "| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE | Mean latency (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model_id, metrics in summary.get("models", {}).items():
        calibration = metrics.get("calibration", {})
        latency = metrics.get("latency", {}).get("per_record_ms", {})
        lines.append(
            f"| `{model_id}` | {_metric(metrics.get('accuracy'))} | "
            f"{_metric(metrics.get('f1_macro'))} | "
            f"{_metric(metrics.get('false_positive_rate_macro'))} | "
            f"{_metric(metrics.get('false_negative_rate_macro'))} | "
            f"{_metric(metrics.get('pr_auc_macro'))} | "
            f"{_metric(metrics.get('roc_auc_macro'))} | "
            f"{_metric(calibration.get('ece'))} | "
            f"{_metric(latency.get('mean'))} |"
        )
    lines.extend(
        [
            "",
            "## Artifact identifiers",
            "",
            "| Model | Version | Artifact hash |",
            "|---|---|---|",
        ]
    )
    for model_id, metrics in summary.get("models", {}).items():
        lines.append(
            f"| `{model_id}` | {metrics.get('model_version')} | "
            f"`{metrics.get('artifact_hash')}` |"
        )
    lines.extend(
        [
            "",
            "## Test isolation",
            "",
            "- The selection lock was verified before evaluation.",
            "- No artifact was retrained, tuned or recalibrated.",
            "- Test metrics are descriptive and did not influence model selection.",
            "",
            "## Known limitations",
            "",
        ]
    )
    limitations = summary.get("known_limitations") or [
        "Evaluation uses the bundled synthetic dataset only."
    ]
    lines.extend(f"- {item}" for item in limitations)
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```powershell",
            (
                f"python -m ml_engine.training.evaluate --run-dir "
                f"{summary.get('run_dir')} --split {summary.get('split')}"
            ),
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def evaluate_run(
    run_dir: str | Path,
    *,
    split: str = "test",
    selected_only: bool = False,
    output_dir: str | Path | None = None,
    calibration_bins: int = 10,
    latency_repeats: int = 20,
    tracking_backend: TrackingBackend | str | None = None,
) -> dict[str, Any]:
    """Evaluate a run's artifacts and write an aggregate report."""
    if split not in {"train", "validation", "test"}:
        raise ExperimentError(f"unknown split {split!r}")
    root = Path(run_dir)
    if not root.is_dir():
        raise ExperimentError(f"run directory not found: {root}")
    selection_path = root / "selection.json"
    lock_path = root / "selection.lock"
    validate_selection_lock(selection_path, lock_path)
    selection = _read_json(selection_path)
    if selection is None:
        raise ExperimentError(f"invalid selection file: {selection_path}")
    selected_id = selection.get("selected_model_id")
    model_root = root / "models"
    if not model_root.is_dir():
        raise ExperimentError(f"run has no models directory: {model_root}")
    model_dirs = sorted(item for item in model_root.iterdir() if item.is_dir())
    if selected_only:
        model_dirs = [item for item in model_dirs if item.name == selected_id]
    if not model_dirs:
        raise ExperimentError("no artifacts matched the evaluation request")

    target = Path(output_dir) if output_dir is not None else root / "evaluation"
    target.mkdir(parents=True, exist_ok=True)
    dataset = load_synthetic_dataset()
    models: dict[str, Any] = {}
    for artifact_dir in model_dirs:
        model_target = target / artifact_dir.name
        metrics = evaluate_saved_artifact(
            artifact_dir,
            split=split,
            dataset=dataset,
            output_dir=model_target,
            calibration_bins=calibration_bins,
            latency_repeats=latency_repeats,
        )
        (model_target / "evaluation.md").write_text(
            _render_markdown(metrics), encoding="utf-8"
        )
        models[artifact_dir.name] = metrics

    run_payload = _read_json(root / "run.json") or {}
    config = run_payload.get("config") or {}
    limitations = list(config.get("limitations") or [])
    if not limitations:
        limitations = ["Evaluation uses the bundled synthetic dataset only."]
    summary: dict[str, Any] = {
        "ok": True,
        "run_id": root.name,
        "run_dir": str(root),
        "split": split,
        "selection": selection,
        "selection_lock_valid": True,
        "selection_uses_test_metrics": False,
        "selected_model_id": selected_id,
        "dataset_reference": run_payload.get("dataset_reference"),
        "models": models,
        "known_limitations": limitations,
        "test_isolation": {
            "selection_lock_verified": True,
            "retrained": False,
            "tuned": False,
            "test_metrics_descriptive_only": split == "test",
        },
    }

    if tracking_backend is not None:
        tracker = ExperimentTracker.create(
            target / "tracking",
            backend=tracking_backend,
            experiment_name="sentinelai-x-evaluation",
            run_id=f"{root.name}-evaluation",
        )
        tracker.start(
            params={
                "run_id": root.name,
                "split": split,
                "selected_only": selected_only,
                "software": collect_software_versions(),
                "hardware": collect_hardware(),
            },
            tags={
                "kind": "artifact_evaluation",
                "selection_lock_valid": "true",
            },
        )
        for model_id, metrics in models.items():
            tracker.log_metrics(
                {
                    f"model.{model_id}.accuracy": metrics.get("accuracy"),
                    f"model.{model_id}.f1_macro": metrics.get("f1_macro"),
                    f"model.{model_id}.log_loss": metrics.get("log_loss"),
                }
            )
        summary["tracking"] = tracker_summary(tracker)
        tracker.end("FINISHED")

    summary_path = target / "evaluation_summary.json"
    report_path = target / "evaluation_report.md"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    report_path.write_text(_render_run_report(summary), encoding="utf-8")
    summary["summary_path"] = str(summary_path)
    summary["report_path"] = str(report_path)
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate frozen SentinelAI X baseline artifacts."
    )
    parser.add_argument("--artifact", type=Path, help="One frozen artifact directory.")
    parser.add_argument(
        "--run-dir",
        type=Path,
        help="Completed run directory containing models/ and selection.json.",
    )
    parser.add_argument(
        "--selected-only",
        action="store_true",
        help="With --run-dir, evaluate only the validation-selected model.",
    )
    parser.add_argument(
        "--split",
        choices=("train", "validation", "test"),
        default="test",
        help="Split to evaluate; test is held out and must remain descriptive.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional directory for metrics, predictions and reports.",
    )
    parser.add_argument("--calibration-bins", type=int, default=10)
    parser.add_argument("--latency-repeats", type=int, default=20)
    parser.add_argument(
        "--tracking",
        choices=("auto", "local", "mlflow"),
        help="Optional evaluation tracking backend.",
    )
    args = parser.parse_args(argv)
    if args.artifact is None and args.run_dir is None:
        parser.error("one of --artifact or --run-dir is required")
    if args.artifact is not None and args.run_dir is not None:
        parser.error("--artifact and --run-dir are mutually exclusive")
    try:
        if args.run_dir is not None:
            summary = evaluate_run(
                args.run_dir,
                split=args.split,
                selected_only=args.selected_only,
                output_dir=args.output,
                calibration_bins=args.calibration_bins,
                latency_repeats=args.latency_repeats,
                tracking_backend=(
                    TrackingBackend(args.tracking) if args.tracking else None
                ),
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "run_id": summary["run_id"],
                        "split": summary["split"],
                        "selected_model_id": summary["selected_model_id"],
                        "models_evaluated": sorted(summary["models"]),
                        "summary": summary.get("summary_path"),
                        "report": summary.get("report_path"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        metrics = evaluate_saved_artifact(
            args.artifact,
            split=args.split,
            dataset=load_synthetic_dataset(),
            output_dir=args.output,
            calibration_bins=args.calibration_bins,
            latency_repeats=args.latency_repeats,
        )
    except (ExperimentError, TrackingError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    if args.output is not None:
        target = Path(args.output)
        target.mkdir(parents=True, exist_ok=True)
        (target / "evaluation.md").write_text(
            _render_markdown(metrics), encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "ok": True,
                "model_id": metrics.get("model_id"),
                "split": metrics.get("split"),
                "f1_macro": metrics.get("f1_macro"),
                "accuracy": metrics.get("accuracy"),
                "output": str(args.output) if args.output else None,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
