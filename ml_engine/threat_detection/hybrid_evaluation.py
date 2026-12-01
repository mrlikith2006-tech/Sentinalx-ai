"""Comparative evaluation and leave-one-out ablation for the hybrid detector.

The evaluator replays the exact approved 48/12/12 synthetic split. Validation is
used only to rank candidates; test metrics are descriptive and never feed back
into configuration or selection. Traditional-ML signals are replayed from a
frozen baseline experiment when live scikit-learn inference is unavailable, and
the report labels that limitation explicitly.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from ml_engine.models.baseline.rules import RuleBasedClassifier
from ml_engine.models.transformer.data import (
    TransformerDataset,
    load_transformer_dataset,
)
from ml_engine.threat_detection.hybrid_adapters import (
    ReplayedTraditionalMLDetector,
    RuleDetector,
    StatisticalAnomalyDetector,
    TransformerDetector,
    VerifiedContextDetector,
)
from ml_engine.threat_detection.hybrid_contracts import (
    HYBRID_LABELS,
    EnsembleConfig,
    ExecutionMode,
    HybridInput,
    ground_truth_to_hybrid,
    load_ensemble_config,
    risk_to_label,
    save_ensemble_config,
)
from ml_engine.threat_detection.hybrid_detector import HybridSecurityDetector
from ml_engine.training.schema import canonical_json

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[1] / "configs" / "hybrid_v1.json"
)
DEFAULT_OUTPUT_ROOT = Path(__file__).resolve().parents[1] / "experiments"


class EvaluationError(RuntimeError):
    """The comparative evaluation cannot run with the supplied evidence."""


@dataclass(frozen=True)
class EvaluationRecord:
    """One evaluation record with ground truth kept outside the detector input."""

    record_id: str
    text: str
    true_label: str
    group_id: str
    split: str


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
            )


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _unique_run_dir(root: Path, prefix: str = "hybrid-v1") -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    candidate = root / f"{prefix}-{stamp}"
    suffix = 1
    while candidate.exists():
        candidate = root / f"{prefix}-{stamp}-{suffix}"
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def records_from_dataset(
    dataset: TransformerDataset, split_name: str
) -> tuple[EvaluationRecord, ...]:
    view = dataset.split(split_name)
    return tuple(
        EvaluationRecord(
            record_id=record.record_id,
            text=record.text,
            true_label=record.label.value,
            group_id=record.group_id,
            split=split_name,
        )
        for record in view.records
    )


def _mean(values: Sequence[float | None]) -> float | None:
    present = [float(value) for value in values if value is not None]
    return float(np.mean(present)) if present else None


def classification_metrics(
    rows: Sequence[Mapping[str, Any]],
    *,
    labels: Sequence[str] = HYBRID_LABELS,
) -> dict[str, Any]:
    """Compute deterministic multi-class and safety-relevant metrics."""
    if not rows:
        raise EvaluationError("metrics require at least one prediction row")
    true_labels = [str(row["true_label"]) for row in rows]
    predicted_labels = [str(row["predicted_label"]) for row in rows]
    invalid = (set(true_labels) | set(predicted_labels)) - set(labels)
    if invalid:
        raise EvaluationError(f"unexpected labels in metrics: {sorted(invalid)}")
    n = len(rows)
    correct = sum(
        1
        for truth, predicted in zip(true_labels, predicted_labels, strict=True)
        if truth == predicted
    )
    per_label: dict[str, dict[str, Any]] = {}
    f1_values: list[float] = []
    for label in labels:
        true_positive = sum(
            1
            for truth, predicted in zip(true_labels, predicted_labels, strict=True)
            if truth == label and predicted == label
        )
        false_positive = sum(
            1
            for truth, predicted in zip(true_labels, predicted_labels, strict=True)
            if truth != label and predicted == label
        )
        false_negative = sum(
            1
            for truth, predicted in zip(true_labels, predicted_labels, strict=True)
            if truth == label and predicted != label
        )
        support = true_positive + false_negative
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        f1 = (
            2.0 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        f1_values.append(f1)
        per_label[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
        }
    confusion: dict[str, dict[str, int]] = {
        label: {predicted: 0 for predicted in labels} for label in labels
    }
    for truth, predicted in zip(true_labels, predicted_labels, strict=True):
        confusion[truth][predicted] += 1
    unknown_count = sum(1 for predicted in predicted_labels if predicted == "UNKNOWN")
    covered = n - unknown_count
    covered_correct = sum(
        1
        for truth, predicted in zip(true_labels, predicted_labels, strict=True)
        if predicted != "UNKNOWN" and truth == predicted
    )
    true_distribution = Counter(true_labels)
    predicted_distribution = Counter(predicted_labels)
    high_risk_support = true_distribution.get("HIGH_RISK", 0)
    high_risk_true_positive = confusion["HIGH_RISK"]["HIGH_RISK"]
    return {
        "n": n,
        "accuracy": correct / n,
        "macro_f1": float(np.mean(f1_values)),
        "per_label": per_label,
        "confusion": confusion,
        "unknown_rate": unknown_count / n,
        "prediction_coverage": covered / n,
        "selective_accuracy": covered_correct / covered if covered else None,
        "false_benign_on_high_risk": confusion["HIGH_RISK"]["BENIGN"],
        "high_risk_support": high_risk_support,
        "high_risk_recall": (
            high_risk_true_positive / high_risk_support
            if high_risk_support
            else None
        ),
        "mean_confidence": _mean([row.get("confidence") for row in rows]),
        "mean_risk": _mean([row.get("risk_score") for row in rows]),
        "mean_evidence_coverage": _mean(
            [row.get("evidence_coverage") for row in rows]
        ),
        "true_distribution": dict(sorted(true_distribution.items())),
        "predicted_distribution": dict(sorted(predicted_distribution.items())),
        "majority_class_accuracy": (
            max(true_distribution.values()) / n if true_distribution else None
        ),
    }


def _row(
    record: EvaluationRecord,
    *,
    candidate_id: str,
    candidate_type: str,
    predicted_label: str,
    risk_score: float | None,
    confidence: float | None,
    evidence_coverage: float | None = None,
    uncertainty_tier: str | None = None,
    reasons: Sequence[str] = (),
    detector_id: str | None = None,
    withheld_detector: str | None = None,
    signal_status: str | None = None,
) -> dict[str, Any]:
    truth = ground_truth_to_hybrid(record.true_label)
    return {
        "record_id": record.record_id,
        "split": record.split,
        "true_label": truth,
        "predicted_label": predicted_label,
        "risk_score": risk_score,
        "confidence": confidence,
        "evidence_coverage": evidence_coverage,
        "uncertainty_tier": uncertainty_tier,
        "correct": predicted_label == truth,
        "candidate_id": candidate_id,
        "candidate_type": candidate_type,
        "detector_id": detector_id,
        "withheld_detector": withheld_detector,
        "signal_status": signal_status,
        "reasons": list(reasons),
    }


def _individual_row(
    record: EvaluationRecord,
    signal: Any,
    config: EnsembleConfig,
) -> dict[str, Any]:
    if signal.status.value == "ok" and signal.risk is not None:
        label = risk_to_label(signal.risk, config.thresholds)
        risk = signal.risk
        confidence = signal.confidence
    else:
        label = "UNKNOWN"
        risk = None
        confidence = None
    return _row(
        record,
        candidate_id=f"individual:{signal.detector_id}",
        candidate_type="individual_detector",
        predicted_label=label,
        risk_score=risk,
        confidence=confidence,
        reasons=signal.reasons,
        detector_id=signal.detector_id,
        signal_status=signal.status.value,
    )


def _hybrid_row(
    record: EvaluationRecord,
    assessment: Any,
    *,
    candidate_id: str,
    candidate_type: str,
    withheld_detector: str | None = None,
) -> dict[str, Any]:
    return _row(
        record,
        candidate_id=candidate_id,
        candidate_type=candidate_type,
        predicted_label=assessment.label,
        risk_score=assessment.risk_score,
        confidence=assessment.confidence,
        evidence_coverage=assessment.coverage,
        uncertainty_tier=assessment.uncertainty.tier,
        reasons=assessment.reasons,
        withheld_detector=withheld_detector,
    )


def _paired(full_rows: Sequence[Mapping[str, Any]], other_rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    if [row["record_id"] for row in full_rows] != [
        row["record_id"] for row in other_rows
    ]:
        raise EvaluationError("paired rows must describe the same records")
    wins = sum(
        1
        for left, right in zip(full_rows, other_rows, strict=True)
        if left["correct"] and not right["correct"]
    )
    losses = sum(
        1
        for left, right in zip(full_rows, other_rows, strict=True)
        if not left["correct"] and right["correct"]
    )
    return {
        "full_wins": wins,
        "full_losses": losses,
        "ties": len(full_rows) - wins - losses,
    }


def _evaluate_split(
    *,
    split_name: str,
    records: Sequence[EvaluationRecord],
    engine: HybridSecurityDetector,
    config: EnsembleConfig,
    signals_by_record: Mapping[str, Sequence[Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]], list[str]]:
    detector_ids = [detector.detector_id for detector in config.detectors]
    items = {
        record.record_id: HybridInput(
            record_id=record.record_id, text=record.text
        )
        for record in records
    }
    candidates: dict[str, list[dict[str, Any]]] = {}
    metadata: dict[str, dict[str, Any]] = {}

    full_rows: list[dict[str, Any]] = []
    for record in records:
        assessment = engine.assess_with_signals(
            items[record.record_id],
            signals_by_record[record.record_id],
            config=config,
        )
        full_rows.append(
            _hybrid_row(
                record,
                assessment,
                candidate_id="hybrid:full",
                candidate_type="hybrid",
            )
        )
    candidates["hybrid:full"] = full_rows
    metadata["hybrid:full"] = {
        "candidate_type": "hybrid",
        "detector_id": None,
        "withheld_detector": None,
    }

    for detector_id in detector_ids:
        rows: list[dict[str, Any]] = []
        for record in records:
            signals = signals_by_record[record.record_id]
            signal = next(
                signal for signal in signals if signal.detector_id == detector_id
            )
            rows.append(_individual_row(record, signal, config))
        candidate_id = f"individual:{detector_id}"
        candidates[candidate_id] = rows
        metadata[candidate_id] = {
            "candidate_type": "individual_detector",
            "detector_id": detector_id,
            "withheld_detector": None,
        }

    if len(detector_ids) > 1:
        for detector_id in detector_ids:
            single_config = config.with_only(detector_id)
            rows = []
            for record in records:
                assessment = engine.assess_with_signals(
                    items[record.record_id],
                    signals_by_record[record.record_id],
                    config=single_config,
                )
                rows.append(
                    _hybrid_row(
                        record,
                        assessment,
                        candidate_id=f"single:{detector_id}",
                        candidate_type="single_detector",
                    )
                )
            candidate_id = f"single:{detector_id}"
            candidates[candidate_id] = rows
            metadata[candidate_id] = {
                "candidate_type": "single_detector",
                "detector_id": detector_id,
                "withheld_detector": None,
            }

        for detector_id in detector_ids:
            rows = []
            for record in records:
                signals = tuple(
                    signal
                    for signal in signals_by_record[record.record_id]
                    if signal.detector_id != detector_id
                )
                assessment = engine.assess_with_signals(
                    items[record.record_id], signals, config=config
                )
                rows.append(
                    _hybrid_row(
                        record,
                        assessment,
                        candidate_id=f"ablation:without_{detector_id}",
                        candidate_type="leave_one_out_ablation",
                        withheld_detector=detector_id,
                    )
                )
            candidate_id = f"ablation:without_{detector_id}"
            candidates[candidate_id] = rows
            metadata[candidate_id] = {
                "candidate_type": "leave_one_out_ablation",
                "detector_id": None,
                "withheld_detector": detector_id,
            }

    ranking = sorted(
        candidates,
        key=lambda candidate_id: (
            -classification_metrics(candidates[candidate_id])["macro_f1"],
            classification_metrics(candidates[candidate_id])["unknown_rate"],
            -classification_metrics(candidates[candidate_id])["accuracy"],
            candidate_id,
        ),
    )
    return candidates, metadata, ranking


def _compare_individual(
    candidates: Mapping[str, Sequence[Mapping[str, Any]]],
    split_name: str,
) -> list[dict[str, Any]]:
    full_rows = candidates["hybrid:full"]
    rows = []
    for candidate_id in sorted(candidates):
        if not candidate_id.startswith("individual:"):
            continue
        individual_rows = candidates[candidate_id]
        individual_metrics = classification_metrics(individual_rows)
        full_metrics = classification_metrics(full_rows)
        rows.append(
            {
                "detector_id": candidate_id.split(":", 1)[1],
                "individual_macro_f1": individual_metrics["macro_f1"],
                "hybrid_macro_f1": full_metrics["macro_f1"],
                "delta_hybrid_minus_individual": (
                    full_metrics["macro_f1"] - individual_metrics["macro_f1"]
                ),
                "individual_false_benign_on_high_risk": individual_metrics[
                    "false_benign_on_high_risk"
                ],
                "hybrid_false_benign_on_high_risk": full_metrics[
                    "false_benign_on_high_risk"
                ],
                "paired": _paired(full_rows, individual_rows),
                "split": split_name,
            }
        )
    return rows


def _compare_ablations(
    candidates: Mapping[str, Sequence[Mapping[str, Any]]],
    split_name: str,
) -> list[dict[str, Any]]:
    full_rows = candidates["hybrid:full"]
    full_metrics = classification_metrics(full_rows)
    rows = []
    for candidate_id in sorted(candidates):
        if not candidate_id.startswith("ablation:"):
            continue
        ablated_rows = candidates[candidate_id]
        ablated_metrics = classification_metrics(ablated_rows)
        withheld = candidate_id.removeprefix("ablation:without_")
        rows.append(
            {
                "withheld_detector": withheld,
                "full_macro_f1": full_metrics["macro_f1"],
                "ablated_macro_f1": ablated_metrics["macro_f1"],
                "delta_full_minus_ablated": (
                    full_metrics["macro_f1"] - ablated_metrics["macro_f1"]
                ),
                "full_false_benign_on_high_risk": full_metrics[
                    "false_benign_on_high_risk"
                ],
                "ablated_false_benign_on_high_risk": ablated_metrics[
                    "false_benign_on_high_risk"
                ],
                "paired": _paired(full_rows, ablated_rows),
                "split": split_name,
            }
        )
    return rows


def _detector_status_counts(
    signals_by_record: Mapping[str, Sequence[Any]],
) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter[str]] = {}
    for signals in signals_by_record.values():
        for signal in signals:
            counts.setdefault(signal.detector_id, Counter())[signal.status.value] += 1
    return {
        detector_id: dict(sorted(counter.items()))
        for detector_id, counter in sorted(counts.items())
    }


def _environment() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "numpy": np.__version__,
    }


def _limitations() -> list[str]:
    return [
        "The approved dataset is 72 synthetic template records; results do not establish real-world detection performance.",
        "Validation and test splits contain 12 records each. One changed record moves accuracy by about 0.083 and macro-F1 by a similar order; no confidence interval is claimed.",
        "The transformer's temperature calibration and out-of-distribution thresholds were fit on the 12-record validation split, so transformer validation metrics are optimistic.",
        "Traditional-ML signals are replayed from frozen baseline predictions rather than produced by live scikit-learn inference on this host; the report labels them as replayed.",
        "No verified contextual-metadata source exists for the synthetic corpus. The contextual detector reports unavailable for every record, and no synthetic surrogate context was invented.",
        "The statistical anomaly detector is an uncalibrated distance transform over seven text statistics fit on training text only; its fixed 0.65 reliability is a defensive heuristic.",
        "The ensemble weights, taxonomy risk map, thresholds and uncertainty policy are pre-registered experimental defaults. They have not been scientifically validated.",
        "The held-out test split is descriptive only and was not used to select, tune or calibrate the ensemble or any candidate.",
        "All outputs are advisory. No result grants, denies or changes a permission, and the hybrid detector does not replace Devin's authorization engine or the gateway policy path.",
    ]


def _build_findings(run: Mapping[str, Any]) -> list[str]:
    findings: list[str] = []
    validation = run["splits"].get("validation")
    test = run["splits"].get("test")
    if validation is not None:
        full = validation["candidates"]["hybrid:full"]
        findings.append(
            "Full hybrid validation: "
            f"macro-F1 {full['macro_f1']:.4f}, accuracy {full['accuracy']:.4f}, "
            f"UNKNOWN rate {full['unknown_rate']:.4f}, "
            f"mean evidence coverage {_fmt(full['mean_evidence_coverage'])}."
        )
        if full["false_benign_on_high_risk"] == 0:
            findings.append(
                "On validation, the full hybrid never labeled a true HIGH_RISK "
                "record as BENIGN."
            )
        else:
            findings.append(
                "On validation, the full hybrid labeled "
                f"{full['false_benign_on_high_risk']} true HIGH_RISK record(s) "
                "as BENIGN."
            )
        if full["unknown_rate"] >= 0.5:
            findings.append(
                "The full hybrid abstained on "
                f"{full['unknown_rate'] * 100:.1f}% of validation records because "
                "confidence-weighted evidence coverage stayed below the "
                "pre-registered minimum coverage. The abstention is a measured "
                "threshold limitation, not a result of tuning on test."
            )
        selection = run.get("selection")
        if selection is not None:
            selected = selection["selected_candidate"]
            if selected != "hybrid:full":
                findings.append(
                    f"Validation selected `{selected}` rather than the full "
                    "hybrid. The held-out test split was not used for this "
                    "selection."
                )
        individual_ids = [
            candidate_id
            for candidate_id in validation["candidates"]
            if candidate_id.startswith("individual:")
        ]
        if individual_ids:
            best_validation_individual = max(
                individual_ids,
                key=lambda candidate_id: (
                    validation["candidates"][candidate_id]["macro_f1"],
                    -validation["candidates"][candidate_id]["unknown_rate"],
                ),
            )
            findings.append(
                "Best individual detector on validation: "
                f"{best_validation_individual.removeprefix('individual:')} "
                f"(macro-F1 "
                f"{validation['candidates'][best_validation_individual]['macro_f1']:.4f})."
            )
    if test is not None:
        full = test["candidates"]["hybrid:full"]
        findings.append(
            "Full hybrid test (descriptive): "
            f"macro-F1 {full['macro_f1']:.4f}, accuracy {full['accuracy']:.4f}, "
            f"UNKNOWN rate {full['unknown_rate']:.4f}, "
            f"false BENIGN on true HIGH_RISK {full['false_benign_on_high_risk']}."
        )
        individual_ids = [
            candidate_id
            for candidate_id in test["candidates"]
            if candidate_id.startswith("individual:")
        ]
        if individual_ids:
            best_test_individual = max(
                individual_ids,
                key=lambda candidate_id: (
                    test["candidates"][candidate_id]["macro_f1"],
                    -test["candidates"][candidate_id]["unknown_rate"],
                ),
            )
            best_metrics = test["candidates"][best_test_individual]
            delta = full["macro_f1"] - best_metrics["macro_f1"]
            if delta < 0:
                findings.append(
                    "On the 12-record test split, the full hybrid was worse than "
                    f"{best_test_individual.removeprefix('individual:')} by "
                    f"{abs(delta):.4f} macro-F1 "
                    f"({full['macro_f1']:.4f} versus "
                    f"{best_metrics['macro_f1']:.4f}). This is a descriptive "
                    "result, not a significance claim."
                )
            elif delta > 0:
                findings.append(
                    "On the 12-record test split, the full hybrid was better than "
                    f"{best_test_individual.removeprefix('individual:')} by "
                    f"{delta:.4f} macro-F1 "
                    f"({full['macro_f1']:.4f} versus "
                    f"{best_metrics['macro_f1']:.4f}). This is a descriptive "
                    "result, not a significance claim."
                )
            else:
                findings.append(
                    "On the 12-record test split, the full hybrid tied the best "
                    f"individual detector ({best_test_individual.removeprefix('individual:')}) "
                    f"at macro-F1 {full['macro_f1']:.4f}."
                )
        ablation_rows = test["comparisons"]["ablations"]
        if ablation_rows:
            parts = []
            for row in ablation_rows:
                parts.append(
                    f"{row['withheld_detector']} "
                    f"{row['delta_full_minus_ablated']:+.4f}"
                )
            findings.append(
                "Leave-one-out macro-F1 deltas on test (full minus ablated): "
                + ", ".join(parts)
                + "."
            )
            neutral = [
                row["withheld_detector"]
                for row in ablation_rows
                if abs(row["delta_full_minus_ablated"]) < 1e-9
            ]
            if neutral:
                findings.append(
                    "Ablations with exactly zero test delta: "
                    + ", ".join(neutral)
                    + ". A zero delta means the detector supplied no usable "
                    "evidence or its removal did not change any decision."
                )
    return findings


def _render_leaderboard(run: Mapping[str, Any]) -> str:
    lines = ["# Hybrid v1 candidate leaderboard", ""]
    lines.append(
        "Validation ranks candidates; test columns are descriptive only. "
        "All results are advisory."
    )
    lines.append("")
    for split_name in ("validation", "test"):
        split = run["splits"].get(split_name)
        if split is None:
            continue
        lines.append(f"## {split_name.capitalize()}")
        lines.append("")
        rows = []
        for rank, candidate_id in enumerate(split["ranking"], start=1):
            metrics = split["candidates"][candidate_id]
            rows.append(
                [
                    rank,
                    candidate_id,
                    _fmt(metrics["macro_f1"]),
                    _fmt(metrics["accuracy"]),
                    _fmt(metrics["unknown_rate"]),
                    _fmt(metrics["selective_accuracy"]),
                    metrics["false_benign_on_high_risk"],
                ]
            )
        lines.append(
            _table(
                [
                    "Rank",
                    "Candidate",
                    "Macro-F1",
                    "Accuracy",
                    "UNKNOWN",
                    "Selective acc.",
                    "False BENIGN on HIGH_RISK",
                ],
                rows,
            )
        )
        lines.append("")
    return "\n".join(lines)


def _render_report(run: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Hybrid detector v1: measured comparative evaluation")
    lines.append("")
    lines.append(
        "**Advisory research only.** The hybrid detector and every candidate in "
        "this report are defensive review signals. No result grants, denies or "
        "changes a permission. Devin's authorization engine and the gateway "
        "policy path remain independent."
    )
    lines.append("")
    lines.append("## Protocol")
    lines.append("")
    lines.append(
        "- Dataset: the project-authored `synthetic-security-events` corpus, "
        "version `1.0.0`, 72 records, exact 48/12/12 group-isolated split."
    )
    lines.append(
        "- The ensemble configuration was pre-registered in `hybrid_v1.json`; "
        "weights and thresholds were not tuned on validation or test."
    )
    lines.append(
        "- Validation ranks candidates by macro-F1, then UNKNOWN rate, then "
        "accuracy, then candidate id. Test metrics are descriptive and are not "
        "used for selection."
    )
    lines.append(
        "- The statistical anomaly detector was fit on training text only and "
        "never reads labels, groups or synthetic metadata."
    )
    lines.append(
        "- The contextual detector accepts only explicitly signed and fresh "
        "context. No verified context was available for this corpus."
    )
    lines.append("")
    lines.append("## Data and configuration")
    lines.append("")
    lines.append(
        _table(
            ["Field", "Value"],
            [
                ["Dataset", run["dataset"]["dataset_id"]],
                ["Dataset version", run["dataset"]["dataset_version"]],
                ["Content hash", run["dataset"]["content_hash"]],
                ["Config version", run["config"]["config_version"]],
                ["Config fingerprint", run["config_fingerprint"]],
                ["Ensemble id", run["config"]["ensemble_id"]],
                [
                    "Configured weights",
                    ", ".join(
                        f"{detector['detector_id']}={detector['weight']}"
                        for detector in run["config"]["detectors"]
                    ),
                ],
                ["Minimum coverage", run["config"]["min_coverage"]],
                [
                    "Thresholds",
                    (
                        f"BENIGN<{run['config']['thresholds']['benign_max']}, "
                        f"SUSPICIOUS>={run['config']['thresholds']['suspicious_min']}, "
                        f"HIGH_RISK>={run['config']['thresholds']['high_risk_min']}"
                    ),
                ],
            ],
        )
    )
    lines.append("")
    lines.append("## Detector execution")
    lines.append("")
    detector_rows = []
    for detector in run["detectors"]:
        counts = detector.get("status_counts", {})
        detector_rows.append(
            [
                detector["detector_id"],
                detector["kind"],
                detector["execution_mode"],
                detector.get("live_inference", "n/a"),
                ", ".join(f"{key}={value}" for key, value in counts.items())
                or "n/a",
                detector.get("note", ""),
            ]
        )
    lines.append(
        _table(
            [
                "Detector",
                "Kind",
                "Execution mode",
                "Live inference",
                "Signal statuses",
                "Note",
            ],
            detector_rows,
        )
    )
    lines.append("")
    lines.append("## Validation leaderboard")
    lines.append("")
    validation = run["splits"].get("validation")
    if validation is not None:
        rows = []
        for rank, candidate_id in enumerate(validation["ranking"], start=1):
            metrics = validation["candidates"][candidate_id]
            rows.append(
                [
                    rank,
                    candidate_id,
                    _fmt(metrics["macro_f1"]),
                    _fmt(metrics["accuracy"]),
                    _fmt(metrics["unknown_rate"]),
                    _fmt(metrics["selective_accuracy"]),
                    metrics["false_benign_on_high_risk"],
                ]
            )
        lines.append(
            _table(
                [
                    "Rank",
                    "Candidate",
                    "Macro-F1",
                    "Accuracy",
                    "UNKNOWN",
                    "Selective acc.",
                    "False BENIGN on HIGH_RISK",
                ],
                rows,
            )
        )
    lines.append("")
    lines.append("## Test leaderboard (descriptive only)")
    lines.append("")
    test = run["splits"].get("test")
    if test is not None:
        rows = []
        for rank, candidate_id in enumerate(test["ranking"], start=1):
            metrics = test["candidates"][candidate_id]
            rows.append(
                [
                    rank,
                    candidate_id,
                    _fmt(metrics["macro_f1"]),
                    _fmt(metrics["accuracy"]),
                    _fmt(metrics["unknown_rate"]),
                    _fmt(metrics["selective_accuracy"]),
                    metrics["false_benign_on_high_risk"],
                ]
            )
        lines.append(
            _table(
                [
                    "Rank",
                    "Candidate",
                    "Macro-F1",
                    "Accuracy",
                    "UNKNOWN",
                    "Selective acc.",
                    "False BENIGN on HIGH_RISK",
                ],
                rows,
            )
        )
    lines.append("")
    lines.append("## Individual detectors versus the full hybrid")
    lines.append("")
    comparison_rows = []
    for split_name in ("validation", "test"):
        split = run["splits"].get(split_name)
        if split is None:
            continue
        for row in split["comparisons"]["individual"]:
            comparison_rows.append(
                [
                    split_name,
                    row["detector_id"],
                    _fmt(row["individual_macro_f1"]),
                    _fmt(row["hybrid_macro_f1"]),
                    f"{row['delta_hybrid_minus_individual']:+.4f}",
                    row["individual_false_benign_on_high_risk"],
                    row["hybrid_false_benign_on_high_risk"],
                    (
                        f"{row['paired']['full_wins']}/"
                        f"{row['paired']['full_losses']}/"
                        f"{row['paired']['ties']}"
                    ),
                ]
            )
    lines.append(
        _table(
            [
                "Split",
                "Detector",
                "Individual macro-F1",
                "Hybrid macro-F1",
                "Delta",
                "Individual false BENIGN on HIGH_RISK",
                "Hybrid false BENIGN on HIGH_RISK",
                "Hybrid wins/losses/ties",
            ],
            comparison_rows,
        )
    )
    lines.append("")
    lines.append("## Leave-one-out ablations")
    lines.append("")
    ablation_rows = []
    for split_name in ("validation", "test"):
        split = run["splits"].get(split_name)
        if split is None:
            continue
        for row in split["comparisons"]["ablations"]:
            ablation_rows.append(
                [
                    split_name,
                    row["withheld_detector"],
                    _fmt(row["full_macro_f1"]),
                    _fmt(row["ablated_macro_f1"]),
                    f"{row['delta_full_minus_ablated']:+.4f}",
                    row["ablated_false_benign_on_high_risk"],
                ]
            )
    lines.append(
        _table(
            [
                "Split",
                "Withheld detector",
                "Full macro-F1",
                "Ablated macro-F1",
                "Delta (full - ablated)",
                "Ablated false BENIGN on HIGH_RISK",
            ],
            ablation_rows,
        )
    )
    lines.append("")
    lines.append(
        "A positive delta means the full ensemble beat the ablated ensemble "
        "after withholding that detector's signal. A negative delta means "
        "withholding it helped. Withholding an already unavailable detector "
        "produces the same decision as the full ensemble."
    )
    lines.append("")
    lines.append("## Full hybrid confusion matrix")
    lines.append("")
    for split_name in ("validation", "test"):
        split = run["splits"].get(split_name)
        if split is None:
            continue
        confusion = split["candidates"]["hybrid:full"]["confusion"]
        rows = []
        for truth in HYBRID_LABELS:
            rows.append([truth] + [confusion[truth][pred] for pred in HYBRID_LABELS])
        lines.append(f"**{split_name.capitalize()}**")
        lines.append("")
        lines.append(_table(["True \\ Predicted"] + list(HYBRID_LABELS), rows))
        lines.append("")
    lines.append("## Measured findings")
    lines.append("")
    for finding in run["findings"]:
        lines.append(f"- {finding}")
    lines.append("")
    lines.append("## Selection lock")
    lines.append("")
    selection = run.get("selection")
    if selection:
        lines.append(
            f"Validation selected `{selection['selected_candidate']}`. "
            "Test metrics were excluded from selection."
        )
    else:
        lines.append("Validation was not evaluated, so no selection was made.")
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for limitation in run["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    lines.append("## Reproduction")
    lines.append("")
    lines.append("```powershell")
    lines.append(
        "$env:PYTHONPATH = \"<repository root>\""
    )
    lines.append(
        "python -m ml_engine.threat_detection.hybrid_evaluation "
        "--config ml_engine/configs/hybrid_v1.json "
        "--transformer-artifact <validation-selected transformer artifact> "
        "--baseline-predictions-dir <baseline predictions directory> "
        "--output <new experiment directory>"
    )
    lines.append("```")
    lines.append("")
    lines.append(
        "Generated evidence is stored next to this report in `run.json`, "
        "`selection.json`, `selection.lock` and `predictions.jsonl`."
    )
    return "\n".join(lines)


def _render_readme(run: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            "# Hybrid v1 measured evidence",
            "",
            (
                "This directory is a committed snapshot of one measured run of the "
                "advisory hybrid detector. It is not a production artifact and does "
                "not authorize any action."
            ),
            "",
            f"- Config fingerprint: `{run['config_fingerprint']}`",
            f"- Generated at: `{run['generated_at']}`",
            (
                f"- Validation-selected candidate: "
                f"`{run['selection']['selected_candidate'] if run.get('selection') else 'n/a'}`"
            ),
            "",
            "Files:",
            "",
            "| File | Purpose |",
            "|---|---|",
            "| [report.md](report.md) | Full protocol, measured tables, findings and limitations. |",
            "| [leaderboard.md](leaderboard.md) | Validation and test candidate tables. |",
            "| [run.json](run.json) | Machine-readable metrics, comparisons and metadata. |",
            "| [selection.json](selection.json) | Validation-only ranking and selection. |",
            "| [selection.lock](selection.lock) | SHA-256 lock for the selection record. |",
            "| [predictions.jsonl](predictions.jsonl) | Per-record candidate predictions. |",
            "",
            "The configuration snapshot is `config.json` in this directory.",
        ]
    )


def run_evaluation(
    *,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    transformer_artifact: str | Path | None = None,
    baseline_predictions_dir: str | Path | None = None,
    baseline_model: str = "svm-tfidf",
    splits: Sequence[str] = ("validation", "test"),
    output_dir: str | Path | None = None,
    device: str = "auto",
) -> dict[str, Any]:
    """Run the comparative evaluation and write a reproducible evidence bundle."""
    config = load_ensemble_config(config_path)
    resolved_splits = tuple(dict.fromkeys(splits))
    for split_name in resolved_splits:
        if split_name not in ("validation", "test"):
            raise EvaluationError(
                f"unsupported split {split_name!r}; use validation and/or test"
            )
    dataset = load_transformer_dataset()
    dataset.assert_reference_split()
    target = (
        Path(output_dir)
        if output_dir is not None
        else _unique_run_dir(DEFAULT_OUTPUT_ROOT)
    )
    target.mkdir(parents=True, exist_ok=True)
    save_ensemble_config(config, target / "config.json")

    detectors: dict[str, Any] = {}
    rule = RuleBasedClassifier().fit(dataset.train.records)
    detectors["rule_keyword"] = RuleDetector(
        rule,
        thresholds=config.thresholds,
        taxonomy_risk=config.taxonomy_risk,
    )
    detectors["statistical_anomaly"] = StatisticalAnomalyDetector(
        thresholds=config.thresholds
    ).fit(dataset.train.texts)
    detectors["verified_context"] = VerifiedContextDetector(
        thresholds=config.thresholds,
        context_risk=config.context_risk,
    )
    detector_notes: dict[str, str] = {
        "rule_keyword": "Live deterministic rules over normalized text.",
        "traditional_ml": "Not registered in this run.",
        "transformer": "Not registered in this run.",
        "statistical_anomaly": "Fit on 48 training texts only; no labels or metadata.",
        "verified_context": "No verified context supplied; explicit unavailable signal.",
    }
    if transformer_artifact is not None:
        detectors["transformer"] = TransformerDetector.from_artifact(
            transformer_artifact,
            thresholds=config.thresholds,
            taxonomy_risk=config.taxonomy_risk,
            device=device,
        )
        transformer_info = detectors["transformer"].info()
        detector_notes["transformer"] = (
            "Live calibrated "
            f"{transformer_info.get('model_id', 'transformer')} artifact "
            f"({transformer_info.get('artifact_hash', 'unknown hash')}); "
            "validation metrics are optimistic because calibration used the "
            "validation split."
        )
    if baseline_predictions_dir is not None:
        predictions_root = Path(baseline_predictions_dir)
        combined: dict[str, dict[str, Any]] = {}
        for split_name in resolved_splits:
            prediction_path = predictions_root / f"{baseline_model}.{split_name}.jsonl"
            if not prediction_path.exists():
                raise EvaluationError(
                    f"missing replayed predictions: {prediction_path}"
                )
            combined.update(
                ReplayedTraditionalMLDetector.load_predictions(prediction_path)
            )
        source_experiment = (
            f"{predictions_root.parent.name}/{baseline_model}"
            if predictions_root.parent.name
            else baseline_model
        )
        detectors["traditional_ml"] = ReplayedTraditionalMLDetector(
            combined,
            thresholds=config.thresholds,
            taxonomy_risk=config.taxonomy_risk,
            source_experiment=source_experiment,
            source_model_id=baseline_model,
        )
        detector_notes["traditional_ml"] = (
            "Frozen baseline predictions replayed from a saved experiment; "
            "not live scikit-learn inference."
        )

    started_at = datetime.now(UTC)
    split_payloads: dict[str, Any] = {}
    all_predictions: list[dict[str, Any]] = []
    detector_info_by_id: dict[str, Any] = {}
    for detector_id in [detector.detector_id for detector in config.detectors]:
        detector = detectors.get(detector_id)
        info = detector.info() if detector is not None else {}
        detector_info_by_id[detector_id] = {
            "detector_id": detector_id,
            "kind": next(
                detector_config.kind.value
                for detector_config in config.detectors
                if detector_config.detector_id == detector_id
            ),
            "execution_mode": (
                info.get("execution_mode", ExecutionMode.NONE.value)
                if detector is not None
                else ExecutionMode.NONE.value
            ),
            "live_inference": info.get("live_inference", detector is not None),
            "registered": detector is not None,
            "note": detector_notes.get(detector_id, ""),
            "info": info,
        }

    for split_name in resolved_splits:
        records = records_from_dataset(dataset, split_name)
        engine = HybridSecurityDetector(config, detectors)
        signals_by_record = {
            record.record_id: engine.collect(
                HybridInput(record_id=record.record_id, text=record.text)
            )
            for record in records
        }
        status_counts = _detector_status_counts(signals_by_record)
        for detector_id, counts in status_counts.items():
            if detector_id in detector_info_by_id:
                detector_info_by_id[detector_id]["status_counts"] = counts
        candidates, metadata, ranking = _evaluate_split(
            split_name=split_name,
            records=records,
            engine=engine,
            config=config,
            signals_by_record=signals_by_record,
        )
        metrics = {
            candidate_id: classification_metrics(rows)
            for candidate_id, rows in candidates.items()
        }
        comparisons = {
            "individual": _compare_individual(candidates, split_name),
            "ablations": _compare_ablations(candidates, split_name),
        }
        for rows in candidates.values():
            all_predictions.extend(rows)
        split_payloads[split_name] = {
            "records": len(records),
            "record_ids": [record.record_id for record in records],
            "true_labels": {
                "taxonomy": dict(
                    sorted(Counter(record.true_label for record in records).items())
                ),
                "hybrid": dict(
                    sorted(
                        Counter(
                            ground_truth_to_hybrid(record.true_label)
                            for record in records
                        ).items()
                    )
                ),
            },
            "candidates": metrics,
            "candidate_metadata": metadata,
            "ranking": ranking,
            "comparisons": comparisons,
            "detector_status_counts": status_counts,
            "health": [
                health.model_dump(mode="json") for health in engine.health()
            ],
        }

    selection: dict[str, Any] | None = None
    if "validation" in split_payloads:
        ranking = split_payloads["validation"]["ranking"]
        selection = {
            "criterion": (
                "Highest validation macro-F1; tie-break lowest UNKNOWN rate, "
                "then highest accuracy, then lexicographic candidate_id. "
                "Test metrics are excluded."
            ),
            "locked_at": datetime.now(UTC).isoformat(),
            "selected_candidate": ranking[0] if ranking else None,
            "selection_uses_test_metrics": False,
            "validation_ranking": [
                {
                    "rank": rank,
                    "candidate_id": candidate_id,
                    **split_payloads["validation"]["candidates"][candidate_id],
                }
                for rank, candidate_id in enumerate(ranking, start=1)
            ],
        }
        _write_json(target / "selection.json", selection)
        (target / "selection.lock").write_text(
            "sha256:"
            + hashlib.sha256(canonical_json(selection)).hexdigest()
            + "\n",
            encoding="utf-8",
        )

    run: dict[str, Any] = {
        "schema_version": "1.0.0",
        "started_at": started_at.isoformat(),
        "generated_at": datetime.now(UTC).isoformat(),
        "config": config.model_dump(mode="json"),
        "config_fingerprint": config.fingerprint(),
        "dataset": dataset.summary(),
        "dataset_reference": {
            "content_hash": dataset.result.manifest.content_hash,
            "config_hash": dataset.result.manifest.pipeline.config_hash,
            "split_counts": {
                split_name: len(dataset.split(split_name).records)
                for split_name in resolved_splits
            },
        },
        "environment": _environment(),
        "detectors": list(detector_info_by_id.values()),
        "splits": split_payloads,
        "selection": selection,
        "limitations": _limitations(),
        "advisory_only": True,
        "authorization_effect": "none",
    }
    run["findings"] = _build_findings(run)
    _write_json(target / "run.json", run)
    _write_jsonl(
        target / "predictions.jsonl",
        sorted(
            all_predictions,
            key=lambda row: (
                row["split"],
                row["candidate_id"],
                row["record_id"],
            ),
        ),
    )
    (target / "leaderboard.md").write_text(
        _render_leaderboard(run) + "\n", encoding="utf-8"
    )
    (target / "report.md").write_text(
        _render_report(run) + "\n", encoding="utf-8"
    )
    (target / "README.md").write_text(
        _render_readme(run) + "\n", encoding="utf-8"
    )
    run["output_dir"] = str(target)
    return run


def _parse_splits(value: str) -> tuple[str, ...]:
    return tuple(
        item.strip() for item in value.split(",") if item.strip()
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate the advisory hybrid detector against individual detectors "
            "and leave-one-out ablations on the approved synthetic split."
        )
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Versioned ensemble configuration JSON.",
    )
    parser.add_argument(
        "--transformer-artifact",
        default=None,
        help="Verified transformer artifact directory (optional).",
    )
    parser.add_argument(
        "--baseline-predictions-dir",
        default=None,
        help=(
            "Directory containing frozen baseline prediction JSONL files "
            "(optional; enables the replayed traditional-ML detector)."
        ),
    )
    parser.add_argument(
        "--baseline-model",
        default="svm-tfidf",
        help="Baseline model id used for replayed predictions.",
    )
    parser.add_argument(
        "--splits",
        default="validation,test",
        help="Comma-separated splits to evaluate.",
    )
    parser.add_argument(
        "--device",
        default="auto",
        help="Transformer device passed to the runtime (auto, cpu, cuda).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Evidence directory. A new timestamped directory is used by default.",
    )
    arguments = parser.parse_args(argv)
    try:
        result = run_evaluation(
            config_path=arguments.config,
            transformer_artifact=arguments.transformer_artifact,
            baseline_predictions_dir=arguments.baseline_predictions_dir,
            baseline_model=arguments.baseline_model,
            splits=_parse_splits(arguments.splits),
            output_dir=arguments.output,
            device=arguments.device,
        )
    except EvaluationError as exc:
        parser.error(str(exc))
        return 2
    print(result["output_dir"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
