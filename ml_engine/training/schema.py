"""Canonical dataset schemas for the Phase 3 ML preprocessing pipeline.

The schema is deliberately narrow and defensive:

* Labels are a closed defensive taxonomy.
* Text is minimized to the ``text`` field; metadata values are scalar strings.
* Provenance and licence information are mandatory at the dataset boundary.
* Dataset references are content-addressed and suitable for Qwen's future
  research-metadata handoff without exposing raw datasets.

No schema in this module represents credentials, prompts, conversations or
source documents as a training datum.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0.0"
PIPELINE_NAME = "sentinelai-ml-preprocessing"
PIPELINE_VERSION = "0.1.0"
LABEL_TAXONOMY = "security-category-v1"

SLUG_PATTERN = r"^[a-z0-9][a-z0-9_.-]{1,95}$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$"
RECORD_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$"


class SecurityCategory(str, Enum):
    """Closed defensive classification taxonomy.

    These are assessment outcomes, not instructions and not authorization
    decisions. ``UNKNOWN`` is a first-class outcome for insufficient evidence.
    """

    BENIGN = "BENIGN"
    SUSPICIOUS_INPUT = "SUSPICIOUS_INPUT"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    PRIVACY_RISK = "PRIVACY_RISK"
    BEHAVIORAL_ANOMALY = "BEHAVIORAL_ANOMALY"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return tuple(item.value for item in cls)


class Purpose(str, Enum):
    """Intended use of a dataset; drives licence policy checks."""

    TRAINING = "training"
    VALIDATION = "validation"
    TESTING = "testing"
    EVALUATION = "evaluation"
    RESEARCH = "research"
    COMMERCIAL = "commercial"


class DatasetError(ValueError):
    """Base class for dataset pipeline errors."""


class DatasetSchemaError(DatasetError):
    """A raw record cannot be represented by the canonical schema."""


class LicenseViolation(DatasetError):
    """The dataset licence does not permit the requested use."""


class LeakageError(DatasetError):
    """A split violates identifier, content, group or temporal isolation."""


class ManifestError(DatasetError):
    """A manifest or exported bundle is missing or inconsistent."""


class PreparationError(DatasetError):
    """A record could not be prepared under the configured missing policy."""


class LicenseInfo(BaseModel):
    """Licence facts needed for a local, deterministic policy decision.

    ``license_id`` is an SPDX identifier where possible or a ``LicenseRef-*``
    value for project-authored/data-owner-specific terms. This model does not
    replace legal review.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    license_id: str = Field(min_length=1, max_length=128)
    license_uri: str | None = Field(default=None, max_length=2048)
    redistribution_allowed: bool = False
    commercial_use_allowed: bool = False
    attribution_required: bool = False
    share_alike: bool = False
    notes: tuple[str, ...] = ()

    @field_validator("license_id")
    @classmethod
    def _trim_license(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("license_id must not be blank")
        return value


class DatasetReference(BaseModel):
    """Minimized reference suitable for Qwen research-metadata coordination.

    It contains no raw dataset content, prompt, credential or source document.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str = Field(pattern=SLUG_PATTERN)
    version: str = Field(pattern=SEMVER_PATTERN)
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    label_taxonomy: str = LABEL_TAXONOMY
    record_count: int = Field(ge=0)
    license_id: str = Field(min_length=1, max_length=128)
    generated_at: datetime


class Provenance(BaseModel):
    """Where a dataset came from and which transformations produced it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_type: Literal[
        "synthetic",
        "public_benchmark",
        "abstract_event_metadata",
        "internal_redacted",
    ]
    source_name: str = Field(min_length=1, max_length=256)
    source_uri: str | None = Field(default=None, max_length=2048)
    source_version: str | None = Field(default=None, max_length=128)
    creator: str | None = Field(default=None, max_length=256)
    collected_at: datetime | None = None
    license: LicenseInfo
    parent: DatasetReference | None = None
    transformations: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


class SourceMetadata(BaseModel):
    """Metadata every ingestion adapter must provide before records are read."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=1024)
    provenance: Provenance
    record_count_hint: int | None = Field(default=None, ge=0)
    schema_version: str = SCHEMA_VERSION


class DatasetRecord(BaseModel):
    """One normalized, pre-split training/evaluation record.

    ``text`` is an abstract security-event description or a public/synthetic
    sample after redaction and normalization, never a credential or private
    conversation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(pattern=RECORD_ID_PATTERN)
    text: str = Field(min_length=1, max_length=20_000)
    label: SecurityCategory
    group_id: str = Field(min_length=1, max_length=128)
    source_id: str = Field(pattern=SLUG_PATTERN)
    event_time: datetime | None = None
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _limit_metadata(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 32:
            raise ValueError("metadata supports at most 32 entries")
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError("metadata keys must be non-empty strings")
            if len(key) > 64 or len(item) > 512:
                raise ValueError("metadata key/value exceeds the schema limit")
        return dict(sorted(value.items()))


class FeatureVector(BaseModel):
    """Deterministic features; no corpus is fit at extraction time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dense: dict[str, float] = Field(default_factory=dict)
    hashed: tuple[float, ...] = ()

    @field_validator("dense")
    @classmethod
    def _finite_dense(cls, value: dict[str, float]) -> dict[str, float]:
        for key, item in value.items():
            if not key or len(key) > 96:
                raise ValueError("dense feature name is invalid")
            if not math.isfinite(item):
                raise ValueError("dense feature values must be finite")
        return dict(sorted(value.items()))


class ProcessedRecord(BaseModel):
    """A record after feature extraction and split assignment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str
    text: str
    label: SecurityCategory
    group_id: str
    source_id: str
    event_time: datetime | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    split: Literal["train", "validation", "test"]
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    token_count: int = Field(ge=0)
    features: FeatureVector
    redactions: int = Field(default=0, ge=0)
    truncated: bool = False

    def to_export(self, *, include_text: bool = True,
                  include_features: bool = True) -> dict[str, Any]:
        """Return a JSON-safe export record with minimization options."""
        payload: dict[str, Any] = {
            "record_id": self.record_id,
            "label": self.label.value,
            "group_id": self.group_id,
            "source_id": self.source_id,
            "event_time": self.event_time.isoformat() if self.event_time else None,
            "metadata": self.metadata,
            "split": self.split,
            "content_hash": self.content_hash,
            "token_count": self.token_count,
            "redactions": self.redactions,
            "truncated": self.truncated,
        }
        if include_text:
            payload["text"] = self.text
        if include_features:
            payload["features"] = self.features.model_dump(mode="json")
        return payload


class PipelineMetadata(BaseModel):
    """Reproducibility metadata recorded in every manifest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pipeline_name: str = PIPELINE_NAME
    pipeline_version: str = PIPELINE_VERSION
    python_version: str = Field(default_factory=lambda: sys.version.split()[0])
    seed: int = Field(ge=0)
    split_strategy: str
    config_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DatasetManifest(BaseModel):
    """Content-addressed dataset version and provenance record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=256)
    version: str = Field(pattern=SEMVER_PATTERN)
    schema_version: str = SCHEMA_VERSION
    label_taxonomy: str = LABEL_TAXONOMY
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    record_count: int = Field(ge=0)
    split_counts: dict[str, int] = Field(default_factory=dict)
    label_distribution: dict[str, int] = Field(default_factory=dict)
    split_fingerprints: dict[str, str] = Field(default_factory=dict)
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    provenance: Provenance
    pipeline: PipelineMetadata
    research_reference: DatasetReference
    limitations: tuple[str, ...] = ()

    def reference(self) -> DatasetReference:
        return self.research_reference


class PreprocessingConfig(BaseModel):
    """Configuration for a deterministic preprocessing run.

    Changing any field changes the manifest config hash. Ratios must sum to
    1.0 within 1e-9. Missing-value policies are explicit so no silent
    imputation is possible.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str = Field(default="synthetic-security-events", pattern=SLUG_PATTERN)
    name: str = Field(default="Synthetic security event dataset", min_length=1, max_length=256)
    dataset_version: str = Field(default="1.0.0", pattern=SEMVER_PATTERN)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)

    train_ratio: float = Field(default=0.70, gt=0.0, lt=1.0)
    validation_ratio: float = Field(default=0.15, gt=0.0, lt=1.0)
    test_ratio: float = Field(default=0.15, gt=0.0, lt=1.0)
    split_strategy: Literal[
        "stratified",
        "group_stratified",
        "temporal",
        "group_temporal",
    ] = "group_stratified"

    missing_text: Literal["drop", "error"] = "drop"
    missing_label: Literal["unknown", "error", "drop"] = "unknown"
    missing_group: Literal["default", "error", "drop"] = "default"
    missing_time: Literal["null", "error", "drop"] = "null"
    missing_record_id: Literal["generate", "error"] = "generate"
    invalid_label: Literal["error", "unknown", "drop"] = "error"
    unknown_fields: Literal["ignore", "error"] = "ignore"
    long_text: Literal["truncate", "error"] = "truncate"

    default_group: str = Field(default="ungrouped", min_length=1, max_length=128)
    max_text_chars: int = Field(default=8_000, ge=32, le=100_000)
    redact_sensitive: bool = True
    deduplicate: bool = True
    token_limit: int = Field(default=256, ge=1, le=4_096)
    hash_dimensions: int = Field(default=256, ge=16, le=4_096)
    enforce_leakage_free: bool = True
    allow_group_overlap: bool = False
    allow_temporal_overlap: bool = False
    purpose: Purpose = Purpose.TRAINING
    redistribute: bool = False
    min_records: int = Field(default=6, ge=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_ratios(self) -> PreprocessingConfig:
        total = self.train_ratio + self.validation_ratio + self.test_ratio
        if abs(total - 1.0) > 1e-9:
            raise ValueError("train/validation/test ratios must sum to 1.0")
        return self

    def fingerprint(self) -> str:
        """Stable hash of the configuration, excluding human notes."""
        payload = self.model_dump(mode="json", exclude={"limitations"})
        return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()


def canonical_json(value: Any) -> bytes:
    """Canonical UTF-8 JSON used for all dataset fingerprints."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def stable_seed(seed: int, *parts: str) -> int:
    """Derive a reproducible operation-specific seed without global RNG state."""
    material = "\x1f".join((str(seed), *parts)).encode("utf-8")
    return int.from_bytes(hashlib.blake2b(material, digest_size=8).digest(), "big")


def utc_now() -> datetime:
    return datetime.now(UTC)


def parse_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601 timestamps and normalize to UTC.

    ``None`` and blank values are returned as ``None`` so the caller can apply
    an explicit missing-time policy. Non-string values raise ``ValueError``.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        if not value.strip():
            return None
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"invalid ISO-8601 timestamp {value!r}") from exc
    else:
        raise TypeError("timestamp must be an ISO-8601 string or datetime")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def ensure_uuid(value: Any) -> UUID:
    """Validate a caller-supplied UUID without accepting unverified identity."""
    if isinstance(value, UUID):
        return value
    return UUID(str(value))


def version_tuple(version: str) -> tuple[int, int, int, str]:
    if not re.match(SEMVER_PATTERN, version):
        raise ManifestError(f"invalid semantic version {version!r}")
    main, _, pre = version.partition("-")
    major, minor, patch = (int(part) for part in main.split("."))
    return major, minor, patch, pre


def bump_version(version: str, *, part: Literal["major", "minor", "patch"] = "patch") -> str:
    major, minor, patch, _ = version_tuple(version)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"
