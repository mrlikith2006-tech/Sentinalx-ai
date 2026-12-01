"""Evaluate a frozen, hash-verified baseline artifact without retraining."""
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate a frozen SentinelAI X baseline artifact."
    )
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument(
        "--split",
        choices=("train", "validation", "test"),
        default="test",
        help="Split to evaluate; test is held out and must remain descriptive.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional directory for metrics.json, predictions.jsonl and evaluation.md.",
    )
    parser.add_argument("--calibration-bins", type=int, default=10)
    parser.add_argument("--latency-repeats", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        metrics = evaluate_saved_artifact(
            args.artifact,
            split=args.split,
            dataset=load_synthetic_dataset(),
            output_dir=args.output,
            calibration_bins=args.calibration_bins,
            latency_repeats=args.latency_repeats,
        )
    except ExperimentError as exc:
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
