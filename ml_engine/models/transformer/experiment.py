"""End-to-end transformer experiment, validation lock and reports.

Protocol (pre-registered in ``config.py``):

* the exact approved 48/12/12 group-isolated synthetic split is reused;
* every candidate is fine-tuned with the same policy and seed;
* early stopping, temperature calibration, OOD thresholds and the
  prompt-injection review threshold use the validation split only;
* the validation ranking is hashed into ``selection.lock`` before the test
  split is evaluated once;
* test metrics are descriptive and never feed back into selection.

The experiment is CPU-friendly and reports actual elapsed compute time. It
does not fabricate results if a model cannot be downloaded or loaded; the
failure is recorded with its exact error.
"""
from __future__ import annotations

import gc
import hashlib
import json
import subprocess
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from ml_engine.models.transformer.artifacts import (
    LoadedTransformerArtifact,
    TransformerArtifactManifest,
    artifact_reference,
    artifact_size_bytes,
    load_transformer_artifact,
    save_transformer_artifact,
    verify_transformer_artifact,
)
from ml_engine.models.transformer.calibration import (
    TemperatureCalibration,
    fit_temperature,
)
from ml_engine.models.transformer.catalog import catalog_snapshot
from ml_engine.models.transformer.config import (
    ModelCandidate,
    TransformerExperimentConfig,
    default_experiment_config,
)
from ml_engine.models.transformer.data import (
    TransformerDataset,
    load_transformer_dataset,
)
from ml_engine.models.transformer.dependencies import (
    TransformerDependencyError,
    is_available,
    resolve_device,
    runtime_versions,
)
from ml_engine.models.transformer.metrics import (
    classification_metrics,
    metric_subset,
)
from ml_engine.models.transformer.modeling import LoadedModel, load_model
from ml_engine.models.transformer.registry import (
    TransformerModelRegistry,
    TransformerRegistryConflict,
    TransformerRegistryError,
    build_transformer_entry,
)
from ml_engine.models.transformer.tokenization import TokenizerPipeline
from ml_engine.models.transformer.training import (
    TrainResult,
    evaluate_split,
    train_model,
)
from ml_engine.models.transformer.uncertainty import (
    OODThresholds,
    anomaly_score,
    fit_ood_thresholds,
    summarize_probabilities,
)
from ml_engine.threat_detection.prompt_injection_detector import (
    POSITIVE_CLASS,
    select_review_threshold,
)

EXPERIMENT_SCHEMA_VERSION = "1.0.0"
DEFAULT_BASELINE_REPORT = Path("ml_engine/docs/reports/baseline_v1/run.json")
DEFAULT_OUTPUT_ROOT = Path("ml_engine/experiments")
DEFAULT_TRANSFORMER_REGISTRY = Path("ml_engine/models/transformer_registry.json")
BASE_MODEL_VERSION = "0.1.0"


class TransformerExperimentError(RuntimeError):
    """The transformer experiment cannot follow the frozen protocol."""


@dataclass
class ModelResult:
    """Measured result for one candidate."""

    candidate: ModelCandidate
    model_version: str
    artifact_dir: Path
    artifact_manifest: TransformerArtifactManifest
    training: TrainResult
    calibration: TemperatureCalibration
    ood: OODThresholds
    injection: dict[str, Any]
    validation_metrics_before: dict[str, Any]
    validation_metrics: dict[str, Any]
    training_compute: dict[str, Any]
    test_metrics: dict[str, Any] | None = None
    test_latency: dict[str, Any] | None = None
    test_memory: dict[str, Any] | None = None
    test_predictions: tuple[dict[str, Any], ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def model_id(self) -> str:
        return self.candidate.model_id

    @property
    def artifact_hash(self) -> str:
        return self.artifact_manifest.artifact_hash

    def compute_summary(self) -> dict[str, Any]:
        summary = dict(self.training_compute)
        summary["inference_latency"] = self.test_latency
        summary["inference_memory"] = self.test_memory
        return summary

    def summary(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "hf_model_id": self.candidate.hf_model_id,
            "revision": self.candidate.revision,
            "architecture": self.candidate.architecture,
            "license_id": self.candidate.license_id,
            "parameters_millions": self.candidate.parameters_millions,
            "weight_download_mb": self.candidate.weight_download_mb,
            "artifact_dir": str(self.artifact_dir),
            "artifact_hash": self.artifact_hash,
            "artifact_bytes": artifact_size_bytes(self.artifact_dir),
            "training": self.training.summary(),
            "compute": self.compute_summary(),
            "calibration": self.calibration.to_dict(),
            "ood": self.ood.to_dict(),
            "injection": self.injection,
            "validation_metrics_before_calibration": metric_subset(
                self.validation_metrics_before
            ),
            "validation_metrics": metric_subset(self.validation_metrics),
            "test_metrics": metric_subset(self.test_metrics),
            "test_latency": self.test_latency,
            "test_memory": self.test_memory,
            "warnings": list(self.warnings),
        }


@dataclass
class TransformerExperimentResult:
    """A completed or partially completed run."""

    run_dir: Path
    config: TransformerExperimentConfig
    config_hash: str
    dataset: TransformerDataset
    results: tuple[ModelResult, ...]
    selection: dict[str, Any]
    baseline_comparison: dict[str, Any] | None
    failures: tuple[dict[str, Any], ...]
    registry_errors: tuple[str, ...]
    environment: dict[str, str]
    started_at: datetime
    completed_at: datetime

    def summary(self) -> dict[str, Any]:
        return {
            "experiment_schema_version": EXPERIMENT_SCHEMA_VERSION,
            "run_id": self.run_dir.name,
            "config": self.config.model_dump(mode="json"),
            "config_hash": self.config_hash,
            "environment": self.environment,
            "dataset": self.dataset.summary(),
            "dataset_reference": self.dataset.result.manifest.research_reference.model_dump(
                mode="json"
            ),
            "catalogue": catalog_snapshot(),
            "test_evaluation_policy": (
                "Selection, calibration and OOD thresholds are frozen before "
                "test evaluation; test metrics are descriptive only."
            ),
            "models": [result.summary() for result in self.results],
            "selection": self.selection,
            "baseline_comparison": self.baseline_comparison,
            "failures": list(self.failures),
            "registry_errors": list(self.registry_errors),
        }


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_jsonable(value), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(_jsonable(row), sort_keys=True, ensure_ascii=False))
            handle.write("\n")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _unique_run_dir(root: Path, run_id: str) -> Path:
    candidate = root / run_id
    suffix = 1
    while candidate.exists():
        candidate = root / f"{run_id}-{suffix}"
        suffix += 1
    return candidate


def _git_environment() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        values["git_commit"] = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
        values["git_dirty"] = (
            "true"
            if subprocess.run(
                ["git", "status", "--porcelain"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
            else "false"
        )
    except (OSError, subprocess.SubprocessError):
        values["git_commit"] = "unknown"
        values["git_dirty"] = "unknown"
    return values


def _environment() -> dict[str, str]:
    values = runtime_versions()
    values.update(_git_environment())
    return values


def _memory_unavailable() -> dict[str, Any]:
    return {
        "measurement": "unavailable",
        "peak_working_set_mb": None,
        "current_working_set_mb": None,
    }


def _release_runtime_memory() -> None:
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _process_memory_mb() -> dict[str, Any]:
    """Measured process working set, or an explicit unavailable marker."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(ProcessMemoryCounters)
            process = ctypes.windll.kernel32.GetCurrentProcess()
            success = ctypes.windll.psapi.GetProcessMemoryInfo(
                process, ctypes.byref(counters), counters.cb
            )
            if success:
                return {
                    "measurement": "GetProcessMemoryInfo working set",
                    "peak_working_set_mb": round(
                        counters.PeakWorkingSetSize / (1024 * 1024), 2
                    ),
                    "current_working_set_mb": round(
                        counters.WorkingSetSize / (1024 * 1024), 2
                    ),
                }
        except (AttributeError, OSError, TypeError, ValueError):
            return _memory_unavailable()
    try:
        import resource
    except ImportError:
        return _memory_unavailable()
    usage = resource.getrusage(resource.RUSAGE_SELF)
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
    return {
        "measurement": "resource.ru_maxrss",
        "peak_working_set_mb": round(usage.ru_maxrss / divisor, 2),
        "current_working_set_mb": None,
    }


def _latency_stats(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {
            "min": None,
            "max": None,
            "mean": None,
            "median": None,
            "p95": None,
        }
    array = np.asarray(values, dtype=np.float64)
    return {
        "min": float(np.min(array)),
        "max": float(np.max(array)),
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "p95": float(np.quantile(array, 0.95)),
    }


def measure_inference_latency(
    loaded: LoadedTransformerArtifact,
    texts: Sequence[str],
    *,
    batch_size: int,
    repeats: int = 20,
    warmup: int = 2,
) -> dict[str, Any]:
    """Measure batched CPU inference latency for the given inputs."""
    if not texts:
        raise TransformerExperimentError("latency measurement needs inputs")
    for _ in range(max(0, warmup)):
        loaded.predict_logits(texts, batch_size=batch_size)
    batch_ms: list[float] = []
    per_record_ms: list[float] = []
    for _ in range(max(1, repeats)):
        started = time.perf_counter()
        loaded.predict_logits(texts, batch_size=batch_size)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        batch_ms.append(elapsed_ms)
        per_record_ms.append(elapsed_ms / len(texts))
    batch_stats = _latency_stats(batch_ms)
    per_record_stats = _latency_stats(per_record_ms)
    median = batch_stats["median"]
    return {
        "n_records": len(texts),
        "repeats": max(1, repeats),
        "warmup": max(0, warmup),
        "batch_ms": batch_stats,
        "per_record_ms": per_record_stats,
        "throughput_records_per_second": (
            float(len(texts) / (median / 1000.0)) if median else None
        ),
    }


def _build_selection(results: Sequence[ModelResult]) -> dict[str, Any]:
    ranking: list[dict[str, Any]] = []
    for result in results:
        metrics = result.validation_metrics
        ranking.append(
            {
                "model_id": result.model_id,
                "f1_macro": metrics.get("f1_macro"),
                "log_loss": metrics.get("log_loss"),
                "accuracy": metrics.get("accuracy"),
                "calibration_ece": metrics.get("calibration", {}).get("ece"),
                "temperature": result.calibration.temperature,
                "train_seconds": result.training.train_seconds,
                "parameters_millions": result.candidate.parameters_millions,
            }
        )

    def key(item: dict[str, Any]) -> tuple[float, float, str]:
        f1 = item["f1_macro"]
        loss = item["log_loss"]
        return (
            -(float(f1) if f1 is not None else -1.0),
            float(loss) if loss is not None else float("inf"),
            str(item["model_id"]),
        )

    ranking.sort(key=key)
    for index, item in enumerate(ranking, start=1):
        item["rank"] = index
    selected = ranking[0]["model_id"] if ranking else None
    return {
        "criterion": (
            "Highest validation macro-F1; tie-break lowest validation log loss "
            "after temperature calibration; then lexicographic model_id. Test "
            "metrics are excluded."
        ),
        "locked_at": datetime.now(UTC).isoformat(),
        "selection_uses_test_metrics": False,
        "selected_model_id": selected,
        "validation_ranking": ranking,
    }


def _validate_selection_lock(selection_path: Path, lock_path: Path) -> None:
    if not selection_path.is_file() or not lock_path.is_file():
        raise TransformerExperimentError(
            "selection lock is missing before test evaluation"
        )
    expected = _sha256_file(selection_path)
    actual = lock_path.read_text(encoding="utf-8").strip()
    if expected != actual:
        raise TransformerExperimentError(
            "selection file changed after the lock was written"
        )


def _load_baseline_report(path: str | Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    target = Path(path)
    if not target.is_file():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _baseline_model(
    baseline: Mapping[str, Any], model_id: str | None
) -> Mapping[str, Any] | None:
    if not model_id:
        return None
    for model in baseline.get("models", []):
        if model.get("model_id") == model_id:
            return model
    return None


def _baseline_metric_subset(
    metrics: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Baseline reports already store the compact metric subset."""
    if not isinstance(metrics, Mapping):
        return None
    if "calibration" in metrics:
        return metric_subset(dict(metrics))
    return dict(metrics)


def _numeric_delta(
    transformer: Mapping[str, Any] | None,
    baseline: Mapping[str, Any] | None,
) -> dict[str, float | None]:
    if transformer is None or baseline is None:
        return {}
    keys = (
        "accuracy",
        "f1_macro",
        "f1_weighted",
        "precision_macro",
        "recall_macro",
        "pr_auc_macro",
        "roc_auc_macro",
        "false_positive_rate_macro",
        "false_negative_rate_macro",
        "log_loss",
        "brier_score_multiclass",
        "calibration_ece_top_label",
    )
    result: dict[str, float | None] = {}
    for key in keys:
        left = transformer.get(key)
        right = baseline.get(key)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            result[key] = float(left) - float(right)
        else:
            result[key] = None
    return result


def _build_baseline_comparison(
    baseline: Mapping[str, Any] | None,
    selection: Mapping[str, Any],
    results: Sequence[ModelResult],
) -> dict[str, Any] | None:
    if baseline is None:
        return None
    selected_id = baseline.get("selection", {}).get("selected_model_id")
    baseline_selected = _baseline_model(baseline, selected_id)
    transformer_id = selection.get("selected_model_id")
    transformer_result = next(
        (result for result in results if result.model_id == transformer_id), None
    )
    highest_test = None
    for model in baseline.get("models", []):
        test = model.get("test_metrics") or {}
        value = test.get("f1_macro")
        if value is None:
            continue
        if highest_test is None or float(value) > float(highest_test["f1_macro"]):
            highest_test = {
                "model_id": model.get("model_id"),
                "f1_macro": float(value),
            }
    transformer_validation = (
        metric_subset(transformer_result.validation_metrics)
        if transformer_result is not None
        else None
    )
    transformer_test = (
        metric_subset(transformer_result.test_metrics)
        if transformer_result is not None and transformer_result.test_metrics
        else None
    )
    return {
        "baseline_report": str(DEFAULT_BASELINE_REPORT),
        "baseline_run_id": baseline.get("run_id"),
        "baseline_selected_model_id": selected_id,
        "transformer_selected_model_id": transformer_id,
        "validation": {
            "baseline": (
                _baseline_metric_subset(baseline_selected.get("validation_metrics"))
                if baseline_selected
                else None
            ),
            "transformer": transformer_validation,
            "delta_transformer_minus_baseline": _numeric_delta(
                transformer_validation,
                _baseline_metric_subset(
                    baseline_selected.get("validation_metrics")
                )
                if baseline_selected
                else None,
            ),
        },
        "test": {
            "baseline": (
                _baseline_metric_subset(baseline_selected.get("test_metrics"))
                if baseline_selected
                else None
            ),
            "transformer": transformer_test,
            "delta_transformer_minus_baseline": _numeric_delta(
                transformer_test,
                _baseline_metric_subset(baseline_selected.get("test_metrics"))
                if baseline_selected
                else None,
            ),
            "descriptive_only": True,
        },
        "baseline_highest_test_macro_f1": highest_test,
        "notes": (
            ("Both selected models were chosen on validation data only. The test "
            "comparison is descriptive: the test split has 12 synthetic records, "
            "two per class, and the highest baseline test score is a documented "
            "post-hoc observation rather than a selection criterion."),
        ),
    }


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _render_validation_leaderboard(selection: Mapping[str, Any]) -> str:
    lines = [
        "# Transformer validation leaderboard",
        "",
        (
            "Selection uses validation macro-F1 only. Test metrics are not "
            "included in this ranking."
        ),
        "",
        "| Rank | Model | Params (M) | Val accuracy | Val macro-F1 | Val log loss | Val ECE | Temperature | Train s |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_id = {
        item["model_id"]: item for item in selection.get("validation_ranking", [])
    }
    for item in selection.get("validation_ranking", []):
        lines.append(
            "| {rank} | `{model}` | {params} | {acc} | {f1} | {loss} | {ece} | "
            "{temperature} | {seconds} |".format(
                rank=item.get("rank"),
                model=item.get("model_id"),
                params=_fmt(by_id[item["model_id"]].get("parameters_millions")),
                acc=_fmt(item.get("accuracy")),
                f1=_fmt(item.get("f1_macro")),
                loss=_fmt(item.get("log_loss")),
                ece=_fmt(item.get("calibration_ece")),
                temperature=_fmt(item.get("temperature")),
                seconds=_fmt(item.get("train_seconds"), 1),
            )
        )
    lines.extend(
        [
            "",
            (
                "A candidate that failed to load or train is recorded in the "
                "experiment report and is not ranked."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _render_test_report(
    results: Sequence[ModelResult], baseline_comparison: Mapping[str, Any] | None
) -> str:
    lines = [
        "# Transformer held-out test report",
        "",
        (
            "Selection, calibration and OOD thresholds were frozen before this "
            "evaluation. The test split was evaluated once per artifact and was "
            "not used to tune anything."
        ),
        "",
        "| Model | Accuracy | Macro-F1 | Weighted-F1 | PR-AUC | ROC-AUC | Log loss | ECE |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        metrics = metric_subset(result.test_metrics)
        if metrics is None:
            continue
        lines.append(
            "| `{model}` | {acc} | {f1} | {wf1} | {pr} | {roc} | {loss} | {ece} |".format(
                model=result.model_id,
                acc=_fmt(metrics.get("accuracy")),
                f1=_fmt(metrics.get("f1_macro")),
                wf1=_fmt(metrics.get("f1_weighted")),
                pr=_fmt(metrics.get("pr_auc_macro")),
                roc=_fmt(metrics.get("roc_auc_macro")),
                loss=_fmt(metrics.get("log_loss")),
                ece=_fmt(metrics.get("calibration_ece_top_label")),
            )
        )
    if baseline_comparison:
        baseline = baseline_comparison.get("test", {}).get("baseline")
        if baseline:
            lines.append(
                "| `{model}` (baseline reference) | {acc} | {f1} | {wf1} | {pr} | {roc} | {loss} | {ece} |".format(
                    model=baseline_comparison.get("baseline_selected_model_id"),
                    acc=_fmt(baseline.get("accuracy")),
                    f1=_fmt(baseline.get("f1_macro")),
                    wf1=_fmt(baseline.get("f1_weighted")),
                    pr=_fmt(baseline.get("pr_auc_macro")),
                    roc=_fmt(baseline.get("roc_auc_macro")),
                    loss=_fmt(baseline.get("log_loss")),
                    ece=_fmt(baseline.get("calibration_ece_top_label")),
                )
            )
        lines.extend(
            [
                "",
                (
                    "The baseline reference row is the validation-selected "
                    "`{model}` from `baseline_v1`. The highest baseline test "
                    "macro-F1 was {f1} from `{highest}`; that observation is "
                    "post-hoc and was not used for selection."
                ).format(
                    model=baseline_comparison.get("baseline_selected_model_id"),
                    f1=_fmt(
                        (
                            baseline_comparison.get(
                                "baseline_highest_test_macro_f1"
                            )
                            or {}
                        ).get("f1_macro")
                    ),
                    highest=(
                        baseline_comparison.get("baseline_highest_test_macro_f1")
                        or {}
                    ).get("model_id"),
                ),
            ]
        )
    lines.extend(
        [
            "",
            (
                "The test split has 12 records, two per class. One error changes "
                "accuracy by about 0.083, so differences between adjacent rows "
                "are not statistically meaningful."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _render_experiment_report(
    result: TransformerExperimentResult,
    baseline_comparison: Mapping[str, Any] | None,
) -> str:
    config = result.config
    selection = result.selection
    lines = [
        "# Transformer threat-classification experiment",
        "",
        f"- Experiment: `{config.experiment_id}` v{config.experiment_version}",
        f"- Run: `{result.run_dir.name}`",
        f"- Config hash: `{result.config_hash}`",
        (f"- Dataset: `{result.dataset.result.manifest.dataset_id}` "
        f"v{result.dataset.result.manifest.version}"),
        (f"- Dataset content hash: "
        f"`{result.dataset.result.manifest.content_hash}`"),
        f"- Started: {result.started_at.isoformat()}",
        f"- Completed: {result.completed_at.isoformat()}",
        "- Status: experimental, CPU-only, advisory output only",
        "",
        "## Protocol",
        "",
        (
            "The approved 72-record synthetic security-event corpus is split by "
            "the Phase 3 group-stratified splitter into 48 train, 12 validation "
            "and 12 test records. Record and group identifiers match the frozen "
            "baseline run; the test split is evaluated once after selection."
        ),
        "",
        "- Multi-class single-label classification over six defensive categories.",
        (
            "- Identical fine-tuning policy for every candidate: partial encoder "
            f"freezing ({config.training.freeze_fraction:.0%} of the lowest "
            f"layers plus embeddings), {config.training.epochs} maximum epochs, "
            f"batch size {config.training.batch_size}, learning rate "
            f"{config.training.learning_rate}, balanced class weights, early "
            f"stopping patience {config.training.early_stopping_patience}."
        ),
        (
            "- Temperature scaling is fit on validation logits only. OOD "
            "thresholds are empirical validation quantiles at "
            f"{config.ood_quantile:.2f}."
        ),
        (
            "- The prompt-injection review threshold is selected on validation "
            "probabilities for `SUSPICIOUS_INPUT` and is a triage cutoff, not an "
            "authorization rule."
        ),
        f"- Selection policy: {config.selection_policy}",
        "",
        "## Environment",
        "",
    ]
    for key, value in sorted(result.environment.items()):
        lines.append(f"- `{key}`: {value}")
    lines.extend(
        [
            "",
            "## Candidate selection",
            "",
            (
                "Licence, revision, architecture and download size were read "
                "from the public Hugging Face model API on 2026-12-01. A licence "
                "identifier is not legal clearance."
            ),
            "",
            "| Model | Base model | Revision | Architecture | Licence | Params (M) | Layers | Weights (MB) |",
            "|---|---|---|---|---|---:|---:|---:|",
        ]
    )
    for item in config.candidates:
        lines.append(
            "| `{model}` | `{base}` | `{revision}` | `{arch}` | `{licence}` | "
            "{params} | {layers} | {size} |".format(
                model=item.model_id,
                base=item.hf_model_id,
                revision=(item.revision or "unspecified")[:12],
                arch=item.architecture,
                licence=item.license_id,
                params=_fmt(item.parameters_millions, 2),
                layers=item.layers,
                size=_fmt(item.weight_download_mb, 1),
            )
        )
    lines.extend(
        [
            "",
            "## Validation results",
            "",
            "| Model | Accuracy | Macro-F1 | Log loss | ECE | Temperature | Epochs | Train s | Artifact MB |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for model in result.results:
        metrics = metric_subset(model.validation_metrics) or {}
        lines.append(
            "| `{model}` | {acc} | {f1} | {loss} | {ece} | {temp} | {epochs} | "
            "{seconds} | {size} |".format(
                model=model.model_id,
                acc=_fmt(metrics.get("accuracy")),
                f1=_fmt(metrics.get("f1_macro")),
                loss=_fmt(metrics.get("log_loss")),
                ece=_fmt(metrics.get("calibration_ece_top_label")),
                temp=_fmt(model.calibration.temperature),
                epochs=len(model.training.history),
                seconds=_fmt(model.training.train_seconds, 1),
                size=_fmt(artifact_size_bytes(model.artifact_dir) / (1024 * 1024), 1),
            )
        )
    selected = selection.get("selected_model_id")
    lines.extend(
        [
            "",
            (
                f"Validation selection: **`{selected}`**. The ranking and its "
                "tie-break rule are in `leaderboard.md`, `selection.json` and the "
                "hashed `selection.lock`."
            ),
            "",
            "## Held-out test results",
            "",
        ]
    )
    if any(model.test_metrics for model in result.results):
        lines.extend(
            [
                "| Model | Accuracy | Macro-F1 | PR-AUC | ROC-AUC | Log loss | ECE |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for model in result.results:
            metrics = metric_subset(model.test_metrics)
            if metrics is None:
                continue
            lines.append(
                "| `{model}` | {acc} | {f1} | {pr} | {roc} | {loss} | {ece} |".format(
                    model=model.model_id,
                    acc=_fmt(metrics.get("accuracy")),
                    f1=_fmt(metrics.get("f1_macro")),
                    pr=_fmt(metrics.get("pr_auc_macro")),
                    roc=_fmt(metrics.get("roc_auc_macro")),
                    loss=_fmt(metrics.get("log_loss")),
                    ece=_fmt(metrics.get("calibration_ece_top_label")),
                )
            )
        lines.extend(
            [
                "",
                (
                    "These values are descriptive. The test split contains 12 "
                    "records, two per class, and was not used for selection, "
                    "early stopping, calibration or OOD thresholds."
                ),
            ]
        )
    else:
        lines.append(
            "Test evaluation was skipped (`--no-test`); the test split remains "
            "untouched for this run."
        )

    if baseline_comparison:
        lines.extend(
            [
                "",
                "## Baseline comparison",
                "",
                (
                    "The executed baseline protocol is in "
                    "`ml_engine/docs/reports/baseline_v1/`. Both selected models "
                    "were chosen on validation data only."
                ),
                "",
                "| Split | Metric | Baseline selected | Transformer selected | Delta |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for split in ("validation", "test"):
            baseline_metrics = baseline_comparison.get(split, {}).get("baseline")
            transformer_metrics = baseline_comparison.get(split, {}).get("transformer")
            if not baseline_metrics or not transformer_metrics:
                continue
            for key in (
                "accuracy",
                "f1_macro",
                "pr_auc_macro",
                "roc_auc_macro",
                "log_loss",
                "calibration_ece_top_label",
            ):
                left = transformer_metrics.get(key)
                right = baseline_metrics.get(key)
                delta = (
                    float(left) - float(right)
                    if isinstance(left, (int, float))
                    and isinstance(right, (int, float))
                    else None
                )
                lines.append(
                    f"| {split} | {key} | {_fmt(right)} | {_fmt(left)} | "
                    f"{_fmt(delta)} |"
                )
        lines.extend(
            [
                "",
                (
                    "The highest baseline test macro-F1 was {f1} from `{model}`. "
                    "That fact was observed after the baseline selection lock and "
                    "is reported only as documented selection instability."
                ).format(
                    f1=_fmt(
                        (
                            baseline_comparison.get(
                                "baseline_highest_test_macro_f1"
                            )
                            or {}
                        ).get("f1_macro")
                    ),
                    model=(
                        baseline_comparison.get("baseline_highest_test_macro_f1")
                        or {}
                    ).get("model_id"),
                ),
            ]
        )

    lines.extend(
        [
            "",
            "## Compute cost",
            "",
            "| Model | Total params | Trainable | Train s | Epochs | Steps | Weights MB | Artifact MB | Inference batch ms | Peak WS MB |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for model in result.results:
        parameters = model.training.loaded.summary()
        latency = (model.test_latency or {}).get("batch_ms", {}).get("median")
        peak = (model.test_memory or {}).get("peak_working_set_mb")
        if peak is None:
            peak = (model.training_compute.get("peak_memory") or {}).get(
                "peak_working_set_mb"
            )
        lines.append(
            "| `{model}` | {total:,} | {trainable:,} | {seconds} | {epochs} | "
            "{steps} | {weights} | {artifact} | {latency} | {peak} |".format(
                model=model.model_id,
                total=parameters["total_parameters"],
                trainable=parameters["trainable_parameters"],
                seconds=_fmt(model.training.train_seconds, 1),
                epochs=len(model.training.history),
                steps=model.training.total_steps,
                weights=_fmt(model.candidate.weight_download_mb, 1),
                artifact=_fmt(artifact_size_bytes(model.artifact_dir) / (1024 * 1024), 1),
                latency=_fmt(latency, 3),
                peak=_fmt(peak, 1),
            )
        )

    if result.failures:
        lines.extend(["", "## Candidate failures", ""])
        for failure in result.failures:
            lines.append(
                f"- `{failure.get('model_id')}`: {failure.get('error_type')}: "
                f"{failure.get('error')}"
            )

    lines.extend(
        [
            "",
            "## Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in config.limitations)
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```text",
            "python -m ml_engine.models.transformer.cli \\",
            "  --output ml_engine/experiments \\",
            "  --registry ml_engine/models/transformer_registry.json",
            "```",
            "",
            (
                "The run artifacts, checkpoints and local registry are generated "
                "outputs and are not committed. Only the measured snapshot under "
                "`ml_engine/docs/reports/transformer_v1/` is committed."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _render_readme(result: TransformerExperimentResult) -> str:
    selection = result.selection
    selected_id = selection.get("selected_model_id")
    selected = next(
        (model for model in result.results if model.model_id == selected_id), None
    )
    lines = [
        "# Transformer v1 measured evidence",
        "",
        (
            "This directory is a compact snapshot of the measured transformer "
            "experiment. It is evidence for "
            "[`../../transformer_models.md`](../../transformer_models.md), not a "
            "production validation package."
        ),
        "",
        f"- Run: `{result.run_dir.name}`",
        f"- Config hash: `{result.config_hash}`",
        (f"- Dataset: `{result.dataset.result.manifest.dataset_id}` "
        f"v{result.dataset.result.manifest.version}"),
        (f"- Dataset content hash: "
        f"`{result.dataset.result.manifest.content_hash}`"),
        f"- Validation-selected model: `{selected_id}`",
    ]
    if selected is not None:
        metrics = metric_subset(selected.validation_metrics) or {}
        test = metric_subset(selected.test_metrics) or {}
        lines.extend(
            [
                f"- Selected validation macro-F1: {_fmt(metrics.get('f1_macro'))}",
                f"- Selected held-out test macro-F1: {_fmt(test.get('f1_macro'))}",
                f"- Selected artifact hash: `{selected.artifact_hash}`",
            ]
        )
    lines.extend(
        [
            (f"- Environment: Python {result.environment.get('python')}, "
            f"torch {result.environment.get('torch')}, transformers "
            f"{result.environment.get('transformers')}"),
            (f"- Source commit at run time: `{result.environment.get('git_commit')}` "
            f"(dirty: {result.environment.get('git_dirty')})"),
            "",
            "| File | Contents |",
            "|---|---|",
            "| `experiment_report.md` | Protocol, data boundary, validation leaderboard, calibration, compute and limitations. |",
            "| `leaderboard.md` | Validation-only ranking used for selection. |",
            "| `test_report.md` | Descriptive held-out test comparison. |",
            "| `selection.json` | Frozen validation ranking and selected model. |",
            "| `selection.lock` | SHA-256 checksum of `selection.json`, written before test evaluation. |",
            "| `run.json` | Machine-readable run metadata, per-model metrics and compute cost. |",
            "",
            (
                "The full checkpoints, HTTP cache and local registry are generated "
                "outputs and are not committed. Artifact hashes include creation "
                "timestamps, so a rerun is expected to produce different hashes "
                "even when measured metrics reproduce. `selection.json` is marked "
                "`-text` so Git preserves the exact bytes covered by the lock."
            ),
            "",
            (
                "The test split contains 12 synthetic records, two per class. "
                "These results do not establish real-world detection performance. "
                "Transformer outputs are advisory only and never authorize a "
                "protected action."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _write_reports(result: TransformerExperimentResult) -> None:
    run_dir = result.run_dir
    (run_dir / "leaderboard.md").write_text(
        _render_validation_leaderboard(result.selection),
        encoding="utf-8",
        newline="\n",
    )
    (run_dir / "test_report.md").write_text(
        _render_test_report(result.results, result.baseline_comparison),
        encoding="utf-8",
        newline="\n",
    )
    (run_dir / "experiment_report.md").write_text(
        _render_experiment_report(result, result.baseline_comparison),
        encoding="utf-8",
        newline="\n",
    )
    (run_dir / "README.md").write_text(
        _render_readme(result), encoding="utf-8", newline="\n"
    )


def _evaluate_test_split(
    result: ModelResult,
    dataset: TransformerDataset,
    config: TransformerExperimentConfig,
    *,
    device: str,
) -> dict[str, Any]:
    loaded = load_transformer_artifact(result.artifact_dir, device=device)
    if loaded.artifact_hash != result.artifact_hash:
        raise TransformerExperimentError(
            f"{result.model_id}: artifact hash changed before test evaluation"
        )
    split = dataset.test
    logits = loaded.predict_logits(
        list(split.texts), batch_size=config.training.eval_batch_size
    )
    probabilities = result.calibration.apply(logits)
    predictions = [
        result.training.classes[int(index)]
        for index in np.argmax(probabilities, axis=1)
    ]
    metrics = classification_metrics(
        list(split.labels),
        predictions,
        probabilities,
        result.training.classes,
        calibration_bins=config.calibration_bins,
    )
    positive_index = result.training.classes.index(POSITIVE_CLASS)
    rows: list[dict[str, Any]] = []
    for index, record in enumerate(split.records):
        ood = result.ood.score(logits[index])
        uncertainty = summarize_probabilities(probabilities[index])
        score = anomaly_score(ood, uncertainty)
        rows.append(
            {
                "record_id": record.record_id,
                "true_label": record.label.value,
                "predicted_label": predictions[index],
                "confidence": float(np.max(probabilities[index])),
                "probabilities": {
                    label: float(probabilities[index][position])
                    for position, label in enumerate(result.training.classes)
                },
                "suspicious_probability": float(
                    probabilities[index][positive_index]
                ),
                "anomaly_score": score,
                "is_out_of_distribution": bool(
                    ood.get("is_out_of_distribution")
                ),
                "confidence_tier": uncertainty.confidence_tier,
                "correct": predictions[index] == record.label.value,
            }
        )
    latency = measure_inference_latency(
        loaded,
        list(split.texts),
        batch_size=config.training.eval_batch_size,
    )
    memory = _process_memory_mb()
    del loaded
    return {
        "metrics": metrics,
        "rows": tuple(rows),
        "latency": latency,
        "memory": memory,
    }


def run_transformer_experiment(
    config: TransformerExperimentConfig | None = None,
    *,
    dataset: TransformerDataset | None = None,
    output_root: str | Path = DEFAULT_OUTPUT_ROOT,
    registry_path: str | Path = DEFAULT_TRANSFORMER_REGISTRY,
    evaluate_test: bool = True,
    register: bool = True,
    allow_registry_replace: bool = False,
    model_ids: Sequence[str] | None = None,
    run_name: str | None = None,
    baseline_report: str | Path | None = DEFAULT_BASELINE_REPORT,
    verbose: bool = True,
) -> TransformerExperimentResult:
    """Run the frozen transformer protocol on the approved synthetic corpus."""
    if not is_available():
        raise TransformerDependencyError(
            "The transformer runtime is not installed; run "
            "`python -m pip install -r ml_engine/requirements-transformer.txt` "
            "and install a CPU PyTorch wheel."
        )
    resolved_config = config or default_experiment_config()
    resolved_dataset = dataset or load_transformer_dataset(
        resolved_config.preprocessing
    )
    resolved_dataset.assert_reference_split()
    device = resolve_device(resolved_config.training.device.value)

    output_dir = Path(output_root)
    run_id = run_name or (
        f"{resolved_config.experiment_id}-"
        f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-"
        f"{resolved_config.fingerprint()[7:15]}"
    )
    run_dir = _unique_run_dir(output_dir, run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    for name in ("models", "metrics", "predictions", "failures"):
        (run_dir / name).mkdir()

    started_at = datetime.now(UTC)
    environment = _environment()
    config_hash = resolved_config.fingerprint()
    initial_payload = {
        "experiment_schema_version": EXPERIMENT_SCHEMA_VERSION,
        "run_id": run_dir.name,
        "started_at": started_at.isoformat(),
        "config": resolved_config.model_dump(mode="json"),
        "config_hash": config_hash,
        "environment": environment,
        "dataset": resolved_dataset.summary(),
        "dataset_reference": resolved_dataset.result.manifest.research_reference.model_dump(
            mode="json"
        ),
        "catalogue": catalog_snapshot(),
        "test_evaluation_policy": (
            "Selection, calibration and OOD thresholds are frozen before test "
            "evaluation; test metrics are descriptive only."
        ),
    }
    _write_json(run_dir / "run.json", initial_payload)
    _write_json(
        run_dir / "dataset_reference.json",
        resolved_dataset.result.manifest.research_reference.model_dump(mode="json"),
    )

    requested = set(model_ids) if model_ids else None
    candidates = [
        candidate
        for candidate in resolved_config.selected_candidates()
        if requested is None or candidate.model_id in requested
    ]
    unknown = requested - {candidate.model_id for candidate in candidates} if requested else set()
    if unknown:
        raise TransformerExperimentError(
            "unknown transformer model ids: " + ", ".join(sorted(unknown))
        )

    registry = TransformerModelRegistry(registry_path)
    classes = resolved_dataset.classes
    results: list[ModelResult] = []
    failures: list[dict[str, Any]] = []
    registry_errors: list[str] = []

    for candidate in candidates:
        model_started = time.perf_counter()
        print(f"[transformer] === {candidate.model_id} ===")
        training_result: TrainResult | None = None
        loaded_model: LoadedModel | None = None
        tokenizer: TokenizerPipeline | None = None
        try:
            tokenizer = TokenizerPipeline.from_pretrained(
                candidate, resolved_config.training
            )
            loaded_model = load_model(
                candidate,
                classes,
                resolved_config.training,
                device=device,
            )
            model_output = run_dir / "models" / candidate.model_id
            training_result = train_model(
                loaded_model,
                tokenizer,
                resolved_dataset.train,
                resolved_dataset.validation,
                resolved_config.training,
                output_dir=model_output / "run",
                verbose=verbose,
            )
            validation = evaluate_split(
                loaded_model,
                tokenizer,
                resolved_dataset.validation,
                batch_size=resolved_config.training.eval_batch_size,
            )
            validation_logits = validation["logits"]
            before_metrics = validation["metrics"]
            calibration = fit_temperature(
                validation_logits,
                list(resolved_dataset.validation.labels),
                classes,
            )
            calibrated_probabilities = calibration.apply(validation_logits)
            calibrated_predictions = [
                classes[int(index)]
                for index in np.argmax(calibrated_probabilities, axis=1)
            ]
            validation_metrics = classification_metrics(
                list(resolved_dataset.validation.labels),
                calibrated_predictions,
                calibrated_probabilities,
                classes,
                calibration_bins=resolved_config.calibration_bins,
            )
            ood = fit_ood_thresholds(
                validation_logits,
                temperature=calibration.temperature,
                quantile=resolved_config.ood_quantile,
            )
            positive_index = classes.index(POSITIVE_CLASS)
            injection = select_review_threshold(
                calibrated_probabilities[:, positive_index].tolist(),
                list(resolved_dataset.validation.labels),
            )
            injection_threshold = (
                float(injection["threshold"])
                if injection.get("status") == "fitted"
                else float(resolved_config.injection_threshold or 0.5)
            )
            injection_threshold_source = (
                "validation_f1_selection"
                if injection.get("status") == "fitted"
                else "fixed_default"
            )
            model_version = (
                registry.next_version(candidate.model_id, base=BASE_MODEL_VERSION)
                if register
                else BASE_MODEL_VERSION
            )
            artifact_dir = run_dir / "models" / candidate.model_id / "artifact"
            training_compute = {
                "train_seconds": training_result.train_seconds,
                "total_seconds_including_load_and_validation": None,
                "epochs_completed": len(training_result.history),
                "total_steps": training_result.total_steps,
                "best_epoch": training_result.best_epoch,
                "batch_size": resolved_config.training.batch_size,
                "max_length": resolved_config.training.max_length,
                "device": device,
                "weight_download_mb": candidate.weight_download_mb,
                "model_class": loaded_model.model.__class__.__name__,
                "tokenizer": {
                    "class": tokenizer.tokenizer.__class__.__name__,
                    "is_fast": bool(
                        getattr(tokenizer.tokenizer, "is_fast", False)
                    ),
                    "vocab_size": int(
                        getattr(tokenizer.tokenizer, "vocab_size", 0) or 0
                    ),
                },
                "parameters": loaded_model.summary(),
                "peak_memory": _process_memory_mb(),
            }
            manifest = save_transformer_artifact(
                artifact_dir,
                model=loaded_model.model,
                tokenizer=tokenizer,
                candidate=candidate,
                classes=classes,
                model_version=model_version,
                experiment_id=resolved_config.experiment_id,
                experiment_config_hash=config_hash,
                dataset_reference=resolved_dataset.result.manifest.research_reference,
                training_config=resolved_config.training,
                training_summary=training_result.summary(),
                calibration=calibration,
                ood=ood,
                validation_metrics=validation_metrics,
                limitations=resolved_config.limitations,
                injection_threshold=injection_threshold,
                injection_threshold_source=injection_threshold_source,
                checkpoint_source=training_result.checkpoint_best,
            )
            verification = verify_transformer_artifact(artifact_dir)
            if not verification["ok"]:
                raise TransformerExperimentError(
                    "saved artifact failed verification: "
                    + "; ".join(verification["errors"])
                )
            training_compute["total_seconds_including_load_and_validation"] = (
                time.perf_counter() - model_started
            )
            training_compute["artifact_bytes"] = artifact_size_bytes(artifact_dir)
            result = ModelResult(
                candidate=candidate,
                model_version=model_version,
                artifact_dir=artifact_dir,
                artifact_manifest=manifest,
                training=training_result,
                calibration=calibration,
                ood=ood,
                injection={
                    "threshold": injection_threshold,
                    "source": injection_threshold_source,
                    "selection": injection,
                },
                validation_metrics_before=before_metrics,
                validation_metrics=validation_metrics,
                training_compute=training_compute,
                warnings=training_result.warnings,
            )
            results.append(result)
            _write_json(
                run_dir / "metrics" / f"{candidate.model_id}.validation.json",
                {
                    "before_calibration": before_metrics,
                    "after_calibration": validation_metrics,
                    "calibration": calibration.to_dict(),
                    "ood": ood.to_dict(),
                    "injection": result.injection,
                },
            )
            _write_json(
                run_dir / "metrics" / f"{candidate.model_id}.training.json",
                training_result.summary(),
            )
            print(
                f"[transformer] {candidate.model_id}: validation macro-F1 "
                f"{validation_metrics['f1_macro']:.4f}, "
                f"train {training_result.train_seconds:.1f}s, "
                f"artifact {manifest.artifact_hash[:19]}..."
            )
        except Exception as exc:  # noqa: BLE001 - record the measured failure
            failure = {
                "model_id": candidate.model_id,
                "error_type": type(exc).__name__,
                "error": str(exc)[:2_000],
                "traceback": traceback.format_exc()[-8_000:],
            }
            failures.append(failure)
            _write_json(
                run_dir / "failures" / f"{candidate.model_id}.json", failure
            )
            print(
                f"[transformer] {candidate.model_id}: FAILED "
                f"{type(exc).__name__}: {exc}"
            )
        finally:
            del loaded_model
            del tokenizer
            gc.collect()
            _release_runtime_memory()

    selection = _build_selection(results)
    selection_path = run_dir / "selection.json"
    lock_path = run_dir / "selection.lock"
    _write_json(selection_path, selection)
    lock_path.write_text(
        _sha256_file(selection_path) + "\n", encoding="utf-8", newline="\n"
    )

    if evaluate_test and results:
        _validate_selection_lock(selection_path, lock_path)
        for result in results:
            print(f"[transformer] test evaluation: {result.model_id}")
            evaluation = _evaluate_test_split(
                result, resolved_dataset, resolved_config, device=device
            )
            result.test_metrics = evaluation["metrics"]
            result.test_latency = evaluation["latency"]
            result.test_memory = evaluation["memory"]
            result.test_predictions = evaluation["rows"]
            _write_json(
                run_dir / "metrics" / f"{result.model_id}.test.json",
                evaluation["metrics"],
            )
            _write_jsonl(
                run_dir / "predictions" / f"{result.model_id}.test.jsonl",
                evaluation["rows"],
            )
            gc.collect()

    completed_at = datetime.now(UTC)
    baseline = _load_baseline_report(baseline_report)
    if baseline_report is not None and baseline is None:
        failures.append(
            {
                "model_id": "__baseline_report__",
                "error_type": "MissingFile",
                "error": f"baseline report not found at {baseline_report}",
                "traceback": "",
            }
        )
    baseline_comparison = _build_baseline_comparison(
        baseline, selection, results
    )

    if register:
        repo_root = Path(__file__).resolve().parents[3]
        for result in results:
            entry = build_transformer_entry(
                manifest=result.artifact_manifest,
                artifact_path=artifact_reference(
                    result.artifact_dir, root=repo_root
                ),
                validation_metrics=metric_subset(result.validation_metrics) or {},
                test_metrics=(
                    metric_subset(result.test_metrics)
                    if result.test_metrics is not None
                    else None
                ),
                compute=result.compute_summary(),
                limitations=resolved_config.limitations,
            )
            try:
                action = registry.register(
                    entry, allow_replace=allow_registry_replace
                )
                print(
                    f"[transformer] registry {action}: "
                    f"{entry.model_id} v{entry.model_version}"
                )
            except (TransformerRegistryConflict, TransformerRegistryError) as exc:
                registry_errors.append(str(exc))
                print(f"[transformer] registry error: {exc}")

    completed_at = datetime.now(UTC)
    experiment_result = TransformerExperimentResult(
        run_dir=run_dir,
        config=resolved_config,
        config_hash=config_hash,
        dataset=resolved_dataset,
        results=tuple(results),
        selection=selection,
        baseline_comparison=baseline_comparison,
        failures=tuple(failures),
        registry_errors=tuple(registry_errors),
        environment=environment,
        started_at=started_at,
        completed_at=completed_at,
    )
    final_payload = initial_payload | {
        "completed_at": completed_at.isoformat(),
        "selection": selection,
        "baseline_comparison": baseline_comparison,
        "models": [result.summary() for result in results],
        "failures": list(failures),
        "registry_errors": list(registry_errors),
    }
    _write_json(run_dir / "run.json", final_payload)
    _write_reports(experiment_result)
    print(
        f"[transformer] completed {len(results)} model(s), "
        f"{len(failures)} failure(s): {run_dir}"
    )
    return experiment_result
