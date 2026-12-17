"""Checkpointing and interruption recovery for baseline training runs.

A checkpoint is written after every model. It is deliberately independent of the
baseline run report: the report is the final evidence, while the checkpoint is
the crash-recovery index. Resuming validates the profile, experiment
configuration, dataset content hash and seed before any artifact is reused.
"""
from __future__ import annotations

import json
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.baseline.config import ExperimentConfig
from ml_engine.models.baseline.data import BaselineDataset
from ml_engine.models.baseline.experiment import ModelResult
from ml_engine.models.baseline.serialization import (
    ArtifactError,
    load_model_artifact,
)
from ml_engine.models.baseline.training import TuningResult
from ml_engine.training.profiles import TrainingProfile

CHECKPOINT_SCHEMA_VERSION = "1.0.0"


class CheckpointError(RuntimeError):
    """A checkpoint is missing, corrupt or incompatible with the current run."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CheckpointError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise CheckpointError(f"expected a JSON object in {path}")
    return payload


class CheckpointState(BaseModel):
    """Durable state for one resumable training run."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = CHECKPOINT_SCHEMA_VERSION
    run_id: str
    profile: str
    profile_hash: str
    experiment_id: str
    config_hash: str
    dataset_id: str
    dataset_version: str
    dataset_content_hash: str
    seed: int
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    status: str = "running"
    phase: str = "initialized"
    completed_models: list[str] = Field(default_factory=list)
    failed_models: list[str] = Field(default_factory=list)
    current_model: str | None = None
    model_summaries: dict[str, dict[str, Any]] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    error: str | None = None
    mlflow_run_id: str | None = None
    tracking_backend: str | None = None

    def touch(self) -> None:
        self.updated_at = _utc_now()

    def completed_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.completed_models))

    def failed_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.failed_models))


class CheckpointStore:
    """Atomic JSON checkpoint with compatibility checks."""

    def __init__(self, path: str | Path, state: CheckpointState) -> None:
        self.path = Path(path)
        self.state = state

    @property
    def run_dir(self) -> Path:
        return self.path.parent.parent

    @classmethod
    def create(
        cls,
        run_dir: str | Path,
        *,
        profile: TrainingProfile,
        config: ExperimentConfig,
        dataset: BaselineDataset,
        run_id: str,
        directory: str = "checkpoints",
    ) -> CheckpointStore:
        target = Path(run_dir) / directory / "checkpoint.json"
        reference = dataset.result.manifest.research_reference
        state = CheckpointState(
            run_id=run_id,
            profile=profile.name,
            profile_hash=profile.fingerprint(),
            experiment_id=config.experiment_id,
            config_hash=config.fingerprint(),
            dataset_id=reference.dataset_id,
            dataset_version=reference.version,
            dataset_content_hash=reference.content_hash,
            seed=config.seed,
            status="running",
            phase="initialized",
        )
        store = cls(target, state)
        store.save()
        return store

    @classmethod
    def load(cls, path: str | Path) -> CheckpointStore:
        target = Path(path)
        payload = _read_json(target)
        if payload is None:
            raise CheckpointError(f"checkpoint not found: {target}")
        try:
            state = CheckpointState.model_validate(payload)
        except Exception as exc:
            raise CheckpointError(f"invalid checkpoint {target}: {exc}") from exc
        return cls(target, state)

    @classmethod
    def find_latest(
        cls,
        output_root: str | Path,
        *,
        profile_name: str | None = None,
        directory: str = "checkpoints",
    ) -> CheckpointStore | None:
        root = Path(output_root)
        if not root.is_dir():
            return None
        candidates = sorted(
            root.glob(f"*/{directory}/checkpoint.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for candidate in candidates:
            try:
                store = cls.load(candidate)
            except CheckpointError:
                continue
            if profile_name is not None and store.state.profile != profile_name:
                continue
            if store.state.status == "completed":
                continue
            return store
        return None

    def save(self) -> None:
        self.state.touch()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(
                self.state.model_dump(mode="json"),
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def compatibility(
        self,
        *,
        profile: TrainingProfile,
        config: ExperimentConfig,
        dataset: BaselineDataset,
    ) -> tuple[bool, str]:
        reference = dataset.result.manifest.research_reference
        checks = (
            ("profile", self.state.profile, profile.name),
            ("profile_hash", self.state.profile_hash, profile.fingerprint()),
            ("experiment_id", self.state.experiment_id, config.experiment_id),
            ("config_hash", self.state.config_hash, config.fingerprint()),
            ("dataset_id", self.state.dataset_id, reference.dataset_id),
            ("dataset_version", self.state.dataset_version, reference.version),
            (
                "dataset_content_hash",
                self.state.dataset_content_hash,
                reference.content_hash,
            ),
            ("seed", self.state.seed, config.seed),
        )
        mismatches = [
            f"{name}: checkpoint={expected!r} current={actual!r}"
            for name, expected, actual in checks
            if expected != actual
        ]
        if mismatches:
            return False, "; ".join(mismatches)
        return True, ""

    def require_compatible(
        self,
        *,
        profile: TrainingProfile,
        config: ExperimentConfig,
        dataset: BaselineDataset,
    ) -> None:
        compatible, reason = self.compatibility(
            profile=profile, config=config, dataset=dataset
        )
        if not compatible:
            raise CheckpointError(
                "checkpoint is incompatible with the current run: " + reason
            )

    # ------------------------------------------------------------------ updates
    def mark_phase(self, phase: str) -> None:
        self.state.phase = phase
        self.state.status = "running"
        self.save()

    def mark_model_started(self, model_id: str) -> None:
        self.state.current_model = model_id
        self.state.phase = "training"
        self.save()

    def mark_model_completed(
        self,
        model_id: str,
        summary: dict[str, Any],
        *,
        artifact_hash: str | None = None,
    ) -> None:
        if model_id not in self.state.completed_models:
            self.state.completed_models.append(model_id)
        if model_id in self.state.failed_models:
            self.state.failed_models.remove(model_id)
        self.state.model_summaries[model_id] = summary
        if artifact_hash:
            self.state.artifacts[model_id] = artifact_hash
        self.state.current_model = None
        self.state.phase = "model_completed"
        self.save()

    def mark_model_failed(self, model_id: str, error: str) -> None:
        if model_id not in self.state.failed_models:
            self.state.failed_models.append(model_id)
        self.state.notes.append(f"{model_id}: {error}")
        self.state.current_model = None
        self.state.phase = "model_failed"
        self.save()

    def mark_completed(self, metrics: dict[str, Any] | None = None) -> None:
        if metrics:
            self.state.metrics.update(metrics)
        self.state.status = "completed"
        self.state.phase = "completed"
        self.state.current_model = None
        self.save()

    def mark_failed(self, error: str) -> None:
        self.state.status = "failed"
        self.state.phase = "failed"
        self.state.error = error
        self.state.current_model = None
        self.save()

    def mark_interrupted(self, reason: str = "interrupted") -> None:
        self.state.status = "interrupted"
        self.state.phase = "interrupted"
        self.state.notes.append(reason)
        self.save()

    def set_tracking(
        self,
        *,
        backend: str,
        mlflow_run_id: str | None,
    ) -> None:
        self.state.tracking_backend = backend
        self.state.mlflow_run_id = mlflow_run_id
        self.save()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "state": self.state.model_dump(mode="json"),
        }


def _load_json_file(path: Path) -> dict[str, Any] | None:
    try:
        return _read_json(path)
    except CheckpointError:
        return None


def reconstruct_model_results(
    run_dir: str | Path,
    *,
    config: ExperimentConfig,
    dataset: BaselineDataset,
    completed_model_ids: Sequence[str],
) -> tuple[list[ModelResult], list[str]]:
    """Reconstruct completed results from verified artifacts.

    Returns the valid results and the IDs that must be retrained because an
    artifact, metric file or manifest is missing or inconsistent.
    """
    root = Path(run_dir)
    specs = {spec.model_id: spec for spec in config.selected_models()}
    results: list[ModelResult] = []
    invalid: list[str] = []
    for model_id in dict.fromkeys(completed_model_ids):
        spec = specs.get(model_id)
        if spec is None:
            invalid.append(model_id)
            continue
        artifact_dir = root / "models" / model_id
        try:
            loaded = load_model_artifact(artifact_dir)
        except (ArtifactError, FileNotFoundError, OSError):
            invalid.append(model_id)
            continue
        manifest = loaded.manifest
        if manifest.model_id != spec.model_id:
            invalid.append(model_id)
            continue
        if manifest.family is not spec.family or manifest.feature_set is not spec.feature_set:
            invalid.append(model_id)
            continue
        cv_payload = _load_json_file(root / "cv" / f"{model_id}.json") or {}
        cross_validation = manifest.cross_validation
        cv_scores = tuple(
            float(item) for item in cross_validation.get("cv_scores", ())
        )
        tuning = TuningResult(
            estimator=loaded.predictor.estimator,
            best_params=dict(manifest.hyperparameters),
            cv_mean=(
                float(cross_validation["cv_mean_macro_f1"])
                if cross_validation.get("cv_mean_macro_f1") is not None
                else None
            ),
            cv_std=(
                float(cross_validation["cv_std_macro_f1"])
                if cross_validation.get("cv_std_macro_f1") is not None
                else None
            ),
            cv_scores=cv_scores,
            n_candidates=int(cross_validation.get("n_candidates", 0)),
            n_splits=int(cross_validation.get("n_splits", 0)),
            weighting_applied=bool(cross_validation.get("weighting_applied", False)),
            fit_peak_bytes=int(cv_payload.get("fit_peak_bytes", 0) or 0),
            search_seconds=float(cv_payload.get("search_seconds", 0.0) or 0.0),
            cv_results=tuple(cv_payload.get("cv_results", ()) or ()),
            warnings=tuple(cross_validation.get("warnings", ()) or ()),
            cv_feature_fits=tuple(cv_payload.get("cv_feature_fits", ()) or ()),
        )
        validation_metrics = dict(manifest.validation_metrics)
        validation_before = (
            _load_json_file(
                root / "metrics" / f"{model_id}.validation_before_calibration.json"
            )
            or {}
        )
        test_metrics = _load_json_file(root / "metrics" / f"{model_id}.test.json")
        test_latency = _load_json_file(root / "latency" / f"{model_id}.json")
        test_memory = _load_json_file(root / "memory" / f"{model_id}.json")
        results.append(
            ModelResult(
                spec=spec,
                model_version=manifest.model_version,
                tuning=tuning,
                features=loaded.predictor.features,
                predictor=loaded.predictor,
                validation_metrics_before=validation_before,
                validation_metrics=validation_metrics,
                artifact_dir=artifact_dir,
                artifact_manifest=manifest,
                oov_rate_validation=loaded.predictor.features.oov_rate(
                    dataset.validation.records
                ),
                test_metrics=test_metrics,
                test_latency=test_latency,
                test_memory=test_memory,
                test_oov_rate=None,
                warnings=tuple(
                    dict.fromkeys(
                        (
                            *tuning.warnings,
                            *validation_metrics.get("warnings", ()),
                        )
                    )
                ),
            )
        )
    return results, invalid


def checkpoint_path(run_dir: str | Path, directory: str = "checkpoints") -> Path:
    return Path(run_dir) / directory / "checkpoint.json"
