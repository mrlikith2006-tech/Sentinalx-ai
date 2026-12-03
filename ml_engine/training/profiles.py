"""Reproducible training profiles for the SentinelAI X ML pipeline.

A profile is the configuration-driven envelope around the baseline experiment:
it selects the model subset, cross-validation budget, tuning strategy, resource
request, checkpoint policy and tracking backend. Profiles do not encode results
and never relax the held-out test boundary.

Three profiles are provided:

``cpu_dev``
    A small, validation-only subset intended for laptops and CI smoke runs.
``gpu_standard``
    The full pre-registered baseline matrix. The current estimators are CPU
    scikit-learn models; the GPU resource request is recorded but is not used to
    claim GPU training.
``research_extended``
    A larger CV/tuning budget with optional Optuna search and patience-based
    early stopping. It remains synthetic-data-only unless a separately approved
    dataset is supplied by the caller.
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ml_engine.training.schema import canonical_json

PROFILE_SCHEMA_VERSION = "1.0.0"


class ProfileError(ValueError):
    """A training profile is missing or internally inconsistent."""


class Device(str, Enum):
    """Requested execution device."""

    CPU = "cpu"
    CUDA = "cuda"
    AUTO = "auto"


class TrackingBackend(str, Enum):
    """Experiment-tracking backend selection."""

    LOCAL = "local"
    MLFLOW = "mlflow"
    AUTO = "auto"


class TuningStrategy(str, Enum):
    """Hyperparameter search strategy."""

    GRID = "grid"
    OPTUNA = "optuna"
    AUTO = "auto"


class EarlyStoppingConfig(BaseModel):
    """Patience-based early stopping for tuning trials and model evaluation.

    The bundled scikit-learn estimators do not expose epoch-level validation
    curves. This policy therefore stops a search after ``patience`` trials, or a
    model sweep after ``patience`` models, without improving the monitored
    metric. It is not presented as neural-network epoch early stopping.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = True
    patience: int = Field(default=3, ge=1, le=100)
    min_delta: float = Field(default=0.0, ge=0.0)
    monitor: str = Field(default="f1_macro", min_length=1, max_length=64)
    mode: str = Field(default="max", pattern=r"^(max|min)$")

    def improved(self, previous: float | None, current: float) -> bool:
        if previous is None:
            return True
        if self.mode == "max":
            return current > previous + self.min_delta
        return current < previous - self.min_delta


class CheckpointConfig(BaseModel):
    """Interruption-recovery policy for a training run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = True
    directory: str = Field(default="checkpoints", min_length=1, max_length=64)
    resume: bool = True
    keep_failed: bool = True


class TuningConfig(BaseModel):
    """Hyperparameter-search budget and reproducibility controls."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy: TuningStrategy = TuningStrategy.GRID
    n_trials: int = Field(default=0, ge=0, le=10_000)
    timeout_seconds: float | None = Field(default=None, gt=0.0, le=86_400.0)
    sampler_seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    direction: str = Field(default="maximize", pattern=r"^(maximize|minimize)$")


class ResourceConfig(BaseModel):
    """Declared compute request and monitoring hints."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device: Device = Device.CPU
    require_gpu: bool = False
    max_threads: int | None = Field(default=None, ge=1, le=1_024)
    batch_size: int | None = Field(default=None, ge=1)
    memory_limit_mb: int | None = Field(default=None, ge=64)
    notes: tuple[str, ...] = ()


class TrackingConfig(BaseModel):
    """Experiment-tracking settings with a deterministic local fallback."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    backend: TrackingBackend = TrackingBackend.AUTO
    experiment_name: str = Field(
        default="sentinelai-x-training", min_length=1, max_length=128
    )
    tracking_uri: str | None = None
    log_artifacts: bool = True
    tags: dict[str, str] = Field(default_factory=dict)


class TrainingProfile(BaseModel):
    """A complete, reproducible training profile."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = PROFILE_SCHEMA_VERSION
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,63}$")
    description: str = Field(min_length=1, max_length=1_024)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    cv_folds: int | None = Field(default=None, ge=2, le=10)
    model_ids: tuple[str, ...] = ()
    tuning: TuningConfig = Field(default_factory=TuningConfig)
    early_stopping: EarlyStoppingConfig = Field(default_factory=EarlyStoppingConfig)
    checkpointing: CheckpointConfig = Field(default_factory=CheckpointConfig)
    resource: ResourceConfig = Field(default_factory=ResourceConfig)
    tracking: TrackingConfig = Field(default_factory=TrackingConfig)
    evaluate_test: bool = True
    register_models: bool = True
    output_root: str = "ml_engine/experiments"
    registry_path: str = "ml_engine/models/registry.json"
    limitations: tuple[str, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("model_ids")
    @classmethod
    def _unique_model_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(dict.fromkeys(item.strip() for item in values if item.strip()))
        for item in cleaned:
            if not item:
                raise ValueError("model ids must be non-empty")
        return cleaned

    @model_validator(mode="after")
    def _check_consistency(self) -> TrainingProfile:
        if self.tuning.strategy is TuningStrategy.OPTUNA and self.tuning.n_trials < 1:
            raise ValueError("optuna tuning requires n_trials >= 1")
        if self.resource.require_gpu and self.resource.device is Device.CPU:
            raise ValueError("require_gpu cannot be true when device is cpu")
        return self

    def fingerprint(self) -> str:
        payload = self.model_dump(mode="json")
        return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()

    def with_overrides(self, **updates: Any) -> TrainingProfile:
        """Return a validated copy with top-level overrides."""
        payload = self.model_dump(mode="json")
        payload.update(updates)
        return TrainingProfile.model_validate(payload)


def default_training_profiles() -> dict[str, TrainingProfile]:
    """Return the three pre-registered training profiles."""
    cpu_dev = TrainingProfile(
        name="cpu_dev",
        description=(
            "Lightweight CPU development profile: reduced model subset, two "
            "group-aware folds and validation-only evaluation."
        ),
        cv_folds=2,
        model_ids=("rule-keyword-tfidf", "logreg-tfidf", "nb-tfidf"),
        tuning=TuningConfig(strategy=TuningStrategy.GRID),
        early_stopping=EarlyStoppingConfig(enabled=True, patience=2),
        checkpointing=CheckpointConfig(enabled=True),
        resource=ResourceConfig(
            device=Device.CPU,
            max_threads=1,
            memory_limit_mb=2_048,
            notes=("Intended for laptops and CI; no GPU or external data required.",),
        ),
        tracking=TrackingConfig(backend=TrackingBackend.LOCAL),
        evaluate_test=False,
        register_models=False,
        limitations=(
            (
                "Development profile uses a reduced model subset and does not "
                "evaluate the held-out test split."
            ),
            (
                "CPU development results are smoke-test evidence, not model-quality "
                "evidence."
            ),
        ),
    )
    gpu_standard = TrainingProfile(
        name="gpu_standard",
        description=(
            "Standard profile: the full pre-registered baseline matrix, four "
            "group-aware folds, validation selection and a descriptive held-out "
            "test evaluation."
        ),
        cv_folds=4,
        tuning=TuningConfig(strategy=TuningStrategy.GRID),
        early_stopping=EarlyStoppingConfig(enabled=False, patience=3),
        checkpointing=CheckpointConfig(enabled=True),
        resource=ResourceConfig(
            device=Device.CUDA,
            require_gpu=False,
            notes=(
                (
                    "The current baseline estimators are CPU scikit-learn models. "
                    "CUDA availability is recorded, but no GPU training is claimed."
                ),
                (
                    "Set require_gpu=true only when a CUDA-capable backend is "
                    "actually wired into the estimator factory."
                ),
            ),
        ),
        tracking=TrackingConfig(backend=TrackingBackend.AUTO),
        evaluate_test=True,
        register_models=True,
        limitations=(
            (
                "The GPU standard profile records GPU availability but the bundled "
                "scikit-learn estimators execute on CPU."
            ),
        ),
    )
    research_extended = TrainingProfile(
        name="research_extended",
        description=(
            "Extended research profile: full model matrix, five folds, optional "
            "Optuna tuning, patience-based early stopping and full metadata "
            "capture. Results remain synthetic-only unless separately approved "
            "data is supplied."
        ),
        cv_folds=5,
        tuning=TuningConfig(
            strategy=TuningStrategy.AUTO,
            n_trials=20,
            timeout_seconds=1_800.0,
            direction="maximize",
        ),
        early_stopping=EarlyStoppingConfig(enabled=True, patience=4),
        checkpointing=CheckpointConfig(enabled=True),
        resource=ResourceConfig(
            device=Device.AUTO,
            memory_limit_mb=4_096,
            notes=(
                (
                    "Extended search is a compute budget, not a claim of improved "
                    "real-world detection."
                ),
            ),
        ),
        tracking=TrackingConfig(backend=TrackingBackend.AUTO),
        evaluate_test=True,
        register_models=False,
        limitations=(
            (
                "Extended tuning can overfit the small synthetic corpus; held-out "
                "test metrics remain descriptive and are not used for selection."
            ),
            (
                "Optuna is optional; when unavailable a deterministic local search "
                "is used and recorded as such."
            ),
        ),
    )
    return {
        cpu_dev.name: cpu_dev,
        gpu_standard.name: gpu_standard,
        research_extended.name: research_extended,
    }


def get_training_profile(name: str) -> TrainingProfile:
    profiles = default_training_profiles()
    try:
        return profiles[name]
    except KeyError as exc:
        available = ", ".join(sorted(profiles))
        raise ProfileError(
            f"unknown training profile {name!r}; available profiles: {available}"
        ) from exc


def load_training_profiles(path: str | Path) -> dict[str, TrainingProfile]:
    """Load one profile or a collection from JSON.

    Accepted shapes are a single profile object, ``{"profiles": [...]}`` or
    ``{"profiles": {name: {...}}}``. A plain mapping of names to profile
    objects is also accepted.
    """
    target = Path(path)
    if not target.is_file():
        raise ProfileError(f"profile file not found: {target}")
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProfileError(f"invalid profile JSON {target}: {exc}") from exc
    return _profiles_from_payload(payload)


def _profiles_from_payload(payload: Any) -> dict[str, TrainingProfile]:
    if isinstance(payload, list):
        profiles = [TrainingProfile.model_validate(item) for item in payload]
        return {profile.name: profile for profile in profiles}
    if not isinstance(payload, dict):
        raise ProfileError("profile JSON must be an object or a list of objects")
    if "profiles" in payload:
        nested = payload["profiles"]
        if isinstance(nested, dict):
            profiles = {
                str(name): TrainingProfile.model_validate(item)
                for name, item in nested.items()
            }
        elif isinstance(nested, list):
            profiles = {
                profile.name: profile
                for profile in (
                    TrainingProfile.model_validate(item) for item in nested
                )
            }
        else:
            raise ProfileError("profiles must be an object or a list")
        return profiles
    if {"name", "description"}.issubset(payload):
        profile = TrainingProfile.model_validate(payload)
        return {profile.name: profile}
    profiles = {}
    for name, item in payload.items():
        if not isinstance(item, dict):
            raise ProfileError(f"profile {name!r} must be an object")
        if "name" not in item:
            item = {**item, "name": str(name)}
        profile = TrainingProfile.model_validate(item)
        profiles[profile.name] = profile
    return profiles


def load_training_profile(
    name: str,
    *,
    path: str | Path | None = None,
) -> TrainingProfile:
    """Load a named profile from a file, or fall back to the built-ins."""
    if path is None:
        return get_training_profile(name)
    profiles = load_training_profiles(path)
    try:
        return profiles[name]
    except KeyError as exc:
        available = ", ".join(sorted(profiles))
        raise ProfileError(
            f"profile {name!r} not found in {path}; available: {available}"
        ) from exc


def write_training_profiles(
    profiles: dict[str, TrainingProfile] | TrainingProfile,
    path: str | Path,
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(profiles, TrainingProfile):
        payload: Any = profiles.model_dump(mode="json")
    else:
        payload = {
            "schema_version": PROFILE_SCHEMA_VERSION,
            "profiles": {
                name: profile.model_dump(mode="json")
                for name, profile in sorted(profiles.items())
            },
        }
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def profile_summary(profile: TrainingProfile) -> dict[str, Any]:
    return {
        "schema_version": profile.schema_version,
        "name": profile.name,
        "description": profile.description,
        "fingerprint": profile.fingerprint(),
        "seed": profile.seed,
        "cv_folds": profile.cv_folds,
        "model_ids": list(profile.model_ids) or "configured_model_matrix",
        "tuning": profile.tuning.model_dump(mode="json"),
        "early_stopping": profile.early_stopping.model_dump(mode="json"),
        "checkpointing": profile.checkpointing.model_dump(mode="json"),
        "resource": profile.resource.model_dump(mode="json"),
        "tracking": profile.tracking.model_dump(mode="json"),
        "evaluate_test": profile.evaluate_test,
        "register_models": profile.register_models,
        "output_root": profile.output_root,
        "registry_path": profile.registry_path,
        "limitations": list(profile.limitations),
    }
