"""Configuration-driven training orchestration with tracking and recovery.

This module composes the existing baseline experiment rather than duplicating
its training, calibration, artifact or registry logic. It adds the surrounding
pipeline: profile resolution, dataset version capture, experiment tracking,
resource monitoring, per-model checkpoints, resume, early stopping and report
generation.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ml_engine.models.baseline.config import (
    ExperimentConfig,
    default_experiment_config,
)
from ml_engine.models.baseline.data import BaselineDataset, load_synthetic_dataset
from ml_engine.models.baseline.experiment import (
    ExperimentError,
    ExperimentResult,
    ModelResult,
    run_baseline_experiment,
    validate_selection_lock,
)
from ml_engine.models.baseline.serialization import artifact_reference
from ml_engine.training.checkpointing import (
    CheckpointStore,
    reconstruct_model_results,
)
from ml_engine.training.monitoring import ResourceMonitor
from ml_engine.training.optimization import (
    OptimizationResult,
    PatienceEarlyStopping,
    TrackingTuner,
)
from ml_engine.training.preprocessing import dataset_version_info
from ml_engine.training.profiles import (
    CheckpointConfig,
    EarlyStoppingConfig,
    TrackingBackend,
    TrainingProfile,
    TuningConfig,
    get_training_profile,
    profile_summary,
)
from ml_engine.training.schema import stable_seed
from ml_engine.training.tracking import (
    ExperimentTracker,
    collect_hardware,
    collect_software_versions,
    tracker_summary,
)

PIPELINE_SCHEMA_VERSION = "1.0.0"
DEFAULT_PROFILE = "gpu_standard"


class PipelineError(RuntimeError):
    """The training pipeline cannot proceed safely."""


@dataclass
class PipelineResult:
    run_dir: Path
    profile: TrainingProfile
    experiment: ExperimentResult | None
    metadata_path: Path | None
    report_path: Path | None
    checkpoint_path: Path | None
    tracker: ExperimentTracker | None
    resumed: bool = False
    dry_run: bool = False
    plan: dict[str, Any] | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def incomplete(self) -> bool:
        if self.dry_run or self.experiment is None:
            return True
        return bool(
            self.experiment.failures
            or self.experiment.stopped_early
            or not self.experiment.results
            or any(result.test_metrics is None for result in self.experiment.results)
        )

    def summary(self) -> dict[str, Any]:
        selected = _selected_result(self.experiment)
        payload: dict[str, Any] = {
            "ok": self.experiment is not None or self.dry_run,
            "run_dir": str(self.run_dir),
            "profile": self.profile.name,
            "resumed": self.resumed,
            "dry_run": self.dry_run,
            "incomplete": self.incomplete,
            "selected_model_id": (
                self.experiment.selection.get("selected_model_id")
                if self.experiment
                else None
            ),
            "selected_validation_macro_f1": (
                selected.validation_metrics.get("f1_macro") if selected else None
            ),
            "selected_test_macro_f1": (
                selected.test_metrics.get("f1_macro")
                if selected and selected.test_metrics
                else None
            ),
            "models_evaluated": (
                [result.spec.model_id for result in self.experiment.results]
                if self.experiment
                else []
            ),
            "failures": (
                [item.get("model_id") for item in self.experiment.failures]
                if self.experiment
                else []
            ),
            "metadata_path": str(self.metadata_path) if self.metadata_path else None,
            "report_path": str(self.report_path) if self.report_path else None,
            "checkpoint_path": (
                str(self.checkpoint_path) if self.checkpoint_path else None
            ),
            "tracking": tracker_summary(self.tracker) if self.tracker else None,
            "notes": list(self.notes),
        }
        if self.plan is not None:
            payload["plan"] = self.plan
        return payload


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(_jsonable(value), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _metric_subset(metrics: Mapping[str, Any] | None) -> dict[str, Any] | None:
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
        "pr_auc_macro",
        "roc_auc_macro",
        "log_loss",
        "brier_score_multiclass",
        "n_samples",
    )
    subset = {key: metrics.get(key) for key in keys}
    calibration = metrics.get("calibration") or {}
    subset["calibration_ece_top_label"] = calibration.get("ece")
    subset["calibration_ece_classwise_macro"] = calibration.get(
        "ece_classwise_macro"
    )
    return subset


def _selected_result(experiment: ExperimentResult | None) -> ModelResult | None:
    if experiment is None:
        return None
    selected_id = experiment.selection.get("selected_model_id")
    return next(
        (item for item in experiment.results if item.spec.model_id == selected_id),
        None,
    )


def _artifact_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _artifact_reference(path: Path) -> str:
    repo_root = Path(__file__).resolve().parents[2]
    try:
        return artifact_reference(path, root=repo_root)
    except Exception:  # noqa: BLE001 - path reporting must not fail a run
        return str(path)


def build_training_plan(
    *,
    profile: TrainingProfile,
    config: ExperimentConfig,
    model_ids: Sequence[str] | None,
    evaluate_test: bool,
    register_models: bool,
    tuning: TuningConfig,
    early_stopping: EarlyStoppingConfig,
    output_root: str | Path,
    registry_path: str | Path,
) -> dict[str, Any]:
    selected = list(model_ids) if model_ids else [
        spec.model_id for spec in config.selected_models()
    ]
    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "profile": profile_summary(profile),
        "experiment_id": config.experiment_id,
        "config_hash": config.fingerprint(),
        "dataset": {
            "dataset_id": config.preprocessing.dataset_id,
            "dataset_version": config.preprocessing.dataset_version,
            "seed": config.preprocessing.seed,
            "split_strategy": config.preprocessing.split_strategy,
            "source": "bundled synthetic source",
        },
        "models": selected,
        "cv_folds": config.cv_folds,
        "tuning": tuning.model_dump(mode="json"),
        "early_stopping": early_stopping.model_dump(mode="json"),
        "evaluate_test": evaluate_test,
        "register_models": register_models,
        "output_root": str(output_root),
        "registry_path": str(registry_path),
        "test_isolation": {
            "features_fit_on": "train",
            "tuning_on": "train with group-aware CV",
            "calibration_on": "validation",
            "selection_before_test": True,
            "test_metrics_descriptive_only": True,
        },
        "estimated_work": {
            "models": len(selected),
            "cv_folds": config.cv_folds,
            "tuning_trials_per_model": tuning.n_trials or "all configured candidates",
        },
    }


class TrainingPipeline:
    """Resolve a profile, run the baseline experiment and record evidence."""

    def __init__(
        self,
        profile: TrainingProfile | None = None,
        config: ExperimentConfig | None = None,
        *,
        output_root: str | Path | None = None,
        registry_path: str | Path | None = None,
        tracking_backend: TrackingBackend | str | None = None,
        tuning: TuningConfig | None = None,
        early_stopping: EarlyStoppingConfig | None = None,
        checkpointing: CheckpointConfig | None = None,
        evaluate_test: bool | None = None,
        register_models: bool | None = None,
        model_ids: Sequence[str] | None = None,
        seed: int | None = None,
        cv_folds: int | None = None,
        resume: bool = False,
        run_id: str | None = None,
        allow_registry_replace: bool = False,
        dry_run: bool = False,
    ) -> None:
        self.profile = profile or get_training_profile(DEFAULT_PROFILE)
        self.config = self._resolve_config(
            config or default_experiment_config(), seed=seed, cv_folds=cv_folds
        )
        self.output_root = Path(output_root or self.profile.output_root)
        self.registry_path = Path(registry_path or self.profile.registry_path)
        self.tracking_backend = (
            TrackingBackend(tracking_backend)
            if tracking_backend is not None
            else self.profile.tracking.backend
        )
        self.tuning = tuning or self.profile.tuning
        self.early_stopping = early_stopping or self.profile.early_stopping
        self.checkpointing = checkpointing or self.profile.checkpointing
        self.evaluate_test = (
            self.profile.evaluate_test if evaluate_test is None else evaluate_test
        )
        self.register_models = (
            self.profile.register_models
            if register_models is None
            else register_models
        )
        self.model_ids = (
            tuple(model_ids)
            if model_ids is not None
            else (self.profile.model_ids or None)
        )
        self.resume = resume
        self.run_id = run_id
        self.allow_registry_replace = allow_registry_replace
        self.dry_run = dry_run
        self._validate_model_ids()

    def _resolve_config(
        self,
        config: ExperimentConfig,
        *,
        seed: int | None,
        cv_folds: int | None,
    ) -> ExperimentConfig:
        resolved_seed = seed if seed is not None else self.profile.seed
        resolved_folds = cv_folds if cv_folds is not None else self.profile.cv_folds
        updates: dict[str, Any] = {}
        if resolved_seed is not None and resolved_seed != config.seed:
            updates["seed"] = resolved_seed
            updates["preprocessing"] = config.preprocessing.model_copy(
                update={"seed": resolved_seed}
            )
        if resolved_folds is not None and resolved_folds != config.cv_folds:
            updates["cv_folds"] = resolved_folds
        return config.model_copy(update=updates) if updates else config

    def _validate_model_ids(self) -> None:
        if self.model_ids is None:
            return
        known = {spec.model_id for spec in self.config.selected_models()}
        unknown = sorted(set(self.model_ids) - known)
        if unknown:
            raise PipelineError(
                "unknown or disabled model ids: " + ", ".join(unknown)
            )

    def _make_run_id(self) -> str:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        config_fragment = self.config.fingerprint()[7:15]
        profile_fragment = self.profile.fingerprint()[7:15]
        return (
            f"{self.config.experiment_id}-{self.profile.name}-"
            f"{timestamp}-{config_fragment}-{profile_fragment}"
        )

    def _resolve_run_dir(self, run_id: str) -> Path:
        run_dir = self.output_root / run_id
        if run_dir.exists() and any(run_dir.iterdir()):
            raise PipelineError(
                f"run directory already exists and is not empty: {run_dir}; "
                "use --resume or choose another --run-id"
            )
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    def _load_resume_store(
        self,
        *,
        dataset: BaselineDataset,
    ) -> CheckpointStore:
        if self.run_id:
            checkpoint_dir = self.checkpointing.directory
            candidate = (
                self.output_root
                / self.run_id
                / checkpoint_dir
                / "checkpoint.json"
            )
            store = CheckpointStore.load(candidate)
        else:
            store = CheckpointStore.find_latest(
                self.output_root,
                profile_name=self.profile.name,
                directory=self.checkpointing.directory,
            )
            if store is None:
                raise PipelineError(
                    f"no resumable checkpoint found under {self.output_root} "
                    f"for profile {self.profile.name!r}"
                )
        store.require_compatible(
            profile=self.profile, config=self.config, dataset=dataset
        )
        return store

    def run(self) -> PipelineResult:
        dataset = load_synthetic_dataset(self.config.preprocessing)
        dataset.assert_isolated()
        dataset_info = dataset_version_info(dataset.result)
        plan = build_training_plan(
            profile=self.profile,
            config=self.config,
            model_ids=self.model_ids,
            evaluate_test=self.evaluate_test,
            register_models=self.register_models,
            tuning=self.tuning,
            early_stopping=self.early_stopping,
            output_root=self.output_root,
            registry_path=self.registry_path,
        )
        if self.dry_run:
            run_dir = self.output_root / (self.run_id or self._make_run_id())
            return PipelineResult(
                run_dir=run_dir,
                profile=self.profile,
                experiment=None,
                metadata_path=None,
                report_path=None,
                checkpoint_path=None,
                tracker=None,
                resumed=False,
                dry_run=True,
                plan=plan,
                notes=("dry run; no dataset training, artifact or registry write",),
            )

        started_at = _utc_now()
        store: CheckpointStore | None = None
        prior_results: list[ModelResult] = []
        resumed = False
        run_id = self.run_id or self._make_run_id()
        if self.resume:
            if not self.checkpointing.enabled:
                raise PipelineError(
                    "resume requested but checkpointing is disabled in the profile"
                )
            store = self._load_resume_store(dataset=dataset)
            run_dir = store.run_dir
            run_id = store.state.run_id
            resumed = True
            prior_results, invalid = reconstruct_model_results(
                run_dir,
                config=self.config,
                dataset=dataset,
                completed_model_ids=store.state.completed_models,
            )
            if invalid:
                store.state.completed_models = [
                    item
                    for item in store.state.completed_models
                    if item not in set(invalid)
                ]
                store.state.notes.append(
                    "invalid checkpoint artifacts will be retrained: "
                    + ", ".join(sorted(invalid))
                )
                store.save()
        else:
            run_dir = self._resolve_run_dir(run_id)

        tracker: ExperimentTracker | None = None
        monitor: ResourceMonitor | None = None
        tuner = TrackingTuner(
            tuning=self.tuning,
            early_stopping=self.early_stopping,
            seed=self.config.seed,
        )
        model_early = PatienceEarlyStopping(self.early_stopping)
        for result in prior_results:
            score = result.validation_metrics.get("f1_macro")
            if score is not None:
                model_early.update(float(score))
        stop_requested = False

        try:
            if store is None and self.checkpointing.enabled:
                store = CheckpointStore.create(
                    run_dir,
                    profile=self.profile,
                    config=self.config,
                    dataset=dataset,
                    run_id=run_id,
                    directory=self.checkpointing.directory,
                )
            if store is not None:
                store.mark_phase("starting")
            tracker = ExperimentTracker.create(
                run_dir / "tracking",
                backend=self.tracking_backend,
                experiment_name=self.profile.tracking.experiment_name,
                run_id=run_id,
                tracking_uri=self.profile.tracking.tracking_uri,
                mlflow_run_id=store.state.mlflow_run_id if store else None,
            )
            tracker.start(
                params={
                    "profile": profile_summary(self.profile),
                    "experiment": self.config.model_dump(mode="json"),
                    "config_hash": self.config.fingerprint(),
                    "profile_hash": self.profile.fingerprint(),
                    "dataset_version": dataset_info,
                    "seed": self.config.seed,
                    "model_ids": list(self.model_ids) if self.model_ids else "all",
                    "tuning": self.tuning.model_dump(mode="json"),
                    "early_stopping": self.early_stopping.model_dump(mode="json"),
                    "software": collect_software_versions(),
                    "hardware": collect_hardware(),
                },
                tags={
                    "pipeline_schema_version": PIPELINE_SCHEMA_VERSION,
                    "profile": self.profile.name,
                    "experiment_id": self.config.experiment_id,
                    "dataset_id": dataset_info["dataset_id"],
                    "dataset_version": dataset_info["dataset_version"],
                    "dataset_content_hash": dataset_info["content_hash"],
                    "seed": str(self.config.seed),
                    "resumed": str(resumed).lower(),
                },
            )
            if store is not None:
                store.set_tracking(
                    backend=tracker.backend.value,
                    mlflow_run_id=tracker.mlflow_run_id,
                )
            monitor = ResourceMonitor().start()

            def on_model_complete(result: ModelResult) -> None:
                nonlocal stop_requested
                if monitor is not None:
                    monitor.sample(f"model:{result.spec.model_id}")
                summary = result.summary()
                if store is not None:
                    store.mark_model_completed(
                        result.spec.model_id,
                        summary,
                        artifact_hash=result.artifact_manifest.artifact_hash,
                    )
                if tracker is None:
                    return
                tracker.log_params(
                    {
                        f"model.{result.spec.model_id}.hyperparameters": (
                            result.tuning.best_params
                        ),
                        f"model.{result.spec.model_id}.family": (
                            result.spec.family.value
                        ),
                        f"model.{result.spec.model_id}.feature_set": (
                            result.spec.feature_set.value
                        ),
                        f"model.{result.spec.model_id}.model_version": (
                            result.model_version
                        ),
                        f"model.{result.spec.model_id}.artifact_hash": (
                            result.artifact_manifest.artifact_hash
                        ),
                    }
                )
                tracker.log_metrics(
                    {
                        f"model.{result.spec.model_id}.validation.f1_macro": (
                            result.validation_metrics.get("f1_macro")
                        ),
                        f"model.{result.spec.model_id}.validation.log_loss": (
                            result.validation_metrics.get("log_loss")
                        ),
                        f"model.{result.spec.model_id}.validation.accuracy": (
                            result.validation_metrics.get("accuracy")
                        ),
                        f"model.{result.spec.model_id}.cv.mean_macro_f1": (
                            result.tuning.cv_mean
                        ),
                    }
                )
                if self.profile.tracking.log_artifacts:
                    tracker.log_artifact(
                        result.artifact_dir,
                        artifact_path=f"models/{result.spec.model_id}",
                    )
                    metrics_file = (
                        run_dir
                        / "metrics"
                        / f"{result.spec.model_id}.validation.json"
                    )
                    if metrics_file.is_file():
                        tracker.log_artifact(
                            metrics_file, artifact_path="metrics"
                        )
                    cv_file = run_dir / "cv" / f"{result.spec.model_id}.json"
                    if cv_file.is_file():
                        tracker.log_artifact(cv_file, artifact_path="cv")
                score = result.validation_metrics.get("f1_macro")
                if score is not None and model_early.update(float(score)):
                    stop_requested = True
                    tracker.set_tags(
                        {
                            "early_stopping": "triggered",
                            "early_stopping_best_model": (
                                result.spec.model_id
                            ),
                        }
                    )

            def on_model_failure(failure: dict[str, Any]) -> None:
                model_id = str(failure.get("model_id", "unknown"))
                if store is not None:
                    store.mark_model_failed(
                        model_id,
                        f"{failure.get('error_type')}: {failure.get('message')}",
                    )
                if tracker is not None:
                    tracker.set_tags(
                        {
                            f"failure.{model_id}.type": str(
                                failure.get("error_type", "unknown")
                            ),
                            f"failure.{model_id}.message": str(
                                failure.get("message", "")
                            )[:1_000],
                        }
                    )
                    failure_file = run_dir / "failures" / f"{model_id}.json"
                    if failure_file.is_file():
                        tracker.log_artifact(
                            failure_file, artifact_path="failures"
                        )

            experiment = run_baseline_experiment(
                self.config,
                dataset=dataset,
                output_root=self.output_root,
                registry_path=self.registry_path,
                evaluate_test=self.evaluate_test,
                register=self.register_models,
                allow_registry_replace=self.allow_registry_replace,
                model_ids=self.model_ids,
                run_name=run_id,
                tuner=tuner,
                should_stop=(
                    (lambda _results: stop_requested)
                    if self.early_stopping.enabled
                    else None
                ),
                on_model_complete=on_model_complete,
                on_model_failure=on_model_failure,
                resume_results=prior_results,
                run_dir=run_dir,
            )
            if monitor is not None:
                monitor.stop()
            metadata = build_run_metadata(
                profile=self.profile,
                config=self.config,
                dataset=dataset,
                dataset_info=dataset_info,
                experiment=experiment,
                tuner=tuner,
                monitor=monitor,
                tracker=tracker,
                started_at=started_at,
                resumed=resumed,
                resumed_model_ids=[
                    result.spec.model_id for result in prior_results
                ],
            )
            metadata_path = run_dir / "training_run.json"
            report_path = run_dir / "training_report.md"
            _write_json(metadata_path, metadata)
            report_path.write_text(
                render_training_report(metadata), encoding="utf-8"
            )
            if tracker is not None:
                selected = _selected_result(experiment)
                tracker.log_metrics(
                    {
                        "selection.validation_f1_macro": (
                            selected.validation_metrics.get("f1_macro")
                            if selected
                            else None
                        ),
                        "selection.test_f1_macro": (
                            selected.test_metrics.get("f1_macro")
                            if selected and selected.test_metrics
                            else None
                        ),
                        "run.duration_seconds": metadata["duration_seconds"],
                        "run.model_count": len(experiment.results),
                        "run.failure_count": len(experiment.failures),
                    }
                )
                if self.profile.tracking.log_artifacts:
                    tracker.log_artifact(metadata_path, artifact_path="reports")
                    tracker.log_artifact(report_path, artifact_path="reports")
                    tracker.log_artifact(
                        run_dir / "run.json", artifact_path="reports"
                    )
                    if (run_dir / "selection.json").is_file():
                        tracker.log_artifact(
                            run_dir / "selection.json", artifact_path="reports"
                        )
                tracker.set_tags(
                    {
                        "selected_model_id": str(
                            experiment.selection.get("selected_model_id")
                        ),
                        "stopped_early": str(experiment.stopped_early).lower(),
                        "incomplete": str(metadata["incomplete"]).lower(),
                    }
                )
                tracker.end("FINISHED")
            if store is not None:
                selected = _selected_result(experiment)
                store.mark_completed(
                    {
                        "selected_model_id": experiment.selection.get(
                            "selected_model_id"
                        ),
                        "selected_validation_f1_macro": (
                            selected.validation_metrics.get("f1_macro")
                            if selected
                            else None
                        ),
                        "selected_test_f1_macro": (
                            selected.test_metrics.get("f1_macro")
                            if selected and selected.test_metrics
                            else None
                        ),
                        "incomplete": metadata["incomplete"],
                        "incomplete_reason": metadata["incomplete_reason"],
                    }
                )
            return PipelineResult(
                run_dir=run_dir,
                profile=self.profile,
                experiment=experiment,
                metadata_path=metadata_path,
                report_path=report_path,
                checkpoint_path=store.path if store else None,
                tracker=tracker,
                resumed=resumed,
                dry_run=False,
                plan=plan,
                notes=(
                    ("resumed from checkpoint" if resumed else "new training run"),
                ),
            )
        except Exception as exc:
            if monitor is not None:
                monitor.stop()
            if store is not None:
                try:
                    store.mark_failed(f"{type(exc).__name__}: {exc}")
                except Exception:  # noqa: BLE001, S110 - preserve original exception
                    pass
            if tracker is not None:
                try:
                    tracker.set_tags(
                        {
                            "status": "FAILED",
                            "error_type": type(exc).__name__,
                            "error": str(exc)[:1_000],
                        }
                    )
                    tracker.end("FAILED")
                except Exception:  # noqa: BLE001, S110 - preserve original exception
                    pass
            raise


def build_run_metadata(
    *,
    profile: TrainingProfile,
    config: ExperimentConfig,
    dataset: BaselineDataset,
    dataset_info: Mapping[str, Any],
    experiment: ExperimentResult,
    tuner: TrackingTuner,
    monitor: ResourceMonitor | None,
    tracker: ExperimentTracker | None,
    started_at: str,
    resumed: bool,
    resumed_model_ids: Sequence[str],
) -> dict[str, Any]:
    completed_at = _utc_now()
    selection_path = experiment.run_dir / "selection.json"
    lock_path = experiment.run_dir / "selection.lock"
    lock_valid = False
    lock_error: str | None = None
    try:
        validate_selection_lock(selection_path, lock_path)
        lock_valid = True
    except ExperimentError as exc:
        lock_error = str(exc)

    models: list[dict[str, Any]] = []
    artifacts: dict[str, Any] = {}
    optimization: dict[str, Any] = {}
    for result in experiment.results:
        optimization_result = tuner.history.get(result.spec.model_id)
        if optimization_result is not None:
            optimization[result.spec.model_id] = _optimization_summary(
                optimization_result
            )
        else:
            optimization[result.spec.model_id] = {
                "strategy": "resumed_artifact",
                "backend": "resumed_artifact",
                "best_params": result.tuning.best_params,
                "cv_mean_macro_f1": result.tuning.cv_mean,
                "cv_std_macro_f1": result.tuning.cv_std,
                "n_candidates": result.tuning.n_candidates,
                "n_splits": result.tuning.n_splits,
                "warnings": list(result.tuning.warnings),
            }
        artifacts[result.spec.model_id] = {
            "path": _artifact_reference(result.artifact_dir),
            "artifact_hash": result.artifact_manifest.artifact_hash,
            "model_version": result.model_version,
            "size_bytes": _artifact_size(result.artifact_dir),
        }
        models.append(
            {
                "model_id": result.spec.model_id,
                "model_version": result.model_version,
                "family": result.spec.family.value,
                "feature_set": result.spec.feature_set.value,
                "description": result.spec.description,
                "weighting": result.spec.weighting.value,
                "calibration": result.spec.calibration.value,
                "random_state": result.spec.random_state,
                "param_grid": result.spec.param_grid,
                "best_params": result.tuning.best_params,
                "cv": {
                    "mean_macro_f1": result.tuning.cv_mean,
                    "std_macro_f1": result.tuning.cv_std,
                    "n_splits": result.tuning.n_splits,
                    "n_candidates": result.tuning.n_candidates,
                    "scores": list(result.tuning.cv_scores),
                },
                "validation_metrics": _metric_subset(result.validation_metrics),
                "test_metrics": _metric_subset(result.test_metrics),
                "artifact_hash": result.artifact_manifest.artifact_hash,
                "artifact_path": _artifact_reference(result.artifact_dir),
                "oov_rate_validation": result.oov_rate_validation,
                "oov_rate_test": result.test_oov_rate,
                "warnings": list(result.warnings),
            }
        )

    incomplete_reasons: list[str] = []
    if not experiment.results:
        incomplete_reasons.append("no model produced a result")
    if experiment.failures:
        incomplete_reasons.append(
            f"{len(experiment.failures)} model(s) failed"
        )
    if experiment.stopped_early:
        incomplete_reasons.append(
            f"early stopping skipped remaining models ({experiment.stop_reason})"
        )
    if not all(result.test_metrics is not None for result in experiment.results):
        incomplete_reasons.append("held-out test evaluation is incomplete")
    if not lock_valid:
        incomplete_reasons.append("selection lock could not be verified")
    incomplete = bool(incomplete_reasons)

    resource_usage = monitor.summary() if monitor is not None else {}
    duration_seconds = resource_usage.get("duration_seconds")
    if duration_seconds is None:
        try:
            start = datetime.fromisoformat(started_at)
            end = datetime.fromisoformat(completed_at)
            duration_seconds = round((end - start).total_seconds(), 6)
        except ValueError:
            duration_seconds = None

    hardware = collect_hardware()
    hardware.update(
        {
            "requested_device": profile.resource.device.value,
            "device_used": "cpu",
            "device_note": (
                "The bundled scikit-learn baseline estimators execute on CPU. "
                "A CUDA request is recorded but does not constitute GPU training."
            ),
            "gpu_required": profile.resource.require_gpu,
            "max_threads": profile.resource.max_threads,
            "memory_limit_mb": profile.resource.memory_limit_mb,
        }
    )

    limitations = list(
        dict.fromkeys(
            (
                *config.limitations,
                *dataset.result.manifest.limitations,
                *profile.limitations,
                (
                    "The bundled dataset is synthetic; results do not establish "
                    "real-world detection performance."
                ),
                (
                    "MLflow and Optuna are optional. The recorded tracking backend "
                    "and optimization backend state which implementation actually "
                    "ran."
                ),
            )
        )
    )

    selected = _selected_result(experiment)
    metadata: dict[str, Any] = {
        "pipeline_schema_version": PIPELINE_SCHEMA_VERSION,
        "run_id": experiment.run_dir.name,
        "experiment_id": config.experiment_id,
        "profile": profile_summary(profile),
        "profile_hash": profile.fingerprint(),
        "config_hash": config.fingerprint(),
        "started_at": started_at,
        "completed_at": completed_at,
        "duration_seconds": duration_seconds,
        "resumed": resumed,
        "resumed_model_ids": list(resumed_model_ids),
        "incomplete": incomplete,
        "incomplete_reason": "; ".join(incomplete_reasons) if incomplete else None,
        "dataset": dataset.summary(),
        "dataset_version": dict(dataset_info),
        "dataset_reference": dataset.result.manifest.research_reference.model_dump(
            mode="json"
        ),
        "seeds": {
            "experiment": config.seed,
            "preprocessing": config.preprocessing.seed,
            "profile": profile.seed,
            "tuning_sampler": (
                tuner.tuning.sampler_seed
                if tuner.tuning.sampler_seed is not None
                else stable_seed(config.seed, "tuning", profile.name)
            ),
        },
        "software": collect_software_versions(),
        "hardware": hardware,
        "architecture": models,
        "hyperparameters": {
            result.spec.model_id: result.tuning.best_params
            for result in experiment.results
        },
        "optimization": optimization,
        "evaluation": {
            "selection": experiment.selection,
            "selected_model_id": experiment.selection.get("selected_model_id"),
            "selected_validation_metrics": (
                _metric_subset(selected.validation_metrics) if selected else None
            ),
            "selected_test_metrics": (
                _metric_subset(selected.test_metrics)
                if selected and selected.test_metrics
                else None
            ),
            "models": {
                result.spec.model_id: {
                    "validation": _metric_subset(result.validation_metrics),
                    "test": _metric_subset(result.test_metrics),
                }
                for result in experiment.results
            },
            "failures": list(experiment.failures),
            "registry_errors": list(experiment.registry_errors),
        },
        "test_isolation": {
            "features_fit_on": "train",
            "tuning_on": "train with group-aware CV",
            "calibration_on": "validation",
            "selection_before_test": True,
            "selection_uses_test_metrics": False,
            "selection_lock_valid": lock_valid,
            "selection_lock_error": lock_error,
            "test_evaluated": all(
                result.test_metrics is not None for result in experiment.results
            ),
        },
        "artifacts": artifacts,
        "resource_usage": resource_usage,
        "tracking": tracker_summary(tracker) if tracker is not None else None,
        "stopped_early": experiment.stopped_early,
        "stop_reason": experiment.stop_reason,
        "known_limitations": limitations,
    }
    return metadata


def _optimization_summary(result: OptimizationResult) -> dict[str, Any]:
    return {
        "strategy": result.strategy,
        "backend": result.backend,
        "best_params": result.best_params,
        "cv_mean_macro_f1": result.cv_mean,
        "cv_std_macro_f1": result.cv_std,
        "n_candidates": result.n_candidates,
        "n_splits": result.n_splits,
        "early_stopped": result.early_stopped,
        "n_trials_requested": result.n_trials_requested,
        "timeout_seconds": result.timeout_seconds,
        "fallback_reason": result.fallback_reason,
        "trials": list(result.trials),
        "warnings": list(result.warnings),
    }


def render_training_report(metadata: Mapping[str, Any]) -> str:
    profile = metadata.get("profile", {})
    dataset = metadata.get("dataset_version", {})
    evaluation = metadata.get("evaluation", {})
    selection = evaluation.get("selection", {})
    selected_id = evaluation.get("selected_model_id")
    lines = [
        f"# Training report — `{metadata.get('run_id')}`",
        "",
        f"- Profile: `{profile.get('name')}`",
        f"- Experiment: `{metadata.get('experiment_id')}`",
        f"- Config hash: `{metadata.get('config_hash')}`",
        f"- Profile hash: `{metadata.get('profile_hash')}`",
        f"- Started: {metadata.get('started_at')}",
        f"- Completed: {metadata.get('completed_at')}",
        f"- Duration: {_fmt(metadata.get('duration_seconds'))} s",
        f"- Resumed: {metadata.get('resumed')}",
        f"- Incomplete: **{metadata.get('incomplete')}**",
    ]
    if metadata.get("incomplete_reason"):
        lines.extend(
            [
                "",
                "> Incomplete experiment: "
                + str(metadata["incomplete_reason"])
                + ". Do not present these results as a completed evaluation.",
            ]
        )
    lines.extend(
        [
            "",
            "## Dataset version",
            "",
            f"- Dataset: `{dataset.get('dataset_id')}` v{dataset.get('dataset_version')}",
            f"- Content hash: `{dataset.get('content_hash')}`",
            f"- Manifest digest: `{dataset.get('manifest_digest')}`",
            f"- Seed: {dataset.get('seed')}",
            f"- Split strategy: `{dataset.get('split_strategy')}`",
            f"- Records: {dataset.get('record_count')}",
            f"- Splits: {json.dumps(dataset.get('split_counts'), sort_keys=True)}",
            "",
            "## Selection",
            "",
            f"- Selected model (validation): `{selected_id}`",
            f"- Selection criterion: {selection.get('criterion')}",
            f"- Selection uses test metrics: {selection.get('selection_uses_test_metrics')}",
            f"- Selection lock valid: {metadata.get('test_isolation', {}).get('selection_lock_valid')}",
            "",
            "## Validation leaderboard",
            "",
            "| Rank | Model | Val macro-F1 | Val log loss | Val accuracy |",
            "|---:|---|---:|---:|---:|",
        ]
    )
    for item in selection.get("validation_ranking", []):
        lines.append(
            f"| {item.get('rank')} | `{item.get('model_id')}` | "
            f"{_fmt(item.get('f1_macro'))} | {_fmt(item.get('log_loss'))} | "
            f"{_fmt(item.get('accuracy'))} |"
        )
    lines.extend(
        [
            "",
            "## Model results",
            "",
            "| Model | Family | Features | CV macro-F1 | Val macro-F1 | Test macro-F1 | Artifact hash |",
            "|---|---|---|---:|---:|---:|---|",
        ]
    )
    for model in metadata.get("architecture", []):
        cv = model.get("cv", {})
        validation = model.get("validation_metrics") or {}
        test = model.get("test_metrics") or {}
        lines.append(
            f"| `{model.get('model_id')}` | {model.get('family')} | "
            f"{model.get('feature_set')} | {_fmt(cv.get('mean_macro_f1'))} | "
            f"{_fmt(validation.get('f1_macro'))} | "
            f"{_fmt(test.get('f1_macro'))} | "
            f"`{model.get('artifact_hash')}` |"
        )
    lines.extend(
        [
            "",
            "## Hyperparameters and optimisation",
            "",
        ]
    )
    for model_id, optimization in metadata.get("optimization", {}).items():
        lines.extend(
            [
                f"### `{model_id}`",
                "",
                f"- Strategy: `{optimization.get('strategy')}`",
                f"- Backend: `{optimization.get('backend')}`",
                f"- Candidates: {optimization.get('n_candidates')}",
                f"- Early stopped: {optimization.get('early_stopped')}",
                f"- Fallback: {optimization.get('fallback_reason') or 'none'}",
                "",
                "```json",
                json.dumps(optimization.get("best_params"), indent=2, sort_keys=True),
                "```",
                "",
            ]
        )
    lines.extend(
        [
            "## Environment and hardware",
            "",
            f"- Python: {metadata.get('software', {}).get('python')}",
            f"- Platform: {metadata.get('software', {}).get('platform')}",
            f"- Git commit: `{metadata.get('software', {}).get('git_commit')}`",
            f"- Git dirty: {metadata.get('software', {}).get('git_dirty')}",
            f"- Requested device: `{metadata.get('hardware', {}).get('requested_device')}`",
            f"- Device used: `{metadata.get('hardware', {}).get('device_used')}`",
            f"- CUDA visible: {metadata.get('hardware', {}).get('gpu_available')}",
            f"- CPU count: {metadata.get('hardware', {}).get('cpu_count')}",
            f"- Total memory (MB): {metadata.get('hardware', {}).get('total_memory_mb')}",
            "",
            "## Resource usage",
            "",
            f"- Wall time: {_fmt(metadata.get('resource_usage', {}).get('duration_seconds'))} s",
            f"- Peak RSS: {_fmt(metadata.get('resource_usage', {}).get('peak_rss_mb'))} MB",
            f"- CPU seconds: {_fmt(metadata.get('resource_usage', {}).get('cpu_seconds'))}",
            f"- Peak GPU allocated: {_fmt(metadata.get('resource_usage', {}).get('peak_gpu_allocated_mb'))} MB",
            "",
            "## Artifacts",
            "",
            "| Model | Version | Path | Size (bytes) |",
            "|---|---|---|---:|",
        ]
    )
    for model_id, artifact in metadata.get("artifacts", {}).items():
        lines.append(
            f"| `{model_id}` | {artifact.get('model_version')} | "
            f"`{artifact.get('path')}` | {artifact.get('size_bytes')} |"
        )
    lines.extend(
        [
            "",
            "## Tracking",
            "",
            f"- Backend: `{metadata.get('tracking', {}).get('backend')}`",
            f"- Run ID: `{metadata.get('tracking', {}).get('run_id')}`",
            f"- MLflow run ID: `{metadata.get('tracking', {}).get('mlflow_run_id')}`",
            f"- Fallback reason: {metadata.get('tracking', {}).get('fallback_reason') or 'none'}",
            "",
            "## Test isolation",
            "",
            "- Features are fit on the training split.",
            "- Hyperparameters are selected with group-aware CV on the training split.",
            "- Temperature calibration is fit on the validation split.",
            "- The selection lock is written before any test prediction.",
            "- Test metrics are descriptive and are not used for model selection.",
            "",
            "## Known limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in metadata.get("known_limitations", []))
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```powershell",
            (
                f"python -m ml_engine.training.train --profile "
                f"{profile.get('name')} --run-id {metadata.get('run_id')}"
            ),
            "```",
            "",
            (
                "The run metadata is in `training_run.json`; the baseline run "
                "evidence is in `run.json`, `selection.json`, `selection.lock` "
                "and `experiment_report.md`."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def run_training_pipeline(
    profile: TrainingProfile | None = None,
    config: ExperimentConfig | None = None,
    **kwargs: Any,
) -> PipelineResult:
    """Convenience wrapper around :class:`TrainingPipeline`."""
    return TrainingPipeline(profile=profile, config=config, **kwargs).run()
