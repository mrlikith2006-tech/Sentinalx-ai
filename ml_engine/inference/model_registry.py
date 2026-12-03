"""Approved model registry and artifact-integrity contracts for inference.

The registry is a reviewable JSON document. It records model identity,
versioned metadata, artifact location and hash, approval evidence and lifecycle
history. It never grants an authorization, never downloads a model and never
executes unverified remote code.

Only artifacts inside an explicit artifact root are accepted. Formats that can
execute arbitrary code (pickle/joblib) are rejected. A legacy PyTorch state
dictionary is accepted only when the caller explicitly enables that restricted
format and the existing graph verifier validates the weights with
``weights_only=True``.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ml_engine.training.schema import canonical_json, sha256_bytes

REGISTRY_SCHEMA_VERSION = "1.0.0"
REGISTRY_NAME = "sentinelai-x-inference-models"
ADVISORY_EFFECT = "none"
HASH_PATTERN = r"^sha256:[0-9a-f]{64}$"
MODEL_ID_PATTERN = r"^[a-z0-9][a-z0-9_.-]{1,95}$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$"
_UNSET_HASH = "sha256:" + "0" * 64
_MAX_LIFECYCLE_EVENTS = 256


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def _latest_by(
    entries: Sequence[ModelRegistryEntry],
    attribute: Literal["updated_at", "created_at"],
) -> ModelRegistryEntry:
    """Return the newest entry, preferring later registry order on ties.

    Windows clock resolution can make two registrations share a timestamp.
    Preferring the later registry entry keeps selection deterministic and
    matches operator intent: the most recently registered version wins.
    """
    if not entries:
        raise ValueError("entries must not be empty")
    best = entries[0]
    for entry in entries[1:]:
        if getattr(entry, attribute) >= getattr(best, attribute):
            best = entry
    return best


class InferenceTask(str, Enum):
    """The typed inference capability a model provides."""

    INPUT_CLASSIFICATION = "input_classification"
    HYBRID_SECURITY_ASSESSMENT = "hybrid_security_assessment"
    BEHAVIORAL_ANOMALY = "behavioral_anomaly"
    GRAPH_RISK = "graph_risk"
    DRIFT_ASSESSMENT = "drift_assessment"
    EXPLAINABLE_AI = "explainable_ai"
    COLLABORATIVE_ASSESSMENT = "collaborative_assessment"


class ArtifactFormat(str, Enum):
    """Artifact encodings accepted by the registry.

    ``json``, ``linear-text-json``, ``skops+json`` and ``safetensors+json``
    contain no executable pickled object. ``torch-state-dict`` is restricted:
    it is loaded with ``weights_only=True`` only after hash verification and
    only when the operator explicitly enables it.
    """

    LINEAR_TEXT_JSON = "linear-text-json"
    GENERIC_JSON = "json"
    SKOPS_JSON = "skops+json"
    SAFETENSORS_JSON = "safetensors+json"
    TORCH_STATE_DICT = "torch-state-dict"
    COMPONENT = "component"


SAFE_ARTIFACT_FORMATS = frozenset(
    {
        ArtifactFormat.LINEAR_TEXT_JSON,
        ArtifactFormat.GENERIC_JSON,
        ArtifactFormat.SKOPS_JSON,
        ArtifactFormat.SAFETENSORS_JSON,
        ArtifactFormat.COMPONENT,
    }
)
RESTRICTED_ARTIFACT_FORMATS = frozenset({ArtifactFormat.TORCH_STATE_DICT})


class ModelStatus(str, Enum):
    """Lifecycle state of one registered model version."""

    REGISTERED = "registered"
    VALIDATED = "validated"
    APPROVED = "approved"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    RETIRED = "retired"
    REJECTED = "rejected"
    ROLLED_BACK = "rolled_back"


LOADABLE_STATUSES = frozenset({ModelStatus.APPROVED, ModelStatus.ACTIVE})


class ModelLifecycleAction(str, Enum):
    """Auditable registry lifecycle actions."""

    REGISTERED = "registered"
    APPROVED = "approved"
    PROMOTED = "promoted"
    ROLLED_BACK = "rolled_back"
    DEPRECATED = "deprecated"
    REJECTED = "rejected"


class ModelRegistryError(RuntimeError):
    """Base registry failure."""


class RegistryConflict(ModelRegistryError):
    """A concurrent write or a conflicting model version was detected."""


class ModelNotFound(ModelRegistryError):
    """The requested model or version is not registered."""


class ModelNotApproved(ModelRegistryError):
    """The model version is not approved for inference."""


class ArtifactIntegrityError(ModelRegistryError):
    """An artifact is missing, corrupt, untrusted or unverified."""


class ArtifactPathError(ArtifactIntegrityError):
    """An artifact path escapes the configured trusted roots."""


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    return max(low, min(high, float(value)))


class ModelMetadata(BaseModel):
    """Versioned, human-reviewable model card metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=1_024)
    task: InferenceTask
    labels: tuple[str, ...] = ()
    framework: str = Field(default="unknown", min_length=1, max_length=64)
    framework_version: str | None = Field(default=None, max_length=64)
    license_id: str = Field(default="LicenseRef-Unknown", min_length=1, max_length=128)
    base_model_id: str | None = Field(default=None, max_length=256)
    base_model_revision: str | None = Field(default=None, max_length=128)
    feature_schema_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    calibration: dict[str, Any] = Field(default_factory=dict)
    ood: dict[str, Any] = Field(default_factory=dict)
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    test_metrics: dict[str, Any] | None = None
    intended_use: str = Field(
        default=(
            "Advisory defensive inference inside SentinelAI X. It is not an "
            "authorization decision and must not grant or deny a permission."
        ),
        min_length=1,
        max_length=1_024,
    )
    out_of_scope: tuple[str, ...] = (
        "Granting or denying permissions.",
        "Replacing gateway authorization or human approval.",
        "Processing private conversations, credentials or confidential data.",
        "Claiming real-world performance from synthetic evaluation.",
    )
    limitations: tuple[str, ...] = ()
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT

    @field_validator("labels")
    @classmethod
    def _unique_labels(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(item.strip() for item in value if item.strip())
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("labels must be unique")
        return cleaned


class ModelLimits(BaseModel):
    """Per-model resource and timeout envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_batch_size: int = Field(default=64, ge=1, le=10_000)
    max_input_bytes: int = Field(default=1_000_000, ge=1, le=100_000_000)
    timeout_seconds: float = Field(default=10.0, gt=0.0, le=300.0)
    max_concurrency: int = Field(default=4, ge=1, le=1_000)
    estimated_memory_mb: float | None = Field(default=None, gt=0.0, le=1_000_000.0)
    max_sequence_length: int | None = Field(default=None, ge=1, le=1_000_000)
    max_graph_nodes: int | None = Field(default=None, ge=1, le=1_000_000)
    max_graph_edges: int | None = Field(default=None, ge=1, le=10_000_000)


class ModelProvenance(BaseModel):
    """Minimized provenance for one model version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str | None = Field(default=None, max_length=128)
    dataset_version: str | None = Field(default=None, max_length=64)
    dataset_content_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    training_config_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    source_commit: str | None = Field(default=None, max_length=128)
    environment: dict[str, str] = Field(default_factory=dict)
    created_by: str | None = Field(default=None, max_length=160)
    created_at: datetime = Field(default_factory=utc_now)


class ModelApproval(BaseModel):
    """Independent approval evidence for one artifact hash.

    The registry records the approval; it does not authenticate the approver.
    The integration layer must supply an actor identity that its own identity
    provider has already verified.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    approval_id: str = Field(min_length=1, max_length=128)
    approved_by: str = Field(min_length=1, max_length=160)
    approved_at: AwareDatetime
    artifact_hash: str = Field(pattern=HASH_PATTERN)
    scope: str = Field(default="inference", min_length=1, max_length=128)
    expires_at: AwareDatetime | None = None
    notes: str = Field(default="", max_length=1_024)
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _window(self) -> ModelApproval:
        if self.expires_at is not None and self.expires_at <= self.approved_at:
            raise ValueError("approval expiry must be after approval time")
        return self

    def is_valid(
        self,
        *,
        now: datetime | None = None,
        artifact_hash: str | None = None,
        scope: str = "inference",
    ) -> bool:
        moment = now or utc_now()
        if self.expires_at is not None and moment >= self.expires_at:
            return False
        if artifact_hash is not None and artifact_hash != self.artifact_hash:
            return False
        scopes = {item.strip() for item in self.scope.split(",") if item.strip()}
        return "inference" in scopes or "*" in scopes or scope in scopes


class LinearTextArtifact(BaseModel):
    """Auditable, dependency-free linear text classifier artifact.

    The artifact contains a vocabulary, one weight row per label, a bias and a
    temperature. It embeds no code, no pickle and no remote reference. It is a
    genuine model, not a mock: probabilities are computed from the stored
    parameters.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    artifact_type: Literal["linear_text_classifier"] = "linear_text_classifier"
    model_id: str = Field(pattern=MODEL_ID_PATTERN)
    model_version: str = Field(pattern=SEMVER_PATTERN)
    labels: tuple[str, ...] = Field(min_length=2)
    vocabulary: dict[str, int] = Field(min_length=1)
    idf: tuple[float, ...] | None = None
    weights: tuple[tuple[float, ...], ...]
    bias: tuple[float, ...]
    calibration_temperature: float = Field(default=1.0, gt=0.0, le=100.0)
    risk_scores: dict[str, float] = Field(default_factory=dict)
    description: str = Field(default="Linear text classifier", max_length=1_024)
    limitations: tuple[str, ...] = ()
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT
    artifact_hash: str = Field(default="", pattern=r"^(?:sha256:[0-9a-f]{64})?$")

    @field_validator("labels")
    @classmethod
    def _labels_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("labels must be unique")
        if any(not item.strip() for item in value):
            raise ValueError("labels must not be blank")
        return value

    @field_validator("vocabulary")
    @classmethod
    def _vocabulary_valid(cls, value: dict[str, int]) -> dict[str, int]:
        if any(not token.strip() for token in value):
            raise ValueError("vocabulary tokens must not be blank")
        indices = list(value.values())
        if any(index < 0 for index in indices):
            raise ValueError("vocabulary indices must be non-negative")
        if len(set(indices)) != len(indices):
            raise ValueError("vocabulary indices must be unique")
        return value

    @field_validator("risk_scores")
    @classmethod
    def _risk_scores_valid(cls, value: dict[str, float]) -> dict[str, float]:
        for key, item in value.items():
            if not key.strip():
                raise ValueError("risk score labels must not be blank")
            _clip(item)
        return value

    @model_validator(mode="after")
    def _shapes(self) -> LinearTextArtifact:
        width = len(self.vocabulary)
        if width < 1:
            raise ValueError("vocabulary must not be empty")
        if max(self.vocabulary.values()) >= width:
            raise ValueError("vocabulary index is outside the weight width")
        if len(self.weights) != len(self.labels):
            raise ValueError("weights need one row per label")
        if any(len(row) != width for row in self.weights):
            raise ValueError("each weight row must match the vocabulary width")
        if len(self.bias) != len(self.labels):
            raise ValueError("bias needs one value per label")
        if self.idf is not None and len(self.idf) != width:
            raise ValueError("idf must match the vocabulary width")
        if self.idf is not None and any(item <= 0.0 for item in self.idf):
            raise ValueError("idf values must be positive")
        if not set(self.risk_scores).issubset(set(self.labels)):
            raise ValueError("risk score labels must be a subset of labels")
        return self

    def parameter_payload(self) -> dict[str, Any]:
        """Return the canonical, hash-covered parameter payload."""
        return {
            "schema_version": self.schema_version,
            "artifact_type": self.artifact_type,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "labels": list(self.labels),
            "vocabulary": dict(sorted(self.vocabulary.items())),
            "idf": None if self.idf is None else [round(item, 12) for item in self.idf],
            "weights": [
                [round(item, 12) for item in row] for row in self.weights
            ],
            "bias": [round(item, 12) for item in self.bias],
            "calibration_temperature": round(self.calibration_temperature, 12),
            "risk_scores": {
                key: round(value, 12)
                for key, value in sorted(self.risk_scores.items())
            },
            "description": self.description,
            "limitations": list(self.limitations),
        }

    def compute_hash(self) -> str:
        return sha256_bytes(canonical_json(self.parameter_payload()))

    def with_hash(self) -> LinearTextArtifact:
        return self.model_copy(update={"artifact_hash": self.compute_hash()})


class ModelRegistryEntry(BaseModel):
    """One immutable model registration record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(pattern=MODEL_ID_PATTERN)
    model_version: str = Field(pattern=SEMVER_PATTERN)
    task: InferenceTask
    artifact_format: ArtifactFormat
    artifact_path: str = Field(min_length=1, max_length=1_024)
    artifact_hash: str = Field(pattern=HASH_PATTERN)
    artifact_size_bytes: int = Field(default=0, ge=0)
    adapter_id: str | None = Field(default=None, max_length=96)
    metadata: ModelMetadata
    limits: ModelLimits = Field(default_factory=ModelLimits)
    status: ModelStatus = ModelStatus.REGISTERED
    approval: ModelApproval | None = None
    supported_devices: tuple[str, ...] = ("cpu",)
    provenance: ModelProvenance = Field(default_factory=ModelProvenance)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    notes: str = Field(default="", max_length=2_000)
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _consistent(self) -> ModelRegistryEntry:
        if self.metadata.task is not self.task:
            raise ValueError("metadata task must match the entry task")
        if self.status in LOADABLE_STATUSES and self.approval is None:
            raise ValueError("approved or active entries require approval evidence")
        if self.approval is not None and self.approval.artifact_hash != self.artifact_hash:
            raise ValueError("approval hash does not match the artifact hash")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if not self.supported_devices:
            raise ValueError("at least one supported device is required")
        if any(item not in {"cpu", "cuda", "mps"} for item in self.supported_devices):
            raise ValueError("unsupported device in supported_devices")
        return self

    def is_loadable(self, *, now: datetime | None = None) -> bool:
        return (
            self.status in LOADABLE_STATUSES
            and self.approval is not None
            and self.approval.is_valid(now=now, artifact_hash=self.artifact_hash)
        )

    def require_loadable(self, *, now: datetime | None = None) -> None:
        if self.status not in LOADABLE_STATUSES:
            raise ModelNotApproved(
                f"{self.model_id} v{self.model_version} has status "
                f"{self.status.value!r}; approved or active is required"
            )
        if self.approval is None:
            raise ModelNotApproved(
                f"{self.model_id} v{self.model_version} has no approval evidence"
            )
        if not self.approval.is_valid(now=now, artifact_hash=self.artifact_hash):
            raise ModelNotApproved(
                f"{self.model_id} v{self.model_version} approval is expired or "
                "does not cover this artifact hash"
            )


class ModelLifecycleEvent(BaseModel):
    """Append-only lifecycle record for review and audit handoff."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: UUID = Field(default_factory=uuid4)
    occurred_at: datetime = Field(default_factory=utc_now)
    action: ModelLifecycleAction
    model_id: str = Field(pattern=MODEL_ID_PATTERN)
    model_version: str = Field(pattern=SEMVER_PATTERN)
    previous_version: str | None = Field(default=None, pattern=SEMVER_PATTERN)
    actor_ref: str = Field(min_length=1, max_length=160)
    reason: str = Field(default="", max_length=1_024)
    artifact_hash: str = Field(pattern=HASH_PATTERN)
    registry_revision: int = Field(ge=0)
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT


class ModelRegistryDocument(BaseModel):
    """The complete registry file contents."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = REGISTRY_SCHEMA_VERSION
    registry: str = REGISTRY_NAME
    revision: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utc_now)
    entries: tuple[ModelRegistryEntry, ...] = ()
    lifecycle_events: tuple[ModelLifecycleEvent, ...] = ()

    @model_validator(mode="after")
    def _unique_versions(self) -> ModelRegistryDocument:
        keys = [(item.model_id, item.model_version) for item in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("registry contains duplicate model versions")
        active: dict[str, str] = {}
        for item in self.entries:
            if item.status is ModelStatus.ACTIVE:
                if item.model_id in active:
                    raise ValueError(
                        f"{item.model_id} has more than one active version"
                    )
                active[item.model_id] = item.model_version
        return self


class RegistrationResult(BaseModel):
    """Outcome of one registration call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal["registered", "updated", "replaced"]
    entry: ModelRegistryEntry
    registry_revision: int = Field(ge=0)


class LifecycleResult(BaseModel):
    """Outcome of one promotion or rollback call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal[
        "approved",
        "promoted",
        "already_active",
        "rolled_back",
        "deprecated",
        "rejected",
    ]
    entry: ModelRegistryEntry
    previous_version: str | None = None
    registry_revision: int = Field(ge=0)
    event: ModelLifecycleEvent


class ArtifactVerification(BaseModel):
    """Result of verifying one artifact against its registry entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    artifact_format: ArtifactFormat
    safe_serialization: bool
    artifact_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    file_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    files_checked: int = Field(default=0, ge=0)
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    manifest: dict[str, Any] | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    verified_at: datetime = Field(default_factory=utc_now)

    def require_ok(self) -> None:
        if not self.ok:
            raise ArtifactIntegrityError(
                "artifact verification failed: " + "; ".join(self.errors)
            )


@runtime_checkable
class ArtifactVerifier(Protocol):
    """Port for format-specific artifact verification."""

    def verify(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:  # pragma: no cover - protocol
        ...


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _sha256_tree(root: Path) -> str:
    rows: list[dict[str, str]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        rows.append(
            {
                "path": path.relative_to(root).as_posix(),
                "hash": _sha256_file(path),
            }
        )
    return sha256_bytes(canonical_json(rows))


def _artifact_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    if not path.exists():
        return 0
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def component_artifact_hash(
    *,
    model_id: str,
    model_version: str,
    task: InferenceTask,
    adapter_id: str,
) -> str:
    """Return the deterministic identity hash for an in-process component."""
    return sha256_bytes(
        canonical_json(
            {
                "artifact_format": ArtifactFormat.COMPONENT.value,
                "model_id": model_id,
                "model_version": model_version,
                "task": task.value,
                "adapter_id": adapter_id,
            }
        )
    )


class DefaultArtifactVerifier:
    """Verify the supported artifact formats without importing them eagerly."""

    def __init__(self, *, allow_restricted_formats: bool = False) -> None:
        self.allow_restricted_formats = allow_restricted_formats

    def verify(self, entry: ModelRegistryEntry, path: Path) -> ArtifactVerification:
        if entry.artifact_format is ArtifactFormat.COMPONENT:
            component_hash = component_artifact_hash(
                model_id=entry.model_id,
                model_version=entry.model_version,
                task=entry.task,
                adapter_id=entry.adapter_id or "",
            )
            return ArtifactVerification(
                ok=True,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                artifact_hash=component_hash,
                file_hash=None,
                files_checked=0,
                warnings=("component adapter has no on-disk artifact",),
                details={
                    "artifact_path": entry.artifact_path,
                    "adapter_id": entry.adapter_id,
                },
            )
        if (
            entry.artifact_format in RESTRICTED_ARTIFACT_FORMATS
            and not self.allow_restricted_formats
        ):
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=False,
                errors=(
                    (
                        "restricted artifact format is disabled; set "
                        "allow_restricted_formats only for a reviewed legacy artifact"
                    ),
                ),
            )
        if not path.exists():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=entry.artifact_format in SAFE_ARTIFACT_FORMATS,
                errors=(f"artifact path does not exist: {path}",),
            )
        try:
            if entry.artifact_format is ArtifactFormat.LINEAR_TEXT_JSON:
                result = self._verify_linear_text(entry, path)
            elif entry.artifact_format is ArtifactFormat.SKOPS_JSON:
                result = self._verify_skops(entry, path)
            elif entry.artifact_format is ArtifactFormat.SAFETENSORS_JSON:
                result = self._verify_transformer(entry, path)
            elif entry.artifact_format is ArtifactFormat.TORCH_STATE_DICT:
                result = self._verify_graph(entry, path)
            elif entry.artifact_format is ArtifactFormat.GENERIC_JSON:
                result = self._verify_generic_json(entry, path)
            else:
                result = ArtifactVerification(
                    ok=False,
                    artifact_format=entry.artifact_format,
                    safe_serialization=False,
                    errors=(f"unsupported artifact format: {entry.artifact_format}",),
                )
        except Exception as exc:  # noqa: BLE001 - verification must never escape
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=entry.artifact_format in SAFE_ARTIFACT_FORMATS,
                errors=(f"artifact verification raised: {exc}",),
            )
        return self._check_entry_identity(entry, path, result)

    def _check_entry_identity(
        self, entry: ModelRegistryEntry, path: Path, result: ArtifactVerification
    ) -> ArtifactVerification:
        errors = list(result.errors)
        warnings = list(result.warnings)
        if result.artifact_hash is None:
            errors.append("verification did not produce an artifact hash")
        elif result.artifact_hash != entry.artifact_hash:
            errors.append("artifact hash does not match the registry entry")
        actual_size = _artifact_size(path)
        if entry.artifact_size_bytes > 0 and actual_size != entry.artifact_size_bytes:
            errors.append("artifact size does not match the registry entry")
        if entry.artifact_format in RESTRICTED_ARTIFACT_FORMATS:
            warnings.append(
                "restricted legacy format: loading requires an explicit operator "
                "setting and weights_only deserialization"
            )
        return result.model_copy(
            update={
                "ok": not errors,
                "errors": tuple(errors),
                "warnings": tuple(warnings),
                "details": {
                    **result.details,
                    "actual_size_bytes": actual_size,
                },
            }
        )

    def _verify_linear_text(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:
        if not path.is_file():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=("linear text artifact must be a single JSON file",),
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
        artifact = LinearTextArtifact.model_validate(payload)
        computed = artifact.compute_hash()
        errors: list[str] = []
        if artifact.model_id != entry.model_id:
            errors.append("artifact model_id does not match the registry entry")
        if artifact.model_version != entry.model_version:
            errors.append("artifact model_version does not match the registry entry")
        if artifact.artifact_hash:
            if artifact.artifact_hash != computed:
                errors.append("embedded artifact hash does not match the parameters")
        else:
            errors.append("artifact is missing its embedded artifact_hash")
        return ArtifactVerification(
            ok=not errors,
            artifact_format=entry.artifact_format,
            safe_serialization=True,
            artifact_hash=computed,
            file_hash=_sha256_file(path),
            files_checked=1,
            errors=tuple(errors),
            manifest=artifact.model_dump(mode="json"),
            details={
                "labels": list(artifact.labels),
                "vocabulary_size": len(artifact.vocabulary),
                "calibration_temperature": artifact.calibration_temperature,
            },
        )

    def _verify_skops(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:
        if not path.is_dir():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=("skops artifact must be a directory",),
            )
        try:
            from ml_engine.models.baseline.serialization import verify_artifact
        except Exception as exc:  # noqa: BLE001 - optional dependency boundary
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=(f"skops verifier is unavailable: {exc}",),
            )
        result = verify_artifact(path)
        manifest = result["manifest"]
        errors = list(result["errors"])
        if manifest.model_id != entry.model_id:
            errors.append("artifact model_id does not match the registry entry")
        if manifest.model_version != entry.model_version:
            errors.append("artifact model_version does not match the registry entry")
        return ArtifactVerification(
            ok=not errors,
            artifact_format=entry.artifact_format,
            safe_serialization=True,
            artifact_hash=result["artifact_hash"],
            file_hash=_sha256_tree(path),
            files_checked=len(manifest.files) + 2,
            errors=tuple(errors),
            manifest=manifest.model_dump(mode="json"),
            details={"safe_format": manifest.safe_format},
        )

    def _verify_transformer(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:
        if not path.is_dir():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=("transformer artifact must be a directory",),
            )
        try:
            from ml_engine.models.transformer.artifacts import (
                verify_transformer_artifact,
            )
        except Exception as exc:  # noqa: BLE001 - optional dependency boundary
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=(f"transformer verifier is unavailable: {exc}",),
            )
        result = verify_transformer_artifact(path)
        manifest = result["manifest"]
        errors = list(result["errors"])
        if manifest.model_id != entry.model_id:
            errors.append("artifact model_id does not match the registry entry")
        if manifest.model_version != entry.model_version:
            errors.append("artifact model_version does not match the registry entry")
        if not manifest.advisory_only:
            errors.append("transformer artifact is not marked advisory-only")
        if manifest.authorization_effect != ADVISORY_EFFECT:
            errors.append("transformer artifact claims an authorization effect")
        return ArtifactVerification(
            ok=not errors,
            artifact_format=entry.artifact_format,
            safe_serialization=True,
            artifact_hash=result["artifact_hash"],
            file_hash=_sha256_tree(path),
            files_checked=len(manifest.files) + 2,
            errors=tuple(errors),
            manifest=manifest.model_dump(mode="json"),
            details={"safe_format": manifest.safe_format},
        )

    def _verify_graph(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:
        if not path.is_dir():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=False,
                errors=("graph artifact must be a directory",),
            )
        try:
            from ml_engine.graph_intelligence.gnn_model import verify_graph_artifact
        except Exception as exc:  # noqa: BLE001 - optional dependency boundary
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=False,
                errors=(f"graph verifier is unavailable: {exc}",),
            )
        result = verify_graph_artifact(
            path, expected_artifact_hash=entry.artifact_hash
        )
        manifest = result.get("manifest")
        errors = list(result.get("issues", ()))
        if manifest is not None:
            if manifest.model_id != entry.model_id:
                errors.append("artifact model_id does not match the registry entry")
            if manifest.model_version != entry.model_version:
                errors.append("artifact model_version does not match the registry entry")
            if not manifest.advisory_only:
                errors.append("graph artifact is not marked advisory-only")
            if manifest.authorization_effect != ADVISORY_EFFECT:
                errors.append("graph artifact claims an authorization effect")
        return ArtifactVerification(
            ok=not errors,
            artifact_format=entry.artifact_format,
            safe_serialization=False,
            artifact_hash=result.get("artifact_hash"),
            file_hash=_sha256_tree(path),
            files_checked=len(manifest.files) if manifest is not None else 0,
            errors=tuple(errors),
            manifest=None if manifest is None else manifest.model_dump(mode="json"),
            details={"restricted_format": True},
        )

    def _verify_generic_json(
        self, entry: ModelRegistryEntry, path: Path
    ) -> ArtifactVerification:
        if not path.is_file():
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=("generic JSON artifact must be a single file",),
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return ArtifactVerification(
                ok=False,
                artifact_format=entry.artifact_format,
                safe_serialization=True,
                errors=("generic JSON artifact must contain an object",),
            )
        file_hash = _sha256_file(path)
        internal_hash = payload.get("artifact_hash")
        errors: list[str] = []
        if internal_hash is not None and (
            not isinstance(internal_hash, str)
            or not re.fullmatch(HASH_PATTERN, internal_hash)
        ):
            errors.append("embedded artifact_hash is malformed")
        return ArtifactVerification(
            ok=not errors,
            artifact_format=entry.artifact_format,
            safe_serialization=True,
            artifact_hash=file_hash,
            file_hash=file_hash,
            files_checked=1,
            errors=tuple(errors),
            manifest=payload,
            warnings=(
                (
                    "generic JSON has no model-specific semantic verifier; the "
                    "file hash is the integrity boundary"
                ),
            ),
        )


class ModelRegistry:
    """Local, versioned registry with optimistic concurrency and audit events."""

    def __init__(
        self,
        path: str | Path | None,
        artifact_root: str | Path,
        *,
        trusted_roots: Sequence[str | Path] = (),
        allow_restricted_formats: bool = False,
        verifier: ArtifactVerifier | None = None,
        clock: Any = utc_now,
    ) -> None:
        self.path = None if path is None else Path(path)
        self.artifact_root = Path(artifact_root).resolve()
        self.trusted_roots = tuple(
            Path(item).resolve() for item in (self.artifact_root, *trusted_roots)
        )
        self.allow_restricted_formats = allow_restricted_formats
        self.verifier = verifier or DefaultArtifactVerifier(
            allow_restricted_formats=allow_restricted_formats
        )
        self._clock = clock
        self._lock = threading.RLock()
        self._mtime_ns: int | None = None
        self._size: int | None = None
        self._document = self._load()

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise ModelRegistryError("registry clock must return an aware datetime")
        return value.astimezone(UTC)

    @property
    def document(self) -> ModelRegistryDocument:
        with self._lock:
            return self._document.model_copy(deep=True)

    @property
    def revision(self) -> int:
        with self._lock:
            return self._document.revision

    def _load(self) -> ModelRegistryDocument:
        if self.path is None or not self.path.is_file():
            return ModelRegistryDocument()
        try:
            document = ModelRegistryDocument.model_validate_json(
                self.path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise ModelRegistryError(
                f"invalid model registry {self.path}: {exc}"
            ) from exc
        stat = self.path.stat()
        self._mtime_ns = stat.st_mtime_ns
        self._size = stat.st_size
        return document

    def _reload_if_changed(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        stat = self.path.stat()
        if stat.st_mtime_ns == self._mtime_ns and stat.st_size == self._size:
            return
        loaded = self._load()
        if loaded.revision < self._document.revision:
            raise RegistryConflict(
                "registry file was replaced by an older revision; refusing to "
                "silently discard local state"
            )
        self._document = loaded

    def _save(self) -> None:
        self._reload_if_changed()
        if self.path is not None and self.path.is_file():
            try:
                current = ModelRegistryDocument.model_validate_json(
                    self.path.read_text(encoding="utf-8")
                )
            except Exception as exc:
                raise RegistryConflict(
                    f"registry changed concurrently and is invalid: {exc}"
                ) from exc
            if current.revision != self._document.revision:
                raise RegistryConflict(
                    "registry changed concurrently; reload and retry"
                )
        revision = self._document.revision + 1
        document = self._document.model_copy(
            update={"revision": revision, "updated_at": self._now()}
        )
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(
                json.dumps(
                    document.model_dump(mode="json"),
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            temporary.replace(self.path)
            stat = self.path.stat()
            self._mtime_ns = stat.st_mtime_ns
            self._size = stat.st_size
        self._document = document

    def _entry_index(self, model_id: str, model_version: str) -> int | None:
        for index, entry in enumerate(self._document.entries):
            if entry.model_id == model_id and entry.model_version == model_version:
                return index
        return None

    def _replace_entry(self, index: int, entry: ModelRegistryEntry) -> None:
        entries = list(self._document.entries)
        entries[index] = entry
        self._document = self._document.model_copy(update={"entries": tuple(entries)})

    def _append_event(
        self,
        *,
        action: ModelLifecycleAction,
        entry: ModelRegistryEntry,
        actor_ref: str,
        reason: str,
        previous_version: str | None = None,
    ) -> ModelLifecycleEvent:
        event = ModelLifecycleEvent(
            occurred_at=self._now(),
            action=action,
            model_id=entry.model_id,
            model_version=entry.model_version,
            previous_version=previous_version,
            actor_ref=actor_ref,
            reason=reason,
            artifact_hash=entry.artifact_hash,
            registry_revision=self._document.revision + 1,
        )
        events = self._document.lifecycle_events + (event,)
        self._document = self._document.model_copy(
            update={"lifecycle_events": events[-_MAX_LIFECYCLE_EVENTS:]}
        )
        return event

    def _resolve_artifact_path(self, entry: ModelRegistryEntry) -> Path:
        raw = Path(entry.artifact_path)
        if any(part == ".." for part in raw.parts):
            raise ArtifactPathError("artifact path must not contain '..'")
        candidate = raw if raw.is_absolute() else self.artifact_root / raw
        resolved = candidate.resolve(strict=False)
        for root in self.trusted_roots:
            try:
                resolved.relative_to(root)
            except ValueError:
                continue
            return resolved
        raise ArtifactPathError(
            f"artifact path {entry.artifact_path!r} is outside the trusted roots"
        )

    def artifact_path(self, entry: ModelRegistryEntry) -> Path:
        """Return the verified, trusted-root-resolved artifact path."""
        return self._resolve_artifact_path(entry)

    def verify_entry(self, entry: ModelRegistryEntry) -> ArtifactVerification:
        path = self._resolve_artifact_path(entry)
        return self.verifier.verify(entry, path)

    def register(
        self,
        entry: ModelRegistryEntry,
        *,
        allow_replace: bool = False,
        verify_artifact: bool = True,
    ) -> RegistrationResult:
        with self._lock:
            self._reload_if_changed()
            path = self._resolve_artifact_path(entry)
            if verify_artifact:
                verification = self.verifier.verify(entry, path)
                verification.require_ok()
            index = self._entry_index(entry.model_id, entry.model_version)
            if index is None:
                self._document = self._document.model_copy(
                    update={"entries": self._document.entries + (entry,)}
                )
                self._append_event(
                    action=ModelLifecycleAction.REGISTERED,
                    entry=entry,
                    actor_ref=entry.provenance.created_by or "registry",
                    reason=entry.notes or "model registered",
                )
                self._save()
                return RegistrationResult(
                    action="registered",
                    entry=entry,
                    registry_revision=self._document.revision,
                )
            existing = self._document.entries[index]
            if existing.artifact_hash == entry.artifact_hash:
                self._replace_entry(index, entry)
                self._save()
                return RegistrationResult(
                    action="updated",
                    entry=entry,
                    registry_revision=self._document.revision,
                )
            if not allow_replace:
                raise RegistryConflict(
                    f"{entry.model_id} v{entry.model_version} already exists with a "
                    "different artifact hash; register a new version"
                )
            if (
                existing.provenance.dataset_content_hash
                != entry.provenance.dataset_content_hash
                or existing.provenance.training_config_hash
                != entry.provenance.training_config_hash
            ):
                raise RegistryConflict(
                    "replacement refused: dataset or training configuration changed; "
                    "register a new version instead"
                )
            self._replace_entry(index, entry)
            self._save()
            return RegistrationResult(
                action="replaced",
                entry=entry,
                registry_revision=self._document.revision,
            )

    def register_artifact(
        self,
        *,
        model_id: str,
        model_version: str,
        task: InferenceTask,
        artifact_format: ArtifactFormat,
        artifact_path: str,
        metadata: ModelMetadata,
        adapter_id: str | None = None,
        limits: ModelLimits | None = None,
        approval: ModelApproval | None = None,
        supported_devices: Sequence[str] = ("cpu",),
        provenance: ModelProvenance | None = None,
        notes: str = "",
        allow_replace: bool = False,
    ) -> RegistrationResult:
        """Verify an artifact, build its entry and register it atomically."""
        if metadata.task is not task:
            raise ValueError("metadata task must match the requested task")
        provisional = ModelRegistryEntry(
            model_id=model_id,
            model_version=model_version,
            task=task,
            artifact_format=artifact_format,
            artifact_path=artifact_path,
            artifact_hash=_UNSET_HASH,
            adapter_id=adapter_id,
            metadata=metadata,
            limits=limits or ModelLimits(),
            approval=None,
            supported_devices=tuple(supported_devices),
            provenance=provenance or ModelProvenance(created_at=self._now()),
            notes=notes,
        )
        path = self._resolve_artifact_path(provisional)
        verification = self.verifier.verify(provisional, path)
        if verification.artifact_hash is None:
            verification = verification.model_copy(
                update={"errors": (*verification.errors, "missing artifact hash")}
            )
        # The provisional hash is deliberately wrong, so compare the other
        # identity checks before substituting the verified hash.
        identity_errors = tuple(
            error
            for error in verification.errors
            if error != "artifact hash does not match the registry entry"
        )
        if identity_errors or verification.artifact_hash is None:
            raise ArtifactIntegrityError(
                "artifact verification failed: " + "; ".join(identity_errors)
            )
        artifact_hash = verification.artifact_hash
        if approval is not None and approval.artifact_hash != artifact_hash:
            raise ModelNotApproved("approval does not cover the verified artifact hash")
        entry = provisional.model_copy(
            update={
                "artifact_hash": artifact_hash,
                "artifact_size_bytes": _artifact_size(path),
                "status": ModelStatus.APPROVED if approval else ModelStatus.REGISTERED,
                "approval": approval,
                "updated_at": self._now(),
            }
        )
        return self.register(entry, allow_replace=allow_replace, verify_artifact=True)

    def approve(
        self,
        model_id: str,
        model_version: str,
        approval: ModelApproval,
        *,
        actor_ref: str,
        reason: str = "",
    ) -> LifecycleResult:
        with self._lock:
            self._reload_if_changed()
            index = self._entry_index(model_id, model_version)
            if index is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            entry = self._document.entries[index]
            if entry.status in {ModelStatus.REJECTED, ModelStatus.RETIRED}:
                raise ModelNotApproved(
                    f"{model_id} v{model_version} is {entry.status.value} and cannot "
                    "be approved"
                )
            if approval.artifact_hash != entry.artifact_hash:
                raise ModelNotApproved("approval does not cover this artifact hash")
            updated = entry.model_copy(
                update={
                    "approval": approval,
                    "status": ModelStatus.APPROVED,
                    "updated_at": self._now(),
                }
            )
            self._replace_entry(index, updated)
            event = self._append_event(
                action=ModelLifecycleAction.APPROVED,
                entry=updated,
                actor_ref=actor_ref,
                reason=reason or "model approved",
            )
            self._save()
            return LifecycleResult(
                action="approved",
                entry=updated,
                registry_revision=self._document.revision,
                event=event,
            )

    def promote(
        self,
        model_id: str,
        model_version: str,
        approval: ModelApproval,
        *,
        actor_ref: str,
        reason: str = "",
    ) -> LifecycleResult:
        with self._lock:
            self._reload_if_changed()
            index = self._entry_index(model_id, model_version)
            if index is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            target = self._document.entries[index]
            if target.status is ModelStatus.ACTIVE:
                event = self._append_event(
                    action=ModelLifecycleAction.PROMOTED,
                    entry=target,
                    actor_ref=actor_ref,
                    reason=reason or "promotion is already active",
                )
                self._save()
                return LifecycleResult(
                    action="already_active",
                    entry=target,
                    registry_revision=self._document.revision,
                    event=event,
                )
            if target.status not in {ModelStatus.APPROVED, ModelStatus.ROLLED_BACK}:
                raise ModelNotApproved(
                    f"{model_id} v{model_version} must be approved before promotion"
                )
            if approval.artifact_hash != target.artifact_hash:
                raise ModelNotApproved("approval does not cover this artifact hash")
            previous: ModelRegistryEntry | None = None
            for other_index, other in enumerate(self._document.entries):
                if (
                    other.model_id == model_id
                    and other.status is ModelStatus.ACTIVE
                    and other.model_version != model_version
                ):
                    previous = other
                    self._replace_entry(
                        other_index,
                        other.model_copy(
                            update={
                                "status": ModelStatus.APPROVED,
                                "updated_at": self._now(),
                            }
                        ),
                    )
                    break
            updated = target.model_copy(
                update={
                    "approval": approval,
                    "status": ModelStatus.ACTIVE,
                    "updated_at": self._now(),
                }
            )
            self._replace_entry(index, updated)
            event = self._append_event(
                action=ModelLifecycleAction.PROMOTED,
                entry=updated,
                actor_ref=actor_ref,
                reason=reason or "model promoted",
                previous_version=(
                    None if previous is None else previous.model_version
                ),
            )
            self._save()
            return LifecycleResult(
                action="promoted",
                entry=updated,
                previous_version=None if previous is None else previous.model_version,
                registry_revision=self._document.revision,
                event=event,
            )

    def rollback(
        self,
        model_id: str,
        target_version: str,
        approval: ModelApproval,
        *,
        actor_ref: str,
        reason: str = "",
    ) -> LifecycleResult:
        with self._lock:
            self._reload_if_changed()
            index = self._entry_index(model_id, target_version)
            if index is None:
                raise ModelNotFound(f"{model_id} v{target_version} is not registered")
            target = self._document.entries[index]
            if target.status not in {
                ModelStatus.APPROVED,
                ModelStatus.ACTIVE,
                ModelStatus.ROLLED_BACK,
            }:
                raise ModelNotApproved(
                    f"{model_id} v{target_version} is not an approved rollback target"
                )
            if approval.artifact_hash != target.artifact_hash:
                raise ModelNotApproved("approval does not cover this artifact hash")
            previous: ModelRegistryEntry | None = None
            for other_index, other in enumerate(self._document.entries):
                if (
                    other.model_id == model_id
                    and other.status is ModelStatus.ACTIVE
                    and other.model_version != target_version
                ):
                    previous = other
                    self._replace_entry(
                        other_index,
                        other.model_copy(
                            update={
                                "status": ModelStatus.ROLLED_BACK,
                                "updated_at": self._now(),
                            }
                        ),
                    )
                    break
            updated = target.model_copy(
                update={
                    "approval": approval,
                    "status": ModelStatus.ACTIVE,
                    "updated_at": self._now(),
                }
            )
            self._replace_entry(index, updated)
            event = self._append_event(
                action=ModelLifecycleAction.ROLLED_BACK,
                entry=updated,
                actor_ref=actor_ref,
                reason=reason or "model rollback",
                previous_version=(
                    None if previous is None else previous.model_version
                ),
            )
            self._save()
            return LifecycleResult(
                action="rolled_back",
                entry=updated,
                previous_version=None if previous is None else previous.model_version,
                registry_revision=self._document.revision,
                event=event,
            )

    def deprecate(
        self, model_id: str, model_version: str, *, actor_ref: str, reason: str = ""
    ) -> LifecycleResult:
        with self._lock:
            self._reload_if_changed()
            index = self._entry_index(model_id, model_version)
            if index is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            entry = self._document.entries[index]
            updated = entry.model_copy(
                update={"status": ModelStatus.DEPRECATED, "updated_at": self._now()}
            )
            self._replace_entry(index, updated)
            event = self._append_event(
                action=ModelLifecycleAction.DEPRECATED,
                entry=updated,
                actor_ref=actor_ref,
                reason=reason or "model deprecated",
            )
            self._save()
            return LifecycleResult(
                action="deprecated",
                entry=updated,
                registry_revision=self._document.revision,
                event=event,
            )

    def reject(
        self, model_id: str, model_version: str, *, actor_ref: str, reason: str
    ) -> LifecycleResult:
        with self._lock:
            self._reload_if_changed()
            index = self._entry_index(model_id, model_version)
            if index is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            entry = self._document.entries[index]
            updated = entry.model_copy(
                update={"status": ModelStatus.REJECTED, "updated_at": self._now()}
            )
            self._replace_entry(index, updated)
            event = self._append_event(
                action=ModelLifecycleAction.REJECTED,
                entry=updated,
                actor_ref=actor_ref,
                reason=reason,
            )
            self._save()
            return LifecycleResult(
                action="rejected",
                entry=updated,
                registry_revision=self._document.revision,
                event=event,
            )

    def resolve(
        self,
        model_id: str,
        model_version: str | None = None,
        *,
        require_approved: bool = False,
    ) -> ModelRegistryEntry | None:
        with self._lock:
            self._reload_if_changed()
            matches = [
                entry
                for entry in self._document.entries
                if entry.model_id == model_id
                and (
                    model_version is None or entry.model_version == model_version
                )
                and (
                    not require_approved
                    or entry.is_loadable(now=self._now())
                )
            ]
            if not matches:
                return None
            if model_version is not None:
                return matches[0]
            for entry in matches:
                if entry.status is ModelStatus.ACTIVE and entry.is_loadable(
                    now=self._now()
                ):
                    return entry
            approved = [
                entry
                for entry in matches
                if entry.status is ModelStatus.APPROVED
                and entry.is_loadable(now=self._now())
            ]
            if approved:
                return _latest_by(approved, "updated_at")
            return _latest_by(matches, "created_at")

    def fallback(
        self, model_id: str, *, exclude_version: str
    ) -> ModelRegistryEntry | None:
        with self._lock:
            self._reload_if_changed()
            candidates = [
                entry
                for entry in self._document.entries
                if entry.model_id == model_id
                and entry.model_version != exclude_version
                and entry.is_loadable(now=self._now())
            ]
            if not candidates:
                return None
            return _latest_by(candidates, "updated_at")

    def list_entries(
        self,
        *,
        task: InferenceTask | None = None,
        status: ModelStatus | None = None,
    ) -> tuple[ModelRegistryEntry, ...]:
        with self._lock:
            self._reload_if_changed()
            return tuple(
                entry
                for entry in self._document.entries
                if (task is None or entry.task is task)
                and (status is None or entry.status is status)
            )

    def lifecycle(
        self, *, model_id: str | None = None
    ) -> tuple[ModelLifecycleEvent, ...]:
        with self._lock:
            self._reload_if_changed()
            return tuple(
                event
                for event in self._document.lifecycle_events
                if model_id is None or event.model_id == model_id
            )

    def next_version(self, model_id: str, *, base: str = "0.1.0") -> str:
        with self._lock:
            entries = [
                entry
                for entry in self._document.entries
                if entry.model_id == model_id
            ]
            if not entries:
                return base
            major, minor, _ = (int(part) for part in base.split("."))
            patches: list[int] = []
            for entry in entries:
                parts = entry.model_version.split(".")
                if (
                    len(parts) >= 3
                    and int(parts[0]) == major
                    and int(parts[1]) == minor
                ):
                    try:
                        patches.append(int(parts[2]))
                    except ValueError:
                        continue
            return f"{major}.{minor}.{(max(patches) + 1) if patches else 0}"

    def summary(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": entry.model_id,
                "model_version": entry.model_version,
                "task": entry.task.value,
                "status": entry.status.value,
                "artifact_format": entry.artifact_format.value,
                "artifact_hash": entry.artifact_hash,
                "approved": entry.is_loadable(now=self._now()),
                "advisory_only": entry.advisory_only,
                "authorization_effect": entry.authorization_effect,
            }
            for entry in self.list_entries()
        ]


def save_linear_text_artifact(
    path: str | Path, artifact: LinearTextArtifact
) -> LinearTextArtifact:
    """Write a hash-addressed linear text artifact atomically."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    hashed = artifact.with_hash()
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        json.dumps(hashed.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    return hashed


__all__ = [
    "ADVISORY_EFFECT",
    "REGISTRY_SCHEMA_VERSION",
    "RESTRICTED_ARTIFACT_FORMATS",
    "SAFE_ARTIFACT_FORMATS",
    "ArtifactFormat",
    "ArtifactIntegrityError",
    "ArtifactPathError",
    "ArtifactVerification",
    "ArtifactVerifier",
    "DefaultArtifactVerifier",
    "InferenceTask",
    "LifecycleResult",
    "LinearTextArtifact",
    "ModelApproval",
    "ModelLifecycleAction",
    "ModelLifecycleEvent",
    "ModelLimits",
    "ModelMetadata",
    "ModelNotApproved",
    "ModelNotFound",
    "ModelProvenance",
    "ModelRegistry",
    "ModelRegistryDocument",
    "ModelRegistryEntry",
    "ModelRegistryError",
    "ModelStatus",
    "RegistrationResult",
    "RegistryConflict",
    "component_artifact_hash",
    "save_linear_text_artifact",
    "utc_now",
]
