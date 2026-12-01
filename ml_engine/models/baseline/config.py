"""Typed, reproducible configuration for defensive baseline models.

The configuration here is deliberately explicit. It records the feature
families, model families, search spaces, weighting policy, calibration method
and held-out evaluation policy. It does not encode results.
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ml_engine.training.schema import PreprocessingConfig, canonical_json


class BaselineConfigError(ValueError):
    """The baseline configuration is internally inconsistent."""


class FeatureSet(str, Enum):
    """Feature families evaluated by the baseline experiment."""

    TFIDF = "tfidf"
    METADATA = "metadata"
    COMBINED = "combined"


class ModelFamily(str, Enum):
    """Supported baseline model families."""

    RULE_BASED = "rule_based"
    LOGISTIC_REGRESSION = "logistic_regression"
    NAIVE_BAYES = "naive_bayes"
    RANDOM_FOREST = "random_forest"
    SVM = "svm"
    GRADIENT_BOOSTING = "gradient_boosting"


class WeightingMode(str, Enum):
    """Class-imbalance handling policy."""

    NONE = "none"
    BALANCED = "balanced"


class CalibrationMethod(str, Enum):
    """Post-hoc probability calibration policy."""

    NONE = "none"
    TEMPERATURE = "temperature"


# Metadata keys that must never become ordinary numeric features. They either
# identify a record/group or encode the label directly in the bundled synthetic
# dataset. Rejecting them closes an obvious leakage path for future datasets.
FORBIDDEN_FEATURE_KEYS = frozenset(
    {
        "label",
        "target",
        "record_id",
        "group_id",
        "source_id",
        "event_time",
        "event_family",
        "severity",
        "dataset",
        "synthetic",
        "split",
        "content_hash",
    }
)


class TfidfConfig(BaseModel):
    """Deterministic TF-IDF settings fit on the training split only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lowercase: bool = True
    ngram_range: tuple[int, int] = (1, 2)
    min_df: int = 1
    max_df: float = 1.0
    sublinear_tf: bool = True
    max_features: int | None = 2_000
    strip_accents: str | None = "unicode"
    token_pattern: str = r"(?u)\b\w\w+\b"
    norm: str = "l2"

    @model_validator(mode="after")
    def _check_range(self) -> TfidfConfig:
        if self.ngram_range[0] < 1 or self.ngram_range[1] < self.ngram_range[0]:
            raise ValueError("ngram_range must be a valid (min, max) pair")
        if self.min_df < 1:
            raise ValueError("min_df must be at least 1")
        if not 0.0 < self.max_df <= 1.0:
            raise ValueError("max_df must be in (0, 1]")
        if self.max_features is not None and self.max_features < 1:
            raise ValueError("max_features must be positive when set")
        return self

    def to_sklearn(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json")
        # Pydantic serializes the tuple as a list; sklearn requires a tuple.
        payload["ngram_range"] = tuple(self.ngram_range)
        return payload


class NumericFeatureConfig(BaseModel):
    """Structural event features with no label or identifier semantics.

    The bundled synthetic metadata keys ``event_family`` and ``severity`` are
    excluded by default because they are generated from the label. A future
    dataset may add approved numeric metadata keys with
    :attr:`allow_metadata_keys`; forbidden keys are rejected.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    token_count: bool = True
    character_count: bool = True
    word_count: bool = True
    unique_word_ratio: bool = True
    digit_ratio: bool = True
    uppercase_ratio: bool = True
    punctuation_ratio: bool = True
    mean_word_length: bool = True
    max_word_length: bool = True
    redactions: bool = True
    truncated: bool = True
    metadata_count: bool = True
    allow_metadata_keys: tuple[str, ...] = ()

    @field_validator("allow_metadata_keys")
    @classmethod
    def _safe_metadata_keys(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for key in values:
            if not key or len(key) > 64:
                raise ValueError("metadata feature keys must be non-empty and <= 64 chars")
            if key.casefold() in FORBIDDEN_FEATURE_KEYS:
                raise ValueError(
                    f"metadata key {key!r} is forbidden as a feature because it "
                    "encodes a label, identifier, split or synthetic-label signal"
                )
        return tuple(dict.fromkeys(values))


class FeatureConfig(BaseModel):
    """Feature extraction and scaling settings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tfidf: TfidfConfig = Field(default_factory=TfidfConfig)
    numeric: NumericFeatureConfig = Field(default_factory=NumericFeatureConfig)
    scale_numeric: bool = True

    def fingerprint(self) -> str:
        return "sha256:" + hashlib.sha256(
            canonical_json(self.model_dump(mode="json"))
        ).hexdigest()


class ModelSpec(BaseModel):
    """One model/feature combination and its training policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$")
    family: ModelFamily
    feature_set: FeatureSet
    description: str = Field(min_length=1, max_length=512)
    base_version: str = Field(default="0.1.0", pattern=r"^\d+\.\d+\.\d+$")
    enabled: bool = True
    param_grid: dict[str, list[Any]] = Field(default_factory=dict)
    weighting: WeightingMode = WeightingMode.BALANCED
    calibration: CalibrationMethod = CalibrationMethod.TEMPERATURE
    scale_numeric_override: bool | None = None
    random_state: int = 42
    rationale: str = ""

    @field_validator("param_grid")
    @classmethod
    def _grid_values_are_non_empty(cls, value: dict[str, list[Any]]) -> dict[str, list[Any]]:
        for key, items in value.items():
            if not key or not items:
                raise ValueError("each parameter-grid entry needs a name and values")
        return value

    @model_validator(mode="after")
    def _family_constraints(self) -> ModelSpec:
        if self.family is ModelFamily.RULE_BASED:
            if self.param_grid:
                raise ValueError("rule-based models cannot have a parameter grid")
            if self.feature_set is not FeatureSet.TFIDF:
                raise ValueError("rule-based models operate on text/TF-IDF input only")
            if self.calibration is CalibrationMethod.NONE:
                return self
        if self.family is ModelFamily.GRADIENT_BOOSTING and self.feature_set is FeatureSet.TFIDF:
            raise ValueError(
                "gradient boosting on sparse TF-IDF is disabled as computationally "
                "inappropriate for this small baseline; use metadata or combined"
            )
        return self

    def feature_config(self, base: FeatureConfig) -> FeatureConfig:
        if self.scale_numeric_override is None:
            return base
        return base.model_copy(update={"scale_numeric": self.scale_numeric_override})


class ExperimentConfig(BaseModel):
    """The complete reproducible baseline experiment configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment_id: str = Field(default="baseline-v1", pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$")
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    preprocessing: PreprocessingConfig = Field(default_factory=PreprocessingConfig)
    features: FeatureConfig = Field(default_factory=FeatureConfig)
    models: tuple[ModelSpec, ...] = ()
    cv_folds: int = Field(default=4, ge=2, le=10)
    calibration_bins: int = Field(default=10, ge=2, le=50)
    latency_repeats: int = Field(default=20, ge=1, le=1_000)
    primary_metric: str = "macro_f1"
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_models(self) -> ExperimentConfig:
        if not self.models:
            raise ValueError("at least one model specification is required")
        identifiers = [spec.model_id for spec in self.models]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("model_id values must be unique")
        if self.preprocessing.seed != self.seed:
            raise ValueError("preprocessing.seed must match experiment seed")
        return self

    def fingerprint(self) -> str:
        payload = self.model_dump(mode="json", exclude={"limitations"})
        return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()

    def selected_models(self) -> tuple[ModelSpec, ...]:
        return tuple(spec for spec in self.models if spec.enabled)


def _lr_grid() -> dict[str, list[Any]]:
    return {"C": [0.1, 1.0, 10.0]}


def _nb_grid() -> dict[str, list[Any]]:
    return {"alpha": [0.1, 0.5, 1.0]}


def _rf_grid() -> dict[str, list[Any]]:
    return {
        "n_estimators": [100, 200],
        "max_depth": [None, 10],
        "min_samples_leaf": [1, 2],
    }


def _svm_grid(*, include_rbf: bool) -> dict[str, list[Any]]:
    grid: dict[str, list[Any]] = {"C": [0.1, 1.0, 10.0]}
    if include_rbf:
        grid["kernel"] = ["linear", "rbf"]
        grid["gamma"] = ["scale"]
    else:
        grid["kernel"] = ["linear"]
    return grid


def _gb_grid() -> dict[str, list[Any]]:
    return {
        "n_estimators": [30, 60],
        "max_depth": [2, 3],
        "learning_rate": [0.1],
    }


def default_model_specs() -> tuple[ModelSpec, ...]:
    """The pre-registered baseline matrix.

    Every model is evaluated on the same leakage-checked split. The matrix is
    intentionally broad for a small synthetic corpus, not tuned on test data.
    """
    return (
        ModelSpec(
            model_id="rule-keyword-tfidf",
            family=ModelFamily.RULE_BASED,
            feature_set=FeatureSet.TFIDF,
            description="Transparent keyword/regex rules over normalized event text.",
            rationale="Interpretable non-learned reference point; no test tuning.",
        ),
        ModelSpec(
            model_id="logreg-tfidf",
            family=ModelFamily.LOGISTIC_REGRESSION,
            feature_set=FeatureSet.TFIDF,
            description="Multinomial logistic regression over TF-IDF text features.",
            param_grid=_lr_grid(),
        ),
        ModelSpec(
            model_id="logreg-metadata",
            family=ModelFamily.LOGISTIC_REGRESSION,
            feature_set=FeatureSet.METADATA,
            description="Logistic regression over non-label-derived numeric event features.",
            param_grid=_lr_grid(),
        ),
        ModelSpec(
            model_id="logreg-combined",
            family=ModelFamily.LOGISTIC_REGRESSION,
            feature_set=FeatureSet.COMBINED,
            description="Logistic regression over TF-IDF plus numeric event features.",
            param_grid=_lr_grid(),
        ),
        ModelSpec(
            model_id="nb-tfidf",
            family=ModelFamily.NAIVE_BAYES,
            feature_set=FeatureSet.TFIDF,
            description="Multinomial Naive Bayes over TF-IDF text features.",
            param_grid=_nb_grid(),
        ),
        ModelSpec(
            model_id="nb-metadata",
            family=ModelFamily.NAIVE_BAYES,
            feature_set=FeatureSet.METADATA,
            description="Multinomial Naive Bayes over non-negative numeric event features.",
            param_grid=_nb_grid(),
            scale_numeric_override=False,
        ),
        ModelSpec(
            model_id="nb-combined",
            family=ModelFamily.NAIVE_BAYES,
            feature_set=FeatureSet.COMBINED,
            description="Multinomial Naive Bayes over TF-IDF plus non-negative numeric features.",
            param_grid=_nb_grid(),
            scale_numeric_override=False,
        ),
        ModelSpec(
            model_id="rf-tfidf",
            family=ModelFamily.RANDOM_FOREST,
            feature_set=FeatureSet.TFIDF,
            description="Random forest over TF-IDF text features.",
            param_grid=_rf_grid(),
        ),
        ModelSpec(
            model_id="rf-metadata",
            family=ModelFamily.RANDOM_FOREST,
            feature_set=FeatureSet.METADATA,
            description="Random forest over numeric event features.",
            param_grid=_rf_grid(),
        ),
        ModelSpec(
            model_id="rf-combined",
            family=ModelFamily.RANDOM_FOREST,
            feature_set=FeatureSet.COMBINED,
            description="Random forest over TF-IDF plus numeric event features.",
            param_grid=_rf_grid(),
        ),
        ModelSpec(
            model_id="svm-tfidf",
            family=ModelFamily.SVM,
            feature_set=FeatureSet.TFIDF,
            description="Linear support vector machine over TF-IDF text features.",
            param_grid=_svm_grid(include_rbf=False),
        ),
        ModelSpec(
            model_id="svm-metadata",
            family=ModelFamily.SVM,
            feature_set=FeatureSet.METADATA,
            description="Support vector machine over numeric event features.",
            param_grid=_svm_grid(include_rbf=True),
        ),
        ModelSpec(
            model_id="svm-combined",
            family=ModelFamily.SVM,
            feature_set=FeatureSet.COMBINED,
            description="Support vector machine over TF-IDF plus numeric features.",
            param_grid=_svm_grid(include_rbf=True),
        ),
        ModelSpec(
            model_id="gb-metadata",
            family=ModelFamily.GRADIENT_BOOSTING,
            feature_set=FeatureSet.METADATA,
            description="Gradient-boosted trees over numeric event features.",
            param_grid=_gb_grid(),
        ),
        ModelSpec(
            model_id="gb-combined",
            family=ModelFamily.GRADIENT_BOOSTING,
            feature_set=FeatureSet.COMBINED,
            description="Gradient-boosted trees over TF-IDF plus numeric features.",
            param_grid=_gb_grid(),
        ),
    )


BASELINE_LIMITATIONS: tuple[str, ...] = (
    ("The approved dataset is 72 synthetic template records; results do not "
    "establish real-world detection performance."),
    ("Template overlap can make text classifiers look stronger than they will "
    "be on independently authored traffic."),
    ("The bundled metadata contains label-derived event_family and severity "
    "fields; those fields are excluded from numeric features."),
    ("Event timestamps are synthetic and category-correlated; they are excluded "
    "from features rather than treated as real temporal signal."),
    ("The test split is evaluated only after validation-based selection and "
    "calibration are frozen."),
    ("Calibration is fit on 12 validation records; temperature estimates are "
    "correspondingly uncertain."),
    ("Inference latency and memory are measured in-process on this host with "
    "tracemalloc; they are not production service benchmarks."),
    ("Models are experimental baselines, not approved production detectors, and "
    "must not grant permissions or replace gateway authorization."),
)


def default_experiment_config() -> ExperimentConfig:
    return ExperimentConfig(
        experiment_id="baseline-v1",
        seed=42,
        preprocessing=PreprocessingConfig(seed=42),
        features=FeatureConfig(),
        models=default_model_specs(),
        limitations=BASELINE_LIMITATIONS,
    )


def load_experiment_config(path: str | None = None) -> ExperimentConfig:
    """Load a JSON config or construct the pre-registered default."""
    if path is None:
        return default_experiment_config()
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    return ExperimentConfig.model_validate(payload)


def write_experiment_config(config: ExperimentConfig, path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(config.model_dump(mode="json"), handle, indent=2, sort_keys=True)
        handle.write("\n")
