"""End-to-end baseline experiment runner, reporting and selection lock."""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import numpy as np

from ml_engine.models.baseline.config import (
    ExperimentConfig,
    ModelFamily,
    ModelSpec,
    default_experiment_config,
)
from ml_engine.models.baseline.data import (
    BaselineDataset,
    FoldAssignment,
    fold_class_coverage,
    load_synthetic_dataset,
    make_group_folds,
)
from ml_engine.models.baseline.features import FeatureBundle, build_feature_bundle
from ml_engine.models.baseline.metrics import (
    classification_metrics,
    measure_callable_memory,
    measure_inference_latency,
)
from ml_engine.models.baseline.registry import (
    ModelRegistry,
    RegistryConflict,
    build_entry,
)
from ml_engine.models.baseline.serialization import (
    ModelArtifactManifest,
    artifact_reference,
    load_model_artifact,
    save_model_artifact,
)
from ml_engine.models.baseline.training import (
    ModelPredictor,
    TuningResult,
    make_predictor,
    tune_model,
)
from ml_engine.training.schema import ProcessedRecord

EXPERIMENT_SCHEMA_VERSION = "1.0.0"


class ExperimentError(RuntimeError):
    """The experiment cannot proceed without violating the protocol."""


class _TrainingHookError(ExperimentError):
    """An orchestration hook failed; abort rather than record a model failure."""


@dataclass
class ModelResult:
    spec: ModelSpec
    model_version: str
    tuning: TuningResult
    features: FeatureBundle
    predictor: ModelPredictor
    validation_metrics_before: dict[str, Any]
    validation_metrics: dict[str, Any]
    artifact_dir: Path
    artifact_manifest: ModelArtifactManifest
    oov_rate_validation: float | None
    test_metrics: dict[str, Any] | None = None
    test_latency: dict[str, Any] | None = None
    test_memory: dict[str, Any] | None = None
    test_oov_rate: float | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def summary(self) -> dict[str, Any]:
        return {
            "model_id": self.spec.model_id,
            "model_version": self.model_version,
            "family": self.spec.family.value,
            "feature_set": self.spec.feature_set.value,
            "artifact_dir": str(self.artifact_dir),
            "artifact_hash": self.artifact_manifest.artifact_hash,
            "best_params": self.tuning.best_params,
            "cv_mean_macro_f1": self.tuning.cv_mean,
            "cv_std_macro_f1": self.tuning.cv_std,
            "weighting_applied": self.tuning.weighting_applied,
            "validation_metrics_before_calibration": _metric_subset(
                self.validation_metrics_before
            ),
            "validation_metrics": _metric_subset(self.validation_metrics),
            "test_metrics": (
                _metric_subset(self.test_metrics) if self.test_metrics else None
            ),
            "test_latency": self.test_latency,
            "test_memory": self.test_memory,
            "oov_rate_validation": self.oov_rate_validation,
            "oov_rate_test": self.test_oov_rate,
            "warnings": list(self.warnings),
        }


@dataclass
class ExperimentResult:
    run_dir: Path
    config: ExperimentConfig
    dataset: BaselineDataset
    selection: dict[str, Any]
    results: tuple[ModelResult, ...]
    failures: tuple[dict[str, Any], ...]
    registry_errors: tuple[str, ...] = ()
    stopped_early: bool = False
    stop_reason: str | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "run_dir": str(self.run_dir),
            "experiment_id": self.config.experiment_id,
            "config_hash": self.config.fingerprint(),
            "dataset": self.dataset.summary(),
            "selection": self.selection,
            "models": [result.summary() for result in self.results],
            "failures": list(self.failures),
            "registry_errors": list(self.registry_errors),
            "stopped_early": self.stopped_early,
            "stop_reason": self.stop_reason,
        }


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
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
    )


def _write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(_jsonable(row), sort_keys=True, ensure_ascii=False) + "\n"
            )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _metric_subset(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    if metrics is None:
        return None
    keys = (
        "accuracy",
        "precision_macro",
        "recall_macro",
        "f1_macro",
        "f1_weighted",
        "false_positive_rate_macro",
        "false_negative_rate_macro",
        "false_positive_rate_micro",
        "false_negative_rate_micro",
        "pr_auc_macro",
        "roc_auc_macro",
        "log_loss",
        "brier_score_multiclass",
    )
    subset = {key: metrics.get(key) for key in keys}
    subset["calibration_ece_top_label"] = metrics.get("calibration", {}).get("ece")
    subset["calibration_ece_classwise_macro"] = metrics.get("calibration", {}).get(
        "ece_classwise_macro"
    )
    subset["n_samples"] = metrics.get("n_samples")
    subset["labels_missing"] = metrics.get("labels_missing")
    return subset


def _environment() -> dict[str, str]:
    values: dict[str, str] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    for package in ("scikit-learn", "numpy", "scipy", "skops", "pydantic"):
        try:
            values[package] = version(package)
        except PackageNotFoundError:  # pragma: no cover
            values[package] = "not-installed"
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        values["git_commit"] = completed.stdout.strip() if completed.returncode == 0 else ""
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        values["git_dirty"] = (
            "true" if status.returncode == 0 and status.stdout.strip() else "false"
        )
    except (OSError, subprocess.SubprocessError):
        values["git_commit"] = ""
        values["git_dirty"] = "unknown"
    return values


def _unique_run_dir(output_root: Path, run_id: str) -> Path:
    candidate = output_root / run_id
    if not candidate.exists():
        return candidate
    for index in range(1, 1_000):
        candidate = output_root / f"{run_id}-{index}"
        if not candidate.exists():
            return candidate
    raise ExperimentError(f"could not allocate a unique run directory for {run_id!r}")


def _prediction_rows(
    records: Sequence[ProcessedRecord],
    labels: Sequence[str],
    predictions: Sequence[str],
    probabilities: np.ndarray,
    classes: Sequence[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for record, true_label, predicted, row in zip(
        records, labels, predictions, probabilities, strict=True
    ):
        rows.append(
            {
                "record_id": record.record_id,
                "group_id": record.group_id,
                "true_label": true_label,
                "predicted_label": predicted,
                "confidence": float(np.max(row)),
                "correct": bool(true_label == predicted),
                "probabilities": {
                    label: float(probability)
                    for label, probability in zip(classes, row, strict=True)
                },
            }
        )
    return rows


def _artifact_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.iterdir() if item.is_file())


def _calibration_before(
    predictor: ModelPredictor, records: Sequence[ProcessedRecord]
) -> np.ndarray:
    """Raw (temperature-1) probabilities before fitting validation calibration."""
    raw = predictor.raw_scores(records)
    from ml_engine.models.baseline.training import TemperatureCalibration

    return TemperatureCalibration(
        temperature=1.0,
        score_kind=predictor.score_kind,
        status="before_calibration",
    ).apply(raw)


def _validate_selection_lock(selection_path: Path, lock_path: Path) -> None:
    if not selection_path.is_file() or not lock_path.is_file():
        raise ExperimentError("selection lock is missing before test evaluation")
    expected = _sha256_file(selection_path)
    actual = lock_path.read_text(encoding="utf-8").strip()
    if expected != actual:
        raise ExperimentError("selection file changed after the lock was written")


def validate_selection_lock(selection_path: str | Path, lock_path: str | Path) -> None:
    """Public wrapper used by evaluation tooling and tests."""
    _validate_selection_lock(Path(selection_path), Path(lock_path))


def _build_selection(results: Sequence[ModelResult]) -> dict[str, Any]:
    ranking: list[dict[str, Any]] = []
    for result in results:
        metrics = result.validation_metrics
        ranking.append(
            {
                "model_id": result.spec.model_id,
                "f1_macro": metrics.get("f1_macro"),
                "log_loss": metrics.get("log_loss"),
                "accuracy": metrics.get("accuracy"),
                "calibration_ece": metrics.get("calibration", {}).get("ece"),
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
            "Highest validation macro-F1; tie-break lowest validation log loss; "
            "then lexicographic model_id. Test metrics are excluded."
        ),
        "locked_at": datetime.now(UTC).isoformat(),
        "selection_uses_test_metrics": False,
        "selected_model_id": selected,
        "validation_ranking": ranking,
    }


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _render_validation_leaderboard(
    selection: dict[str, Any], results: Sequence[ModelResult]
) -> str:
    by_id = {result.spec.model_id: result for result in results}
    lines = [
        "# Baseline validation leaderboard",
        "",
        ("Selection is based on validation macro-F1 only. Test metrics are not "
        "included in this ranking."),
        "",
        "| Rank | Model | Family | Features | CV macro-F1 | Val accuracy | Val macro-F1 | Val log loss | Val ECE |",
        "|---:|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for item in selection["validation_ranking"]:
        result = by_id[item["model_id"]]
        lines.append(
            f"| {item['rank']} | `{item['model_id']}` | {result.spec.family.value} | "
            f"{result.spec.feature_set.value} | {_fmt(result.tuning.cv_mean)} | "
            f"{_fmt(item['accuracy'])} | {_fmt(item['f1_macro'])} | "
            f"{_fmt(item['log_loss'])} | {_fmt(item['calibration_ece'])} |"
        )
    lines.extend(
        [
            "",
            f"Selected model: `{selection['selected_model_id']}`.",
            f"Locked at: {selection['locked_at']}.",
            "",
        ]
    )
    return "\n".join(lines)


def _render_test_report(
    selection: dict[str, Any], results: Sequence[ModelResult]
) -> str:
    lines = [
        "# Held-out test report",
        "",
        ("The selection lock was written before any test prediction. Test metrics "
        "are descriptive and did not influence model choice or calibration."),
        "",
        f"Selected model (validation): `{selection['selected_model_id']}`.",
        "",
        "| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE | Mean latency (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        metrics = result.test_metrics
        if metrics is None:
            continue
        latency = (result.test_latency or {}).get("per_record_ms", {}).get("mean")
        lines.append(
            f"| `{result.spec.model_id}` | {_fmt(metrics.get('accuracy'))} | "
            f"{_fmt(metrics.get('f1_macro'))} | "
            f"{_fmt(metrics.get('false_positive_rate_macro'))} | "
            f"{_fmt(metrics.get('false_negative_rate_macro'))} | "
            f"{_fmt(metrics.get('pr_auc_macro'))} | "
            f"{_fmt(metrics.get('roc_auc_macro'))} | "
            f"{_fmt(metrics.get('calibration', {}).get('ece'))} | "
            f"{_fmt(latency)} |"
        )
    lines.extend(
        [
            "",
            ("Test split: 12 records, 6 classes, 2 records per class. With this "
            "sample size a single error changes accuracy by ~0.083."),
            "",
        ]
    )
    return "\n".join(lines)


def _render_experiment_report(
    *,
    config: ExperimentConfig,
    dataset: BaselineDataset,
    selection: dict[str, Any],
    results: Sequence[ModelResult],
    failures: Sequence[dict[str, Any]],
    environment: dict[str, str],
    registry_errors: Sequence[str],
) -> str:
    lines = [
        f"# Baseline experiment report — {config.experiment_id}",
        "",
        f"- Config hash: `{config.fingerprint()}`",
        (f"- Dataset: `{dataset.result.manifest.dataset_id}` "
        f"v{dataset.result.manifest.version}"),
        f"- Dataset content hash: `{dataset.result.manifest.content_hash}`",
        f"- Split strategy: `{dataset.result.config.split_strategy}`",
        f"- Seed: {config.seed}",
        f"- Generated: {datetime.now(UTC).isoformat()}",
        f"- Python: {environment.get('python')}",
        f"- scikit-learn: {environment.get('scikit-learn')}",
        f"- Git commit: `{environment.get('git_commit') or 'unknown'}`"
        + (
            " (uncommitted working-tree changes were present)"
            if environment.get("git_dirty") == "true"
            else ""
        ),
        "",
        "## Protocol",
        "",
        "1. Fit TF-IDF vocabularies and numeric scalers within each CV training fold; refit on the full training split after model selection.",
        "2. Select hyperparameters with group-aware CV on the training split only.",
        "3. Fit temperature calibration on the validation split.",
        "4. Rank models by validation macro-F1 and write a selection lock.",
        "5. Evaluate the frozen models on the held-out test split once.",
        "",
        "## Data boundary",
        "",
        "| Split | Records | Groups | Label counts |",
        "|---|---:|---:|---|",
    ]
    for name in ("train", "validation", "test"):
        view = dataset.split(name)
        lines.append(
            f"| {name} | {len(view.records)} | {view.group_count()} | "
            f"{json.dumps(view.label_counts(), sort_keys=True)} |"
        )
    lines.extend(
        [
            "",
            "## Validation selection",
            "",
            f"Selected model: `{selection['selected_model_id']}`.",
            "Criterion: " + selection["criterion"],
            "",
            "| Rank | Model | Family | Features | Val macro-F1 | Val log loss | Val ECE |",
            "|---:|---|---|---|---:|---:|---:|",
        ]
    )
    by_id = {result.spec.model_id: result for result in results}
    for item in selection["validation_ranking"]:
        result = by_id[item["model_id"]]
        lines.append(
            f"| {item['rank']} | `{item['model_id']}` | {result.spec.family.value} | "
            f"{result.spec.feature_set.value} | {_fmt(item['f1_macro'])} | "
            f"{_fmt(item['log_loss'])} | {_fmt(item['calibration_ece'])} |"
        )
    lines.extend(
        [
            "",
            "## Held-out test metrics",
            "",
            "| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for result in results:
        metrics = result.test_metrics
        if metrics is None:
            continue
        lines.append(
            f"| `{result.spec.model_id}` | {_fmt(metrics.get('accuracy'))} | "
            f"{_fmt(metrics.get('f1_macro'))} | "
            f"{_fmt(metrics.get('false_positive_rate_macro'))} | "
            f"{_fmt(metrics.get('false_negative_rate_macro'))} | "
            f"{_fmt(metrics.get('pr_auc_macro'))} | "
            f"{_fmt(metrics.get('roc_auc_macro'))} | "
            f"{_fmt(metrics.get('calibration', {}).get('ece'))} |"
        )
    lines.extend(
        [
            "",
            "## Calibration and inference measurements",
            "",
            "| Model | Temperature | Status | Val log loss before | Val log loss after | Fit peak MB | Inference peak MB | Artifact KB | Mean latency ms |",
            "|---|---:|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for result in results:
        calibration = result.artifact_manifest.calibration
        fit_peak = result.tuning.fit_peak_bytes / (1024 * 1024)
        inference_peak = (
            (result.test_memory or {}).get("peak_bytes", 0) / (1024 * 1024)
        )
        artifact_kb = _artifact_size(result.artifact_dir) / 1024
        latency = (result.test_latency or {}).get("per_record_ms", {}).get("mean")
        lines.append(
            f"| `{result.spec.model_id}` | {_fmt(calibration.get('temperature'))} | "
            f"{calibration.get('status')} | "
            f"{_fmt(calibration.get('validation_log_loss_before'))} | "
            f"{_fmt(calibration.get('validation_log_loss_after'))} | "
            f"{fit_peak:.2f} | {inference_peak:.2f} | {artifact_kb:.1f} | "
            f"{_fmt(latency)} |"
        )
    lines.extend(["", "## Per-model validation details", ""])
    for result in results:
        metrics = result.validation_metrics
        lines.extend(
            [
                f"### `{result.spec.model_id}`",
                "",
                f"- Family: {result.spec.family.value}",
                f"- Features: {result.spec.feature_set.value}",
                f"- Best parameters: `{json.dumps(result.tuning.best_params, sort_keys=True)}`",
                (f"- CV macro-F1: {_fmt(result.tuning.cv_mean)} "
                f"(+/- {_fmt(result.tuning.cv_std)})"),
                f"- Validation macro-F1: {_fmt(metrics.get('f1_macro'))}",
                f"- Validation accuracy: {_fmt(metrics.get('accuracy'))}",
                f"- Validation PR-AUC: {_fmt(metrics.get('pr_auc_macro'))}",
                f"- Validation ROC-AUC: {_fmt(metrics.get('roc_auc_macro'))}",
                f"- Validation ECE: {_fmt(metrics.get('calibration', {}).get('ece'))}",
                f"- Validation OOV rate: {_fmt(result.oov_rate_validation)}",
                f"- Test OOV rate: {_fmt(result.test_oov_rate)}",
                f"- Artifact: `{result.artifact_dir}`",
                "",
            ]
        )
    lines.extend(["## Failures and warnings", ""])
    if failures:
        for failure in failures:
            lines.append(
                f"- `{failure['model_id']}` failed: {failure['error_type']}: "
                f"{failure['message']}"
            )
    else:
        lines.append("- No model failed.")
    if registry_errors:
        for error in registry_errors:
            lines.append(f"- Registry: {error}")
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
            "```powershell",
            "python -m ml_engine.training.train --config "
            + str(Path("ml_engine/models/baseline/configs/baseline_v1.json"))
            + " --output ml_engine/experiments",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def _render_readme(run_dir: Path, selection: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"# Baseline run `{run_dir.name}`",
            "",
            f"Selected model: `{selection['selected_model_id']}`.",
            "",
            "Files:",
            "",
            "- `run.json` — configuration, environment, selection and summaries.",
            "- `selection.json` / `selection.lock` — frozen validation selection before test.",
            "- `leaderboard.md` — validation ranking.",
            "- `test_report.md` — held-out test metrics.",
            "- `experiment_report.md` — full measured report and limitations.",
            "- `models/<model>/` — hash-verified skops artifacts.",
            "- `metrics/<model>.validation.json` and `.test.json` — full metrics.",
            "- `predictions/<model>.*.jsonl` — per-record predictions.",
            "",
            "Test metrics are descriptive and did not affect selection.",
            "",
        ]
    )


def run_baseline_experiment(
    config: ExperimentConfig | None = None,
    *,
    dataset: BaselineDataset | None = None,
    output_root: str | Path = "ml_engine/experiments",
    registry_path: str | Path = "ml_engine/models/registry.json",
    evaluate_test: bool = True,
    register: bool = True,
    allow_registry_replace: bool = False,
    model_ids: Sequence[str] | None = None,
    run_name: str | None = None,
    tuner: Callable[..., TuningResult] | None = None,
    should_stop: Callable[[Sequence[ModelResult]], bool] | None = None,
    on_model_complete: Callable[[ModelResult], None] | None = None,
    on_model_failure: Callable[[dict[str, Any]], None] | None = None,
    resume_results: Sequence[ModelResult] = (),
    run_dir: str | Path | None = None,
) -> ExperimentResult:
    """Run the full reproducible baseline protocol.

    The optional hooks keep the original behaviour intact while allowing a
    training orchestrator to checkpoint after each model, track metrics and
    resume from verified artifacts. ``resume_results`` must have been produced
    by the same experiment configuration and dataset; the caller is responsible
    for verifying that before calling this function.
    """
    resolved_config = config or default_experiment_config()
    resolved_dataset = dataset or load_synthetic_dataset(resolved_config.preprocessing)
    resolved_dataset.assert_isolated()
    output_dir = Path(output_root)
    run_id = run_name or (
        f"{resolved_config.experiment_id}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
        f"-{resolved_config.fingerprint()[7:15]}"
    )
    resumed_results = list(resume_results)
    resumed_ids = {result.spec.model_id for result in resumed_results}
    if len(resumed_ids) != len(resumed_results):
        raise ExperimentError("resume_results contains duplicate model ids")
    if run_dir is not None:
        resolved_run_dir = Path(run_dir)
        existing_artifacts = (
            resolved_run_dir / "models"
        ).is_dir() and any((resolved_run_dir / "models").iterdir())
        if existing_artifacts and not resumed_results:
            raise ExperimentError(
                f"run directory already contains model artifacts: {resolved_run_dir}; "
                "pass resume_results to append a resumed run"
            )
        resolved_run_dir.mkdir(parents=True, exist_ok=True)
    else:
        resolved_run_dir = _unique_run_dir(output_dir, run_id)
        resolved_run_dir.mkdir(parents=True, exist_ok=False)
    run_dir = resolved_run_dir
    for subdirectory in (
        "models",
        "metrics",
        "predictions",
        "cv",
        "failures",
        "latency",
        "memory",
    ):
        (run_dir / subdirectory).mkdir(exist_ok=True)
    started_at = datetime.now(UTC)
    environment = _environment()
    config_hash = resolved_config.fingerprint()
    _write_json(
        run_dir / "run.json",
        {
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
            "test_evaluation_policy": (
                "Selection and calibration are frozen before test evaluation; "
                "test metrics are descriptive only."
            ),
            "resumed_model_ids": sorted(resumed_ids),
        },
    )
    _write_json(
        run_dir / "dataset_reference.json",
        resolved_dataset.result.manifest.research_reference.model_dump(mode="json"),
    )

    requested = set(model_ids) if model_ids else None
    selected_specs = list(resolved_config.selected_models())
    selected_ids = {spec.model_id for spec in selected_specs}
    unknown_resumed = resumed_ids - selected_ids
    if unknown_resumed:
        raise ExperimentError(
            "resume results contain unknown model ids: "
            + ", ".join(sorted(unknown_resumed))
        )
    if requested is not None:
        unknown_requested = requested - selected_ids
        if unknown_requested:
            raise ExperimentError(
                "unknown model ids: " + ", ".join(sorted(unknown_requested))
            )
        resumed_results = [
            result for result in resumed_results if result.spec.model_id in requested
        ]
        resumed_ids = {result.spec.model_id for result in resumed_results}
    specs = [
        spec
        for spec in selected_specs
        if (requested is None or spec.model_id in requested)
        and spec.model_id not in resumed_ids
    ]

    registry = ModelRegistry(registry_path)
    results: list[ModelResult] = list(resumed_results)
    failures: list[dict[str, Any]] = []
    registry_errors: list[str] = []
    stopped_early = False
    stop_reason: str | None = None
    resolved_tuner = tuner or tune_model
    repo_root = Path(__file__).resolve().parents[3]

    for spec in specs:
        try:
            feature_config = spec.feature_config(resolved_config.features)
            features = build_feature_bundle(
                spec.feature_set, feature_config, resolved_dataset.train.records
            )
            folds = (
                FoldAssignment(folds=(), n_splits=0)
                if spec.family is ModelFamily.RULE_BASED
                else make_group_folds(
                    resolved_dataset.train.labels,
                    resolved_dataset.train.groups,
                    max_splits=resolved_config.cv_folds,
                    seed=resolved_config.seed,
                )
            )
            _write_json(
                run_dir / "cv" / f"{spec.model_id}.folds.json",
                {
                    "n_splits": folds.n_splits,
                    "warnings": list(folds.warnings),
                    "coverage": fold_class_coverage(resolved_dataset.train.labels, folds),
                    "folds": [
                        {
                            "fold": fold.index,
                            "train_indices": list(fold.train_indices),
                            "validation_indices": list(fold.validation_indices),
                            "train_groups": list(fold.train_groups),
                            "validation_groups": list(fold.validation_groups),
                        }
                        for fold in folds.folds
                    ],
                },
            )
            tuning = resolved_tuner(
                features,
                resolved_dataset.train.records,
                resolved_dataset.train.labels,
                folds,
                spec,
            )
            classes = tuple(sorted(set(resolved_dataset.train.labels)))
            predictor = make_predictor(
                tuning=tuning, spec=spec, features=features, classes=classes
            )
            before_probabilities = _calibration_before(
                predictor, resolved_dataset.validation.records
            )
            before_predictions = [
                classes[int(index)] for index in np.argmax(before_probabilities, axis=1)
            ]
            validation_before = classification_metrics(
                resolved_dataset.validation.labels,
                before_predictions,
                before_probabilities,
                classes,
                calibration_bins=resolved_config.calibration_bins,
            )
            predictor.fit_calibration(
                resolved_dataset.validation.records,
                resolved_dataset.validation.labels,
                method=spec.calibration,
            )
            validation_metrics = classification_metrics(
                resolved_dataset.validation.labels,
                predictor.predict(resolved_dataset.validation.records),
                predictor.predict_proba(resolved_dataset.validation.records),
                classes,
                calibration_bins=resolved_config.calibration_bins,
            )
            model_version = (
                registry.next_version(spec.model_id, base=spec.base_version)
                if register
                else spec.base_version
            )
            artifact_manifest = save_model_artifact(
                run_dir / "models" / spec.model_id,
                predictor=predictor,
                spec=spec,
                model_version=model_version,
                experiment_id=resolved_config.experiment_id,
                experiment_config_hash=config_hash,
                dataset_reference=resolved_dataset.result.manifest.research_reference,
                tuning=tuning,
                validation_metrics=validation_metrics,
                limitations=resolved_config.limitations,
            )
            _write_json(
                run_dir / "cv" / f"{spec.model_id}.json",
                tuning.to_dict(),
            )
            _write_json(
                run_dir / "metrics" / f"{spec.model_id}.validation.json",
                validation_metrics,
            )
            _write_json(
                run_dir / "metrics" / f"{spec.model_id}.validation_before_calibration.json",
                validation_before,
            )
            _write_jsonl(
                run_dir / "predictions" / f"{spec.model_id}.validation.jsonl",
                _prediction_rows(
                    resolved_dataset.validation.records,
                    resolved_dataset.validation.labels,
                    predictor.predict(resolved_dataset.validation.records).tolist(),
                    predictor.predict_proba(resolved_dataset.validation.records),
                    classes,
                ),
            )
            result = ModelResult(
                spec=spec,
                model_version=model_version,
                tuning=tuning,
                features=features,
                predictor=predictor,
                validation_metrics_before=validation_before,
                validation_metrics=validation_metrics,
                artifact_dir=run_dir / "models" / spec.model_id,
                artifact_manifest=artifact_manifest,
                oov_rate_validation=features.oov_rate(resolved_dataset.validation.records),
                warnings=tuple(
                    dict.fromkeys(
                        (
                            *folds.warnings,
                            *tuning.warnings,
                            *validation_metrics.get("warnings", ()),
                        )
                    )
                ),
            )
            results.append(result)
            if on_model_complete is not None:
                try:
                    on_model_complete(result)
                except Exception as exc:
                    raise _TrainingHookError(
                        f"on_model_complete failed for {spec.model_id}: "
                        f"{type(exc).__name__}: {exc}"
                    ) from exc
            print(
                f"[baseline] {spec.model_id}: validation macro-F1 "
                f"{validation_metrics.get('f1_macro'):.4f}"
            )
            if should_stop is not None and should_stop(results):
                stopped_early = True
                stop_reason = "early_stopping_patience"
                print("[baseline] early stopping requested; remaining models skipped")
                break
        except _TrainingHookError:
            raise
        except Exception as exc:  # noqa: BLE001 - failures must be recorded, not hidden
            failure = {
                "model_id": spec.model_id,
                "error_type": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(limit=8),
            }
            failures.append(failure)
            _write_json(run_dir / "failures" / f"{spec.model_id}.json", failure)
            if on_model_failure is not None:
                try:
                    on_model_failure(failure)
                except Exception as callback_exc:  # noqa: BLE001 - keep original failure
                    print(
                        "[baseline] failure callback raised "
                        f"{type(callback_exc).__name__}: {callback_exc}"
                    )
            print(f"[baseline] {spec.model_id}: FAILED {type(exc).__name__}: {exc}")

    if not results:
        selection = _build_selection(())
        _write_json(run_dir / "selection.json", selection)
        _write_json(run_dir / "run.json", _completed_run_payload(
            run_dir,
            resolved_config,
            environment,
            resolved_dataset,
            selection,
            results,
            failures,
            stopped_early=stopped_early,
            stop_reason=stop_reason,
            resumed_model_ids=sorted(resumed_ids),
        ))
        raise ExperimentError("all baseline models failed; see failures/")

    selection = _build_selection(results)
    selection_path = run_dir / "selection.json"
    _write_json(selection_path, selection)
    lock_path = run_dir / "selection.lock"
    lock_path.write_text(_sha256_file(selection_path) + "\n", encoding="utf-8")
    _write_json(run_dir / "leaderboard.json", selection)

    if evaluate_test:
        _validate_selection_lock(selection_path, lock_path)
        for result in results:
            test_probabilities = result.predictor.predict_proba(
                resolved_dataset.test.records
            )
            test_predictions = result.predictor.predict(resolved_dataset.test.records)
            test_metrics = classification_metrics(
                resolved_dataset.test.labels,
                test_predictions,
                test_probabilities,
                result.predictor.classes,
                calibration_bins=resolved_config.calibration_bins,
            )
            latency = measure_inference_latency(
                result.predictor,
                resolved_dataset.test.records,
                repeats=resolved_config.latency_repeats,
            )
            memory = measure_callable_memory(
                lambda predictor=result.predictor: predictor.predict_proba(
                    resolved_dataset.test.records
                )
            )
            result.test_metrics = test_metrics
            result.test_latency = latency
            result.test_memory = memory
            result.test_oov_rate = result.features.oov_rate(
                resolved_dataset.test.records
            )
            _write_json(
                run_dir / "metrics" / f"{result.spec.model_id}.test.json",
                test_metrics,
            )
            _write_jsonl(
                run_dir / "predictions" / f"{result.spec.model_id}.test.jsonl",
                _prediction_rows(
                    resolved_dataset.test.records,
                    resolved_dataset.test.labels,
                    test_predictions.tolist(),
                    test_probabilities,
                    result.predictor.classes,
                ),
            )
            _write_json(
                run_dir / "latency" / f"{result.spec.model_id}.json", latency
            )
            _write_json(
                run_dir / "memory" / f"{result.spec.model_id}.json", memory
            )
            print(
                f"[baseline] {result.spec.model_id}: test macro-F1 "
                f"{test_metrics.get('f1_macro'):.4f}"
            )
        _validate_selection_lock(selection_path, lock_path)

    if register:
        for result in results:
            artifact_path = artifact_reference(result.artifact_dir, root=repo_root)
            entry = build_entry(
                manifest=result.artifact_manifest,
                artifact_path=artifact_path,
                validation_metrics=result.validation_metrics,
                test_metrics=result.test_metrics,
                limitations=resolved_config.limitations,
            )
            try:
                action = registry.register(entry, allow_replace=allow_registry_replace)
                print(f"[baseline] registry {action}: {entry.model_id} v{entry.model_version}")
            except RegistryConflict as exc:
                registry_errors.append(str(exc))
                print(f"[baseline] registry conflict: {exc}")

    leaderboard = _render_validation_leaderboard(selection, results)
    (run_dir / "leaderboard.md").write_text(leaderboard, encoding="utf-8")
    test_report = _render_test_report(selection, results)
    (run_dir / "test_report.md").write_text(test_report, encoding="utf-8")
    experiment_report = _render_experiment_report(
        config=resolved_config,
        dataset=resolved_dataset,
        selection=selection,
        results=results,
        failures=failures,
        environment=environment,
        registry_errors=registry_errors,
    )
    (run_dir / "experiment_report.md").write_text(
        experiment_report, encoding="utf-8"
    )
    (run_dir / "README.md").write_text(
        _render_readme(run_dir, selection), encoding="utf-8"
    )
    _write_json(
        run_dir / "run.json",
        _completed_run_payload(
            run_dir,
            resolved_config,
            environment,
            resolved_dataset,
            selection,
            results,
            failures,
            registry_errors,
            stopped_early=stopped_early,
            stop_reason=stop_reason,
            resumed_model_ids=sorted(resumed_ids),
        ),
    )
    return ExperimentResult(
        run_dir=run_dir,
        config=resolved_config,
        dataset=resolved_dataset,
        selection=selection,
        results=tuple(results),
        failures=tuple(failures),
        registry_errors=tuple(registry_errors),
        stopped_early=stopped_early,
        stop_reason=stop_reason,
    )


def _completed_run_payload(
    run_dir: Path,
    config: ExperimentConfig,
    environment: dict[str, str],
    dataset: BaselineDataset,
    selection: dict[str, Any],
    results: Sequence[ModelResult],
    failures: Sequence[dict[str, Any]],
    registry_errors: Sequence[str] = (),
    *,
    stopped_early: bool = False,
    stop_reason: str | None = None,
    resumed_model_ids: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "experiment_schema_version": EXPERIMENT_SCHEMA_VERSION,
        "run_id": run_dir.name,
        "completed_at": datetime.now(UTC).isoformat(),
        "config": config.model_dump(mode="json"),
        "config_hash": config.fingerprint(),
        "environment": environment,
        "dataset": dataset.summary(),
        "dataset_reference": dataset.result.manifest.research_reference.model_dump(
            mode="json"
        ),
        "test_evaluation_policy": (
            "Selection and calibration are frozen before test evaluation; "
            "test metrics are descriptive only."
        ),
        "selection": selection,
        "models": [result.summary() for result in results],
        "failures": list(failures),
        "registry_errors": list(registry_errors),
        "stopped_early": stopped_early,
        "stop_reason": stop_reason,
        "resumed_model_ids": list(resumed_model_ids),
    }


def evaluate_saved_artifact(
    artifact_dir: str | Path,
    *,
    split: str = "test",
    dataset: BaselineDataset | None = None,
    output_dir: str | Path | None = None,
    calibration_bins: int = 10,
    latency_repeats: int = 20,
) -> dict[str, Any]:
    """Evaluate an already-frozen artifact without retraining or tuning."""
    if split not in {"train", "validation", "test"}:
        raise ExperimentError(f"unknown split {split!r}")
    if split == "test":
        # This is allowed only as a final descriptive evaluation. The caller is
        # responsible for not feeding the result back into model selection.
        pass
    loaded = load_model_artifact(artifact_dir)
    resolved_dataset = dataset or load_synthetic_dataset()
    view = resolved_dataset.split(split)
    probabilities = loaded.predictor.predict_proba(view.records)
    predictions = loaded.predictor.predict(view.records)
    metrics = classification_metrics(
        view.labels,
        predictions,
        probabilities,
        loaded.predictor.classes,
        calibration_bins=calibration_bins,
    )
    latency = measure_inference_latency(
        loaded.predictor, view.records, repeats=latency_repeats
    )
    metrics["split"] = split
    metrics["artifact_hash"] = loaded.artifact_hash
    metrics["model_id"] = loaded.manifest.model_id
    metrics["model_version"] = loaded.manifest.model_version
    metrics["latency"] = latency
    if output_dir is not None:
        target = Path(output_dir)
        _write_json(target / "metrics.json", metrics)
        _write_jsonl(
            target / "predictions.jsonl",
            _prediction_rows(
                view.records,
                view.labels,
                predictions.tolist(),
                probabilities,
                loaded.predictor.classes,
            ),
        )
    return metrics
