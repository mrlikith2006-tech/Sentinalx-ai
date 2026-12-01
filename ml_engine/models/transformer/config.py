"""Typed configuration for the experimental transformer threat classifiers.

The configuration deliberately separates three things:

* a verified catalogue of candidate pretrained encoders;
* the fine-tuning policy applied identically to every candidate;
* the evaluation policy, which forbids using the held-out test split for
  selection, early stopping or calibration.

Nothing in this module grants authorization. Transformer outputs are advisory
signals only.
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ml_engine.training.schema import PreprocessingConfig, canonical_json

TRANSFORMER_CONFIG_SCHEMA_VERSION = "1.0.0"
DEFAULT_EXPERIMENT_ID = "transformer-v1"
DEFAULT_SELECTION_POLICY = (
    "Highest validation macro-F1; tie-break lowest validation log loss after "
    "temperature calibration; then lexicographic model_id. The held-out test "
    "split is excluded from selection, early stopping and calibration."
)


class TransformerConfigError(ValueError):
    """The transformer experiment configuration is inconsistent."""


class TuningMode(str, Enum):
    """How much of the pretrained encoder is updated."""

    FULL = "full"
    PARTIAL = "partial"
    LORA = "lora"


class ClassWeighting(str, Enum):
    """Class-imbalance policy for the training loss."""

    NONE = "none"
    BALANCED = "balanced"


class DeviceMode(str, Enum):
    """Requested execution device."""

    AUTO = "auto"
    CPU = "cpu"
    CUDA = "cuda"


class ModelCandidate(BaseModel):
    """One pretrained encoder that was checked before the experiment.

    Licence and revision values were read from the public Hugging Face model
    metadata on ``verified_at``. A licence identifier is not a legal clearance;
    the repository still requires review before redistribution or production
    use.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$")
    hf_model_id: str = Field(
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", min_length=3, max_length=160
    )
    architecture: str = Field(min_length=1, max_length=64)
    license_id: str = Field(min_length=1, max_length=64)
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    parameters_millions: float = Field(gt=0.0, le=10_000.0)
    layers: int = Field(ge=1, le=256)
    hidden_size: int = Field(ge=1, le=16_384)
    max_sequence_length: int = Field(ge=8, le=1_048_576)
    weight_download_mb: float = Field(gt=0.0)
    parameter_count_source: Literal[
        "safetensors_metadata", "architecture_estimate"
    ] = "safetensors_metadata"
    requires_sentencepiece: bool = False
    enabled: bool = True
    rationale: str = Field(min_length=1, max_length=1_024)
    verification_source: str = "https://huggingface.co/api/models"
    verified_at: str = Field(default="2026-12-01", pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("hf_model_id")
    @classmethod
    def _safe_model_id(cls, value: str) -> str:
        if ".." in value or value.startswith("/") or value.endswith("/"):
            raise ValueError("hf_model_id must be a safe owner/name identifier")
        return value

    @field_validator("license_id")
    @classmethod
    def _normalize_license(cls, value: str) -> str:
        slug = value.strip().lower()
        if not slug:
            raise ValueError("license_id must not be blank")
        return slug


class TrainingConfig(BaseModel):
    """Resource-efficient fine-tuning settings shared by all candidates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_length: int = Field(default=128, ge=16, le=8_192)
    batch_size: int = Field(default=8, ge=1, le=256)
    eval_batch_size: int = Field(default=16, ge=1, le=512)
    learning_rate: float = Field(default=5e-5, gt=0.0, le=1.0)
    head_learning_rate: float = Field(default=1e-3, gt=0.0, le=1.0)
    weight_decay: float = Field(default=0.01, ge=0.0, le=1.0)
    adam_epsilon: float = Field(default=1e-8, gt=0.0)
    epochs: int = Field(default=8, ge=1, le=100)
    warmup_ratio: float = Field(default=0.1, ge=0.0, le=0.5)
    gradient_clip_norm: float = Field(default=1.0, gt=0.0)
    gradient_accumulation_steps: int = Field(default=1, ge=1, le=64)
    early_stopping_patience: int = Field(default=3, ge=0, le=50)
    early_stopping_min_delta: float = Field(default=0.0, ge=0.0)
    tuning_mode: TuningMode = TuningMode.PARTIAL
    freeze_fraction: float = Field(default=0.5, gt=0.0, lt=1.0)
    lora_rank: int = Field(default=8, ge=1, le=256)
    lora_alpha: int = Field(default=16, ge=1, le=1_024)
    lora_dropout: float = Field(default=0.05, ge=0.0, lt=1.0)
    class_weighting: ClassWeighting = ClassWeighting.BALANCED
    label_smoothing: float = Field(default=0.0, ge=0.0, lt=1.0)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    device: DeviceMode = DeviceMode.AUTO
    num_workers: int = Field(default=0, ge=0, le=32)
    mc_dropout_samples: int = Field(default=8, ge=0, le=128)
    max_input_chars: int = Field(default=8_000, ge=1, le=1_000_000)
    log_every_n_steps: int = Field(default=0, ge=0, le=1_000)

    @model_validator(mode="after")
    def _validate_tuning(self) -> TrainingConfig:
        if self.tuning_mode is TuningMode.PARTIAL and not 0.0 < self.freeze_fraction < 1.0:
            raise ValueError("partial tuning requires 0 < freeze_fraction < 1")
        if self.tuning_mode is TuningMode.LORA and self.lora_rank < 1:
            raise ValueError("LoRA tuning requires a positive rank")
        return self


class TransformerExperimentConfig(BaseModel):
    """The frozen, pre-registered transformer experiment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    config_schema_version: str = TRANSFORMER_CONFIG_SCHEMA_VERSION
    experiment_id: str = Field(
        default=DEFAULT_EXPERIMENT_ID,
        pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$",
    )
    experiment_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    preprocessing: PreprocessingConfig = Field(default_factory=PreprocessingConfig)
    candidates: tuple[ModelCandidate, ...] = ()
    training: TrainingConfig = Field(default_factory=TrainingConfig)
    calibration_bins: int = Field(default=10, ge=2, le=50)
    ood_quantile: float = Field(default=0.95, ge=0.5, lt=1.0)
    injection_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    primary_metric: Literal["macro_f1"] = "macro_f1"
    selection_policy: str = DEFAULT_SELECTION_POLICY
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_experiment(self) -> TransformerExperimentConfig:
        if not self.candidates:
            raise ValueError("at least one transformer candidate is required")
        identifiers = [candidate.model_id for candidate in self.candidates]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("candidate model_id values must be unique")
        if sum(1 for candidate in self.candidates if candidate.enabled) < 1:
            raise ValueError("at least one candidate must be enabled")
        if self.preprocessing.seed != self.seed:
            raise ValueError("preprocessing.seed must match experiment seed")
        if self.training.seed != self.seed:
            raise ValueError("training.seed must match experiment seed")
        for candidate in self.candidates:
            if self.training.max_length > candidate.max_sequence_length:
                raise ValueError(
                    f"training.max_length {self.training.max_length} exceeds "
                    f"{candidate.model_id} limit {candidate.max_sequence_length}"
                )
        return self

    def fingerprint(self) -> str:
        payload = self.model_dump(mode="json", exclude={"limitations"})
        return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()

    def selected_candidates(self) -> tuple[ModelCandidate, ...]:
        return tuple(candidate for candidate in self.candidates if candidate.enabled)

    def candidate(self, model_id: str) -> ModelCandidate:
        for item in self.candidates:
            if item.model_id == model_id:
                return item
        raise TransformerConfigError(f"unknown transformer candidate {model_id!r}")


def default_limitations() -> tuple[str, ...]:
    return (
        ("The approved dataset is 72 project-authored synthetic template "
        "records; results do not establish real-world detection performance."),
        ("The held-out test split contains 12 records, two per class. One error "
        "changes accuracy by about 0.083 and no confidence interval is claimed."),
        ("Fine-tuning used a CPU-only runtime; latency and compute measurements "
        "describe this host and are not production service benchmarks."),
        ("Temperature calibration and out-of-distribution thresholds were fit "
        "on 12 validation records, so both are correspondingly uncertain."),
        ("The synthetic corpus is balanced by construction; deployment class "
        "prevalence and adversarial drift are not represented."),
        ("Pretrained licence identifiers were read from upstream model metadata "
        "and are not a legal clearance for redistribution or commercial use."),
        ("The transformers were pretrained on general web text, not on approved "
        "security telemetry. Transfer may encode irrelevant or biased patterns."),
        ("Transformer predictions are advisory signals only. They must never "
        "independently authorize, deny or replace gateway policy enforcement."),
    )


def default_experiment_config() -> TransformerExperimentConfig:
    from ml_engine.models.transformer.catalog import verified_model_catalog

    return TransformerExperimentConfig(
        experiment_id=DEFAULT_EXPERIMENT_ID,
        seed=42,
        preprocessing=PreprocessingConfig(seed=42),
        candidates=verified_model_catalog(),
        training=TrainingConfig(seed=42),
        limitations=default_limitations(),
    )


def load_experiment_config(
    path: str | Path | None = None,
) -> TransformerExperimentConfig:
    if path is None:
        return default_experiment_config()
    with Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    return TransformerExperimentConfig.model_validate(payload)


def write_experiment_config(
    config: TransformerExperimentConfig, path: str | Path
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(config.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def config_summary(config: TransformerExperimentConfig) -> dict[str, Any]:
    """Return a compact, JSON-safe view for run metadata and reports."""
    return {
        "config_schema_version": config.config_schema_version,
        "experiment_id": config.experiment_id,
        "experiment_version": config.experiment_version,
        "seed": config.seed,
        "fingerprint": config.fingerprint(),
        "dataset_id": config.preprocessing.dataset_id,
        "dataset_version": config.preprocessing.dataset_version,
        "candidates": [
            {
                "model_id": item.model_id,
                "hf_model_id": item.hf_model_id,
                "revision": item.revision,
                "license_id": item.license_id,
                "parameters_millions": item.parameters_millions,
                "layers": item.layers,
                "weight_download_mb": item.weight_download_mb,
                "enabled": item.enabled,
            }
            for item in config.candidates
        ],
        "training": config.training.model_dump(mode="json"),
        "selection_policy": config.selection_policy,
    }
