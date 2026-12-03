"""Approved-model inference service for the SentinelAI X ML engine.

The service exposes one typed contract per ML task, loads only hash-verified
artifacts registered for the ``approved`` or ``active`` lifecycle state, and
never downloads or executes remote model code. A prediction is advisory: it
cannot grant, deny or change a permission. The independent security gateway
remains the only decision authority.

Genuine model predictions, deterministic mock responses and explicit
unavailable states are represented by separate ``PredictionOrigin`` values so
that a caller cannot mistake a placeholder for a model output.
"""
from __future__ import annotations

import asyncio
import hmac
import math
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import (
    Annotated,
    Any,
    Generic,
    Literal,
    Protocol,
    TypeAlias,
    TypeVar,
    cast,
    runtime_checkable,
)
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

try:  # FastAPI is optional for library-only users; create_app needs it.
    from fastapi import Response as _FastAPIResponse
except Exception:  # noqa: BLE001 - optional dependency boundary
    _FastAPIResponse = Any  # type: ignore[misc,assignment]

from ml_engine.inference.model_registry import (
    ADVISORY_EFFECT,
    HASH_PATTERN,
    MODEL_ID_PATTERN,
    SEMVER_PATTERN,
    ArtifactFormat,
    ArtifactIntegrityError,
    ArtifactPathError,
    InferenceTask,
    LifecycleResult,
    LinearTextArtifact,
    ModelApproval,
    ModelLimits,
    ModelMetadata,
    ModelNotApproved,
    ModelNotFound,
    ModelProvenance,
    ModelRegistry,
    ModelRegistryEntry,
    ModelRegistryError,
    ModelStatus,
    RegistrationResult,
    component_artifact_hash,
    utc_now,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

SERVICE_NAME = "sentinelai-x-inference"
SERVICE_VERSION = "0.1.0"
INFERENCE_SCHEMA_VERSION = "1.0.0"
DECISION_AUTHORITY = "external_security_gateway"
_UNSET_HASH = "sha256:" + "0" * 64
_MAX_RESULT_ITEMS = 4_096

# Stable error codes returned in results and HTTP error bodies.
ERROR_MODEL_NOT_FOUND = "model_not_found"
ERROR_MODEL_NOT_APPROVED = "model_not_approved"
ERROR_ARTIFACT_INTEGRITY = "artifact_integrity"
ERROR_ADAPTER_UNAVAILABLE = "adapter_unavailable"
ERROR_TIMEOUT = "timeout"
ERROR_RESOURCE_LIMIT = "resource_limit"
ERROR_INVALID_REQUEST = "invalid_request"
ERROR_INFERENCE_FAILED = "inference_failed"
ERROR_MOCK_DISABLED = "mock_disabled"


class InferenceServiceError(RuntimeError):
    """Base failure with a stable machine-readable code."""

    def __init__(self, message: str, *, code: str = ERROR_INFERENCE_FAILED) -> None:
        super().__init__(message)
        self.code = code


class InvalidInferenceRequest(InferenceServiceError):
    """The request violates a contract or a configured resource limit."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=ERROR_INVALID_REQUEST)


class ModelUnavailable(InferenceServiceError):
    """No approved model can serve the request."""

    def __init__(self, message: str, *, code: str = ERROR_MODEL_NOT_FOUND) -> None:
        super().__init__(message, code=code)


class AdapterUnavailable(InferenceServiceError):
    """No approved adapter can load or score this artifact."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=ERROR_ADAPTER_UNAVAILABLE)


class InferenceTimeout(InferenceServiceError):
    """A bounded inference call exceeded its deadline."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=ERROR_TIMEOUT)


class ResourceLimitExceeded(InferenceServiceError):
    """A memory, batch, input or concurrency envelope was exceeded."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=ERROR_RESOURCE_LIMIT)


class PredictionOrigin(str, Enum):
    """Whether a result came from a model, a mock or no model at all."""

    MODEL = "model"
    MOCK = "mock"
    UNAVAILABLE = "unavailable"


class InferenceStatus(str, Enum):
    """Outcome status of one inference call."""

    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class UncertaintyTier(str, Enum):
    """Coarse uncertainty band used by the UI and review policy."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class HealthState(str, Enum):
    """Service health states."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


class DevicePreference(str, Enum):
    """Requested execution device."""

    AUTO = "auto"
    CPU = "cpu"
    CUDA = "cuda"
    MPS = "mps"


class InferenceEventKind(str, Enum):
    """Inference lifecycle notifications for observability handoff."""

    MODEL_LOADED = "model.loaded"
    MODEL_UNLOADED = "model.unloaded"
    INFERENCE_COMPLETED = "inference.completed"
    INFERENCE_UNAVAILABLE = "inference.unavailable"
    INFERENCE_FALLBACK = "inference.fallback"
    INFERENCE_FAILED = "inference.failed"


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    return max(low, min(high, float(value)))


def _tier_for(score: float) -> UncertaintyTier:
    if score <= 0.33:
        return UncertaintyTier.LOW
    if score <= 0.66:
        return UncertaintyTier.MODERATE
    return UncertaintyTier.HIGH


class UncertaintyReport(BaseModel):
    """Calibrated confidence and its explicit uncertainty basis."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    score: float = Field(ge=0.0, le=1.0)
    tier: UncertaintyTier
    confidence: float = Field(ge=0.0, le=1.0)
    method: str = Field(min_length=1, max_length=64)
    coverage: float = Field(default=1.0, ge=0.0, le=1.0)
    components: dict[str, float] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    interpretation: str = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def _consistent(self) -> UncertaintyReport:
        if abs(self.confidence - (1.0 - self.score)) > 1e-9:
            raise ValueError("confidence must equal one minus the uncertainty score")
        if self.tier is not _tier_for(self.score):
            raise ValueError("uncertainty tier does not match the score")
        for name, value in self.components.items():
            if not name or len(name) > 64:
                raise ValueError("uncertainty component names must be 1-64 characters")
            if not 0.0 <= float(value) <= 1.0:
                raise ValueError("uncertainty components must be in [0, 1]")
        return self


def uncertainty_report(
    score: float,
    *,
    method: str,
    coverage: float = 1.0,
    components: dict[str, float] | None = None,
    reasons: Sequence[str] = (),
    interpretation: str | None = None,
) -> UncertaintyReport:
    """Build a consistent uncertainty report from a unit-scale score."""
    bounded = _clip(score)
    default_interpretation = (
        "Uncertainty is low; the model output is stable but remains advisory."
        if bounded <= 0.33
        else (
            "Uncertainty is moderate; review the evidence before relying on it."
            if bounded <= 0.66
            else "Uncertainty is high; treat this output as insufficient evidence."
        )
    )
    return UncertaintyReport(
        score=bounded,
        tier=_tier_for(bounded),
        confidence=1.0 - bounded,
        method=method,
        coverage=_clip(coverage),
        components=dict(components or {}),
        reasons=tuple(reasons),
        interpretation=interpretation or default_interpretation,
    )


def uncertainty_from_probabilities(
    probabilities: dict[str, float],
    *,
    method: str = "entropy_margin",
    coverage: float = 1.0,
    reasons: Sequence[str] = (),
) -> UncertaintyReport:
    """Combine normalized entropy and probability margin into one score."""
    values = [float(item) for item in probabilities.values() if float(item) > 0.0]
    if not values:
        return uncertainty_report(
            1.0,
            method="empty_probabilities",
            coverage=0.0,
            reasons=("no_probabilities",),
            interpretation="The model returned no probability distribution.",
        )
    total = sum(values)
    normalized = [item / total for item in values]
    if len(normalized) > 1:
        entropy = -sum(item * math.log(item) for item in normalized)
        entropy = entropy / math.log(len(normalized))
    else:
        entropy = 0.0
    ordered = sorted(normalized, reverse=True)
    margin = 1.0 - ordered[0]
    if len(ordered) > 1:
        margin = max(0.0, ordered[0] - ordered[1])
    score = 0.5 * entropy + 0.5 * (1.0 - ordered[0])
    return uncertainty_report(
        score,
        method=method,
        coverage=coverage,
        components={
            "normalized_entropy": _clip(entropy),
            "probability_margin": _clip(margin),
            "top_probability": _clip(ordered[0]),
        },
        reasons=reasons,
    )


class FallbackReport(BaseModel):
    """Bounded record of one fallback attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attempted: bool
    used: bool
    from_model_id: str
    from_model_version: str
    to_model_id: str | None = None
    to_model_version: str | None = None
    reason_code: str | None = None
    reason: str | None = None


class InferenceRequest(BaseModel):
    """Fields shared by every typed inference request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID | None = None
    correlation_id: UUID | None = None
    model_id: str = Field(pattern=MODEL_ID_PATTERN)
    model_version: str | None = Field(default=None, pattern=SEMVER_PATTERN)
    device: DevicePreference = DevicePreference.AUTO
    timeout_seconds: float | None = Field(default=None, gt=0.0, le=300.0)
    allow_fallback: bool = True
    allow_mock: bool = False
    include_details: bool = True
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _bounded_metadata(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 32:
            raise ValueError("metadata may contain at most 32 entries")
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("metadata keys must be 1-64 characters")
            if len(item) > 512:
                raise ValueError("metadata values must be at most 512 characters")
        return value


class TextInferenceRequest(InferenceRequest):
    """Common text payload for classifier-style tasks."""

    texts: tuple[str, ...] = Field(min_length=1, max_length=1_024)

    @field_validator("texts")
    @classmethod
    def _bounded_texts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        total = 0
        for text in value:
            if len(text) > 100_000:
                raise ValueError("one input exceeds the 100000-character limit")
            total += len(text.encode("utf-8"))
        if total > 10_000_000:
            raise ValueError("the request exceeds the 10 MB input envelope")
        return value


class InputClassificationRequest(TextInferenceRequest):
    """Classify one or more minimized text inputs."""

    task: Literal[InferenceTask.INPUT_CLASSIFICATION] = (
        InferenceTask.INPUT_CLASSIFICATION
    )


class HybridSignalInput(BaseModel):
    """One detector signal supplied to a hybrid assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str = Field(min_length=1, max_length=96)
    kind: str = Field(default="unknown", min_length=1, max_length=64)
    risk: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    label: str | None = Field(default=None, max_length=96)
    available: bool = True
    weight: float = Field(default=1.0, gt=0.0, le=1.0)
    reasons: tuple[str, ...] = ()


class HybridSecurityAssessmentRequest(InferenceRequest):
    """Combine independent detector signals into one advisory assessment."""

    task: Literal[InferenceTask.HYBRID_SECURITY_ASSESSMENT] = (
        InferenceTask.HYBRID_SECURITY_ASSESSMENT
    )
    signals: tuple[HybridSignalInput, ...] = Field(min_length=1, max_length=64)
    context: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("context")
    @classmethod
    def _bounded_context(
        cls, value: dict[str, str | int | float | bool]
    ) -> dict[str, str | int | float | bool]:
        if len(value) > 32:
            raise ValueError("context may contain at most 32 entries")
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("context keys must be 1-64 characters")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("context floats must be finite")
            if isinstance(item, str) and len(item) > 512:
                raise ValueError("context strings must be at most 512 characters")
        return value


class BehaviorEventInput(BaseModel):
    """One label-free behavioral event for anomaly scoring."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1, max_length=160)
    features: dict[str, float] = Field(min_length=1, max_length=128)
    occurred_at: AwareDatetime | None = None

    @field_validator("features")
    @classmethod
    def _finite_features(cls, value: dict[str, float]) -> dict[str, float]:
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("feature names must be 1-64 characters")
            if not math.isfinite(item):
                raise ValueError("feature values must be finite")
        return value


class BehavioralAnomalyAssessmentRequest(InferenceRequest):
    """Score behavioral events for anomalies."""

    task: Literal[InferenceTask.BEHAVIORAL_ANOMALY] = (
        InferenceTask.BEHAVIORAL_ANOMALY
    )
    events: tuple[BehaviorEventInput, ...] = Field(min_length=1, max_length=256)


class GraphNodeInput(BaseModel):
    """One label-free node in a synthetic security graph."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1, max_length=160)
    node_type: str = Field(min_length=1, max_length=64)
    organization_id: str = Field(min_length=1, max_length=96)
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool] = Field(default_factory=dict)

    @field_validator("attributes")
    @classmethod
    def _finite_attributes(
        cls, value: dict[str, float | int | str | bool]
    ) -> dict[str, float | int | str | bool]:
        if len(value) > 64:
            raise ValueError("a node may have at most 64 attributes")
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("attribute names must be 1-64 characters")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("attribute floats must be finite")
            if isinstance(item, str) and len(item) > 256:
                raise ValueError("attribute strings must be at most 256 characters")
        return value


class GraphEdgeInput(BaseModel):
    """One label-free directed edge in a synthetic security graph."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str = Field(min_length=1, max_length=160)
    edge_type: str = Field(min_length=1, max_length=64)
    source_id: str = Field(min_length=1, max_length=160)
    target_id: str = Field(min_length=1, max_length=160)
    organization_id: str = Field(min_length=1, max_length=96)
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool] = Field(default_factory=dict)

    @field_validator("attributes")
    @classmethod
    def _finite_attributes(
        cls, value: dict[str, float | int | str | bool]
    ) -> dict[str, float | int | str | bool]:
        if len(value) > 64:
            raise ValueError("an edge may have at most 64 attributes")
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("attribute names must be 1-64 characters")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("attribute floats must be finite")
            if isinstance(item, str) and len(item) > 256:
                raise ValueError("attribute strings must be at most 256 characters")
        return value


class GraphRiskAssessmentRequest(InferenceRequest):
    """Score nodes in a synthetic security graph."""

    task: Literal[InferenceTask.GRAPH_RISK] = InferenceTask.GRAPH_RISK
    graph_organization_id: str = Field(min_length=1, max_length=96)
    snapshot_id: str = Field(min_length=1, max_length=160)
    cutoff: AwareDatetime
    nodes: tuple[GraphNodeInput, ...] = Field(min_length=1, max_length=100_000)
    edges: tuple[GraphEdgeInput, ...] = Field(default=(), max_length=1_000_000)
    graph_metadata: dict[str, float | int | str | bool] = Field(default_factory=dict)
    synthetic: bool = True

    @model_validator(mode="after")
    def _synthetic_only(self) -> GraphRiskAssessmentRequest:
        if not self.synthetic:
            raise ValueError("graph inference is synthetic-only")
        return self


class DriftAssessmentRequest(InferenceRequest):
    """Compare reference and current numeric distributions."""

    task: Literal[InferenceTask.DRIFT_ASSESSMENT] = (
        InferenceTask.DRIFT_ASSESSMENT
    )
    reference: dict[str, tuple[float, ...]] = Field(min_length=1, max_length=128)
    current: dict[str, tuple[float, ...]] = Field(min_length=1, max_length=128)
    reference_labels: tuple[str, ...] = ()
    current_labels: tuple[str, ...] = ()
    reference_confidences: tuple[float, ...] = ()
    current_confidences: tuple[float, ...] = ()

    @model_validator(mode="after")
    def _matching_features(self) -> DriftAssessmentRequest:
        if set(self.reference) != set(self.current):
            raise ValueError("reference and current feature sets must match")
        for name, values in self.reference.items():
            if not values or len(values) > 100_000:
                raise ValueError(f"reference feature {name!r} has an invalid size")
            if any(not math.isfinite(item) for item in values):
                raise ValueError("reference values must be finite")
        for name, values in self.current.items():
            if not values or len(values) > 100_000:
                raise ValueError(f"current feature {name!r} has an invalid size")
            if any(not math.isfinite(item) for item in values):
                raise ValueError("current values must be finite")
        for values in (self.reference_confidences, self.current_confidences):
            if any(not 0.0 <= item <= 1.0 for item in values):
                raise ValueError("confidence values must be in [0, 1]")
        return self


class ExplanationEvidenceInput(BaseModel):
    """One bounded evidence row supplied to an explanation adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=128)
    kind: str = Field(default="evidence", min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=128)
    contribution: float
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    available: bool = True
    description: str = Field(default="", max_length=320)

    @field_validator("contribution")
    @classmethod
    def _finite_contribution(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("contribution must be finite")
        return value


class ExplainableAIRequest(InferenceRequest):
    """Compose an advisory explanation from bounded evidence rows."""

    task: Literal[InferenceTask.EXPLAINABLE_AI] = InferenceTask.EXPLAINABLE_AI
    subject_id: str = Field(min_length=1, max_length=160)
    explanation_kind: str = Field(default="composite_assessment", max_length=64)
    target_label: str | None = Field(default=None, max_length=128)
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    baseline_score: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence: tuple[ExplanationEvidenceInput, ...] = Field(
        default=(), max_length=100
    )


class CollaborativeCaseInput(BaseModel):
    """Minimized case evidence for the collaborative assessor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: UUID = Field(default_factory=uuid4)
    subject_ref: UUID
    threat: dict[str, Any] | None = None
    behavior: dict[str, Any] | None = None
    graph: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _has_evidence(self) -> CollaborativeCaseInput:
        if self.threat is None and self.behavior is None and self.graph is None:
            raise ValueError("a case needs at least one evidence family")
        return self


class CollaborativeSecurityAssessmentRequest(InferenceRequest):
    """Request a collaborative assessment from approved agent components."""

    task: Literal[InferenceTask.COLLABORATIVE_ASSESSMENT] = (
        InferenceTask.COLLABORATIVE_ASSESSMENT
    )
    case: CollaborativeCaseInput
    weights: dict[str, float] = Field(default_factory=dict)

    @field_validator("weights")
    @classmethod
    def _bounded_weights(cls, value: dict[str, float]) -> dict[str, float]:
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("weight names must be 1-64 characters")
            if not math.isfinite(item) or item <= 0.0:
                raise ValueError("weights must be positive and finite")
        return value


AnyInferenceRequest: TypeAlias = Annotated[
    InputClassificationRequest | HybridSecurityAssessmentRequest | BehavioralAnomalyAssessmentRequest | GraphRiskAssessmentRequest | DriftAssessmentRequest | ExplainableAIRequest | CollaborativeSecurityAssessmentRequest,
    Field(discriminator="task"),
]


class ClassificationItem(BaseModel):
    """One text-classification prediction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_index: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=128)
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)
    uncertainty: UncertaintyReport


class HybridSignalAssessmentItem(BaseModel):
    """One detector contribution inside a hybrid assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str = Field(min_length=1, max_length=96)
    status: str = Field(min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=96)
    risk: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    effective_weight: float = Field(default=0.0, ge=0.0, le=1.0)
    contribution: float = Field(default=0.0, ge=0.0, le=1.0)
    reasons: tuple[str, ...] = ()


class BehaviorAnomalyItem(BaseModel):
    """One behavioral anomaly prediction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=96)
    anomaly_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    top_features: tuple[str, ...] = ()
    uncertainty: UncertaintyReport


class GraphNodeRiskItem(BaseModel):
    """One graph-node risk prediction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=96)
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)
    uncertainty: UncertaintyReport


class DriftFeatureItem(BaseModel):
    """One feature-level drift measurement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    feature: str = Field(min_length=1, max_length=128)
    drift: bool
    statistic: float
    threshold: float | None = None
    p_value: float | None = Field(default=None, ge=0.0, le=1.0)
    reference_mean: float
    current_mean: float
    mean_delta: float


class ExplanationEvidenceItem(BaseModel):
    """One ranked explanation evidence row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=128)
    contribution: float
    share: float = Field(ge=0.0, le=1.0)
    direction: Literal["increases", "decreases", "neutral"]
    rank: int = Field(ge=1)
    available: bool = True


class CollaborativeAgentItem(BaseModel):
    """One agent contribution inside a collaborative assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str = Field(min_length=1, max_length=96)
    role: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=96)
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    status: str = Field(default="available", max_length=64)
    weight: float = Field(default=0.0, ge=0.0, le=1.0)


InferenceItem: TypeAlias = ClassificationItem | HybridSignalAssessmentItem | BehaviorAnomalyItem | GraphNodeRiskItem | DriftFeatureItem | ExplanationEvidenceItem | CollaborativeAgentItem

ItemT = TypeVar("ItemT")


class InferenceResult(BaseModel, Generic[ItemT]):
    """One advisory inference result with explicit provenance and limits."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    result_id: UUID = Field(default_factory=uuid4)
    schema_version: str = INFERENCE_SCHEMA_VERSION
    request_id: UUID
    organization_id: UUID | None = None
    correlation_id: UUID = Field(default_factory=uuid4)
    task: InferenceTask
    status: InferenceStatus
    origin: PredictionOrigin
    service_available: bool
    model_id: str
    model_version: str
    artifact_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    adapter_id: str | None = None
    device: str = "cpu"
    model_loaded: bool = False
    label: str | None = Field(default=None, max_length=128)
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)
    uncertainty: UncertaintyReport
    items: tuple[ItemT, ...] = ()
    fallback: FallbackReport | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    reason_code: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=512)
    details: dict[str, Any] = Field(default_factory=dict)
    mock: bool = False
    advisory_only: Literal[True] = True
    authorization_evaluated: Literal[False] = False
    authorization_effect: Literal["none"] = ADVISORY_EFFECT
    decision_authority: Literal["external_security_gateway"] = DECISION_AUTHORITY
    limitations: tuple[str, ...] = ()
    created_at: datetime = Field(default_factory=utc_now)
    result_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def _consistent(self) -> InferenceResult[ItemT]:
        if self.origin is PredictionOrigin.MOCK and not self.mock:
            raise ValueError("mock origin must be marked mock")
        if self.mock and self.origin is not PredictionOrigin.MOCK:
            raise ValueError("only mock results may set mock=True")
        if self.origin is PredictionOrigin.UNAVAILABLE:
            if self.service_available:
                raise ValueError("unavailable results cannot claim service availability")
            if self.status not in {
                InferenceStatus.UNAVAILABLE,
                InferenceStatus.FAILED,
            }:
                raise ValueError("unavailable origin requires an unavailable status")
        if self.status is InferenceStatus.OK and self.origin is PredictionOrigin.UNAVAILABLE:
            raise ValueError("an ok result needs a model or mock origin")
        if len(self.items) > _MAX_RESULT_ITEMS:
            raise ValueError("result item count exceeds the configured maximum")
        computed = self._digest()
        if self.result_hash == _UNSET_HASH:
            object.__setattr__(self, "result_hash", computed)
        elif self.result_hash != computed:
            raise ValueError("result_hash does not match the result content")
        return self

    def _digest(self) -> str:
        payload = self.model_dump(mode="json", exclude={"result_hash"})
        return sha256_bytes(canonical_json(payload))


InputClassificationResult = InferenceResult[ClassificationItem]
HybridSecurityAssessmentResult = InferenceResult[HybridSignalAssessmentItem]
BehavioralAnomalyAssessmentResult = InferenceResult[BehaviorAnomalyItem]
GraphRiskAssessmentResult = InferenceResult[GraphNodeRiskItem]
DriftAssessmentResult = InferenceResult[DriftFeatureItem]
ExplainableAIResult = InferenceResult[ExplanationEvidenceItem]
CollaborativeSecurityAssessmentResult = InferenceResult[CollaborativeAgentItem]
AnyInferenceResult: TypeAlias = InferenceResult[Any]


class BatchInferenceRequest(BaseModel):
    """A bounded, ordered batch of heterogeneous inference requests."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    requests: tuple[AnyInferenceRequest, ...] = Field(min_length=1, max_length=256)


class ModelInfo(BaseModel):
    """Reviewable catalog entry for one registered model version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    task: InferenceTask
    status: ModelStatus
    artifact_format: ArtifactFormat
    artifact_hash: str
    artifact_size_bytes: int = Field(ge=0)
    adapter_id: str | None = None
    display_name: str
    description: str
    labels: tuple[str, ...] = ()
    framework: str
    framework_version: str | None = None
    license_id: str
    approved: bool
    loadable: bool
    loaded: bool
    supported_devices: tuple[str, ...] = ()
    limits: ModelLimits
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    intended_use: str
    limitations: tuple[str, ...] = ()
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT


class HealthReport(BaseModel):
    """Liveness and capacity summary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    service: str = SERVICE_NAME
    version: str = SERVICE_VERSION
    state: HealthState
    checked_at: datetime = Field(default_factory=utc_now)
    uptime_seconds: float = Field(ge=0.0)
    registry_revision: int = Field(ge=0)
    models_registered: int = Field(ge=0)
    models_loadable: int = Field(ge=0)
    models_loaded: int = Field(ge=0)
    default_device: str
    event_sink_errors: int = Field(default=0, ge=0)
    details: dict[str, Any] = Field(default_factory=dict)
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT


class ReadinessReport(BaseModel):
    """Whether the service can serve an approved model right now."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    service: str = SERVICE_NAME
    version: str = SERVICE_VERSION
    ready: bool
    checked_at: datetime = Field(default_factory=utc_now)
    checks: dict[str, bool] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT


class LatencySummary(BaseModel):
    """Aggregated latency and outcome counters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    count: int = Field(default=0, ge=0)
    errors: int = Field(default=0, ge=0)
    timeouts: int = Field(default=0, ge=0)
    unavailable: int = Field(default=0, ge=0)
    mean_ms: float = Field(default=0.0, ge=0.0)
    p50_ms: float = Field(default=0.0, ge=0.0)
    p95_ms: float = Field(default=0.0, ge=0.0)
    max_ms: float = Field(default=0.0, ge=0.0)


class InferenceMetrics(BaseModel):
    """Process-local counters and bounded latency summaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    service: str = SERVICE_NAME
    started_at: datetime
    uptime_seconds: float = Field(ge=0.0)
    total_requests: int = Field(default=0, ge=0)
    completed: int = Field(default=0, ge=0)
    degraded: int = Field(default=0, ge=0)
    unavailable: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    timeouts: int = Field(default=0, ge=0)
    fallbacks: int = Field(default=0, ge=0)
    mock_responses: int = Field(default=0, ge=0)
    event_publication_errors: int = Field(default=0, ge=0)
    by_task: dict[str, LatencySummary] = Field(default_factory=dict)
    by_model: dict[str, LatencySummary] = Field(default_factory=dict)
    last_error_code: str | None = None
    last_error_at: datetime | None = None
    advisory_only: Literal[True] = True
    authorization_effect: Literal["none"] = ADVISORY_EFFECT


class InferenceEvent(BaseModel):
    """Bounded inference event for an external observability sink."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: UUID = Field(default_factory=uuid4)
    occurred_at: datetime = Field(default_factory=utc_now)
    kind: InferenceEventKind
    request_id: UUID | None = None
    correlation_id: UUID | None = None
    organization_id: UUID | None = None
    model_id: str
    model_version: str
    task: InferenceTask | None = None
    origin: PredictionOrigin | None = None
    status: InferenceStatus | None = None
    latency_ms: float | None = Field(default=None, ge=0.0)
    reason_code: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=512)
    artifact_hash: str | None = Field(default=None, pattern=HASH_PATTERN)
    advisory_only: Literal[True] = True
    authorization_evaluated: Literal[False] = False
    authorization_effect: Literal["none"] = ADVISORY_EFFECT
    decision_authority: Literal["external_security_gateway"] = DECISION_AUTHORITY


class EventSink(Protocol):
    """Port for bounded event publication."""

    def publish(self, event: InferenceEvent) -> None:  # pragma: no cover - protocol
        ...


class NullEventSink:
    """Drop events when no observability sink is configured."""

    def publish(self, event: InferenceEvent) -> None:
        return None


class InMemoryEventSink:
    """Thread-safe bounded sink for tests and local diagnostics."""

    def __init__(self, *, max_events: int = 512) -> None:
        if max_events < 1:
            raise ValueError("max_events must be positive")
        self.max_events = max_events
        self._events: deque[InferenceEvent] = deque(maxlen=max_events)
        self._lock = threading.Lock()

    def publish(self, event: InferenceEvent) -> None:
        with self._lock:
            self._events.append(event)

    def events(self) -> tuple[InferenceEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def latest(self) -> InferenceEvent | None:
        with self._lock:
            return self._events[-1] if self._events else None

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class _LatencyRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    recorded_at: datetime
    model_key: str
    task: InferenceTask
    latency_ms: float = Field(ge=0.0)
    outcome: str


class LatencyMonitor:
    """Bounded process-local latency and outcome monitor."""

    def __init__(self, *, max_records: int = 4_096) -> None:
        if max_records < 1:
            raise ValueError("max_records must be positive")
        self.max_records = max_records
        self._records: deque[_LatencyRecord] = deque(maxlen=max_records)
        self._lock = threading.Lock()

    def record(
        self,
        *,
        model_key: str,
        task: InferenceTask,
        latency_ms: float,
        outcome: str,
    ) -> None:
        with self._lock:
            self._records.append(
                _LatencyRecord(
                    recorded_at=utc_now(),
                    model_key=model_key,
                    task=task,
                    latency_ms=max(0.0, float(latency_ms)),
                    outcome=outcome,
                )
            )

    def summary(
        self,
        *,
        task: InferenceTask | None = None,
        model_key: str | None = None,
    ) -> LatencySummary:
        with self._lock:
            records = tuple(self._records)
        selected = [
            item
            for item in records
            if (task is None or item.task is task)
            and (model_key is None or item.model_key == model_key)
        ]
        if not selected:
            return LatencySummary()
        latencies = sorted(item.latency_ms for item in selected)
        return LatencySummary(
            count=len(selected),
            errors=sum(
                1
                for item in selected
                if item.outcome in {"error", "timeout", "unavailable"}
            ),
            timeouts=sum(1 for item in selected if item.outcome == "timeout"),
            unavailable=sum(
                1 for item in selected if item.outcome == "unavailable"
            ),
            mean_ms=sum(latencies) / len(latencies),
            p50_ms=_percentile(latencies, 50),
            p95_ms=_percentile(latencies, 95),
            max_ms=latencies[-1],
        )

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


def _percentile(ordered: Sequence[float], percentile: float) -> float:
    if not ordered:
        return 0.0
    index = round((percentile / 100.0) * (len(ordered) - 1))
    return ordered[max(0, min(len(ordered) - 1, index))]


@dataclass(frozen=True)
class AdapterOutput:
    """Adapter-neutral prediction payload before result assembly."""

    items: tuple[BaseModel, ...]
    uncertainty: UncertaintyReport
    label: str | None = None
    risk_score: float | None = None
    confidence: float = 0.0
    probabilities: dict[str, float] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)


class ModelAdapter(Protocol):
    """Port implemented by every artifact or component adapter."""

    adapter_id: str
    task: InferenceTask

    def supports(self, entry: ModelRegistryEntry) -> bool:  # pragma: no cover
        ...

    def load(
        self, entry: ModelRegistryEntry, path: Path, *, device: str
    ) -> Any:  # pragma: no cover - protocol
        ...

    def predict(
        self, handle: Any, request: InferenceRequest
    ) -> AdapterOutput:  # pragma: no cover - protocol
        ...

    def unload(self, handle: Any) -> None:  # pragma: no cover - protocol
        ...


class BaseModelAdapter:
    """Convenience base with conservative format and identity checks."""

    adapter_id = "base"
    task = InferenceTask.INPUT_CLASSIFICATION
    artifact_format: ArtifactFormat | None = None

    def supports(self, entry: ModelRegistryEntry) -> bool:
        if entry.task is not self.task:
            return False
        if entry.adapter_id not in (None, self.adapter_id):
            return False
        return not (
            self.artifact_format is not None
            and entry.artifact_format is not self.artifact_format
        )

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        raise AdapterUnavailable(
            f"{self.adapter_id} does not implement artifact loading"
        )

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        raise AdapterUnavailable(f"{self.adapter_id} does not implement prediction")

    def unload(self, handle: Any) -> None:
        return None


_TOKEN_PATTERN = re.compile(r"[a-z0-9']+")
_RISK_HINTS: tuple[tuple[tuple[str, ...], float], ...] = (
    (("benign", "normal", "safe", "allow", "low"), 0.05),
    (("suspicious", "unknown", "medium", "review"), 0.50),
    (("malicious", "attack", "deny", "high", "critical", "violation"), 0.90),
)


def _tokens(text: str) -> list[str]:
    return _TOKEN_PATTERN.findall(text.casefold())


def _softmax(scores: Sequence[float]) -> list[float]:
    if not scores:
        return []
    highest = max(scores)
    exponentials = [math.exp(value - highest) for value in scores]
    total = sum(exponentials)
    if total <= 0.0 or not math.isfinite(total):
        return [1.0 / len(scores)] * len(scores)
    return [value / total for value in exponentials]


def _label_risk(label: str) -> float:
    normalized = label.casefold().replace("-", "_").replace(" ", "_")
    for tokens, risk in _RISK_HINTS:
        if any(token in normalized for token in tokens):
            return risk
    return 0.50


def _risk_from_probabilities(
    probabilities: dict[str, float],
    risk_scores: dict[str, float] | None = None,
) -> float:
    if not probabilities:
        return 0.50
    total = sum(probabilities.values())
    if total <= 0.0:
        return 0.50
    if risk_scores:
        value = sum(
            probability * risk_scores.get(label, 0.50)
            for label, probability in probabilities.items()
        )
    else:
        value = sum(
            probability * _label_risk(label)
            for label, probability in probabilities.items()
        )
    return _clip(value / total)


def _summary_from_items(
    items: Sequence[BaseModel],
) -> tuple[str | None, float | None, float, dict[str, float]]:
    """Select the highest-risk item as the batch-level summary."""
    best: BaseModel | None = None
    best_risk = -1.0
    for item in items:
        risk = getattr(item, "risk_score", None)
        if risk is None:
            risk = getattr(item, "anomaly_score", None)
        if risk is None:
            continue
        if float(risk) > best_risk:
            best = item
            best_risk = float(risk)
    if best is None:
        return None, None, 0.0, {}
    label = getattr(best, "label", None)
    confidence = float(getattr(best, "confidence", 0.0))
    probabilities = dict(getattr(best, "probabilities", {}) or {})
    return (
        None if label is None else str(label),
        _clip(best_risk),
        _clip(confidence),
        probabilities,
    )


class LinearTextAdapter(BaseModelAdapter):
    """Dependency-free linear text classifier over a JSON artifact."""

    adapter_id = "linear-text"
    task = InferenceTask.INPUT_CLASSIFICATION
    artifact_format = ArtifactFormat.LINEAR_TEXT_JSON

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        if device != "cpu":
            raise AdapterUnavailable("the linear text adapter is CPU-only")
        if not path.is_file():
            raise AdapterUnavailable("linear text artifact must be a JSON file")
        import json

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            artifact = LinearTextArtifact.model_validate(payload)
        except Exception as exc:
            raise AdapterUnavailable(f"invalid linear text artifact: {exc}") from exc
        computed = artifact.compute_hash()
        if not artifact.artifact_hash or artifact.artifact_hash != computed:
            raise ArtifactIntegrityError(
                "linear text artifact hash does not match its parameters"
            )
        if artifact.model_id != entry.model_id:
            raise ArtifactIntegrityError("artifact model_id does not match the entry")
        if artifact.model_version != entry.model_version:
            raise ArtifactIntegrityError(
                "artifact model_version does not match the entry"
            )
        if artifact.artifact_hash != entry.artifact_hash:
            raise ArtifactIntegrityError(
                "artifact hash does not match the approved registry entry"
            )
        return artifact

    def _vectorize(
        self, text: str, artifact: LinearTextArtifact
    ) -> tuple[list[float], int]:
        width = len(artifact.vocabulary)
        counts: dict[int, float] = {}
        matched = 0
        tokens = _tokens(text)
        for token in tokens:
            index = artifact.vocabulary.get(token)
            if index is None:
                continue
            counts[index] = counts.get(index, 0.0) + 1.0
            matched += 1
        vector = [0.0] * width
        total = sum(counts.values())
        if total > 0.0:
            for index, count in counts.items():
                value = count / total
                if artifact.idf is not None:
                    value *= artifact.idf[index]
                vector[index] = value
        norm = math.sqrt(sum(value * value for value in vector))
        if norm > 0.0:
            vector = [value / norm for value in vector]
        return vector, matched

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        if not isinstance(request, InputClassificationRequest):
            raise AdapterUnavailable(
                "the linear text adapter only supports input classification"
            )
        artifact = cast(LinearTextArtifact, handle)
        items: list[ClassificationItem] = []
        matched_total = 0
        for index, text in enumerate(request.texts):
            vector, matched = self._vectorize(text, artifact)
            matched_total += matched
            scores = [
                sum(weight * value for weight, value in zip(row, vector, strict=True))
                + bias
                for row, bias in zip(
                    artifact.weights, artifact.bias, strict=True
                )
            ]
            scaled = [score / artifact.calibration_temperature for score in scores]
            probabilities_list = _softmax(scaled)
            probabilities = {
                label: float(probability)
                for label, probability in zip(
                    artifact.labels, probabilities_list, strict=True
                )
            }
            label = max(probabilities, key=probabilities.get)
            risk = _risk_from_probabilities(probabilities, artifact.risk_scores)
            uncertainty = uncertainty_from_probabilities(
                probabilities,
                method="linear_entropy_margin",
                coverage=1.0 if matched > 0 else 0.5,
                reasons=() if matched > 0 else ("no_vocabulary_match",),
            )
            items.append(
                ClassificationItem(
                    input_index=index,
                    label=label,
                    risk_score=risk,
                    confidence=float(probabilities[label]),
                    probabilities=probabilities,
                    uncertainty=uncertainty,
                )
            )
        label, risk, confidence, probabilities = _summary_from_items(items)
        return AdapterOutput(
            items=tuple(items),
            uncertainty=(
                items[0].uncertainty
                if len(items) == 1
                else uncertainty_report(
                    max(item.uncertainty.score for item in items),
                    method="batch_max_uncertainty",
                    coverage=1.0,
                    reasons=("batch_summary",),
                )
            ),
            label=label,
            risk_score=risk,
            confidence=confidence,
            probabilities=probabilities,
            details={
                "input_count": len(items),
                "matched_tokens": matched_total,
                "vocabulary_size": len(artifact.vocabulary),
                "calibration_temperature": artifact.calibration_temperature,
                "risk_score_source": (
                    "artifact_risk_scores"
                    if artifact.risk_scores
                    else "label_heuristic"
                ),
                "summary": "highest_risk_item",
            },
        )


class BaselineSkopsAdapter(BaseModelAdapter):
    """Verified scikit-learn baseline loaded through the existing skops policy."""

    adapter_id = "baseline-skops"
    task = InferenceTask.INPUT_CLASSIFICATION
    artifact_format = ArtifactFormat.SKOPS_JSON

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        if device != "cpu":
            raise AdapterUnavailable("the baseline skops adapter is CPU-only")
        from ml_engine.models.baseline.serialization import load_model_artifact

        loaded = load_model_artifact(path)
        manifest = loaded.manifest
        if manifest.model_id != entry.model_id:
            raise ArtifactIntegrityError("artifact model_id does not match the entry")
        if manifest.model_version != entry.model_version:
            raise ArtifactIntegrityError(
                "artifact model_version does not match the entry"
            )
        if loaded.artifact_hash != entry.artifact_hash:
            raise ArtifactIntegrityError(
                "artifact hash does not match the approved registry entry"
            )
        return loaded

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        if not isinstance(request, InputClassificationRequest):
            raise AdapterUnavailable(
                "the baseline adapter only supports input classification"
            )
        from ml_engine.training.schema import (
            FeatureVector,
            ProcessedRecord,
            SecurityCategory,
        )

        loaded = handle
        records = [
            ProcessedRecord(
                record_id=f"inference-{index}",
                text=text,
                label=SecurityCategory.UNKNOWN,
                group_id="inference",
                source_id="inference",
                split="test",
                content_hash=sha256_bytes(text.encode("utf-8")),
                token_count=len(_tokens(text)),
                features=FeatureVector(),
            )
            for index, text in enumerate(request.texts)
        ]
        matrix = loaded.predictor.predict_proba(records)
        classes = tuple(str(item) for item in loaded.manifest.classes)
        items: list[ClassificationItem] = []
        for index, row in enumerate(matrix):
            probabilities = {
                label: float(value)
                for label, value in zip(classes, row, strict=True)
            }
            label = max(probabilities, key=probabilities.get)
            risk = _risk_from_probabilities(probabilities)
            uncertainty = uncertainty_from_probabilities(
                probabilities,
                method="skops_entropy_margin",
            )
            items.append(
                ClassificationItem(
                    input_index=index,
                    label=label,
                    risk_score=risk,
                    confidence=float(probabilities[label]),
                    probabilities=probabilities,
                    uncertainty=uncertainty,
                )
            )
        label, risk, confidence, probabilities = _summary_from_items(items)
        return AdapterOutput(
            items=tuple(items),
            uncertainty=(
                items[0].uncertainty
                if len(items) == 1
                else uncertainty_report(
                    max(item.uncertainty.score for item in items),
                    method="batch_max_uncertainty",
                    coverage=1.0,
                    reasons=("batch_summary",),
                )
            ),
            label=label,
            risk_score=risk,
            confidence=confidence,
            probabilities=probabilities,
            details={
                "input_count": len(items),
                "family": loaded.manifest.family.value,
                "feature_set": loaded.manifest.feature_set.value,
                "score_kind": loaded.manifest.score_kind,
                "summary": "highest_risk_item",
            },
        )


class TransformerTextAdapter(BaseModelAdapter):
    """Verified transformer artifact with calibrated, uncertainty-aware output."""

    adapter_id = "transformer-text"
    task = InferenceTask.INPUT_CLASSIFICATION
    artifact_format = ArtifactFormat.SAFETENSORS_JSON

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        try:
            from ml_engine.models.transformer.runtime import TransformerPredictor
        except Exception as exc:
            raise AdapterUnavailable(
                f"transformer runtime is unavailable: {exc}"
            ) from exc
        try:
            predictor = TransformerPredictor.from_artifact(
                path,
                device=device,
                mc_samples=4,
                max_batch_size=entry.limits.max_batch_size,
            )
        except Exception as exc:
            raise AdapterUnavailable(
                f"transformer artifact cannot be loaded: {exc}"
            ) from exc
        if predictor.model_id != entry.model_id:
            raise ArtifactIntegrityError("artifact model_id does not match the entry")
        if predictor.model_version != entry.model_version:
            raise ArtifactIntegrityError(
                "artifact model_version does not match the entry"
            )
        if predictor.loaded.artifact_hash != entry.artifact_hash:
            raise ArtifactIntegrityError(
                "artifact hash does not match the approved registry entry"
            )
        return predictor

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        if not isinstance(request, InputClassificationRequest):
            raise AdapterUnavailable(
                "the transformer adapter only supports input classification"
            )
        predictor = handle
        predictions = predictor.predict_batch(list(request.texts))
        items: list[ClassificationItem] = []
        for index, prediction in enumerate(predictions):
            probabilities = {
                label: float(value)
                for label, value in prediction.probabilities.items()
            }
            risk = _risk_from_probabilities(probabilities)
            uncertainty = uncertainty_from_probabilities(
                probabilities,
                method="transformer_entropy_margin",
                coverage=1.0,
            )
            items.append(
                ClassificationItem(
                    input_index=index,
                    label=prediction.label,
                    risk_score=risk,
                    confidence=float(prediction.confidence),
                    probabilities=probabilities,
                    uncertainty=uncertainty,
                )
            )
        label, risk, confidence, probabilities = _summary_from_items(items)
        return AdapterOutput(
            items=tuple(items),
            uncertainty=(
                items[0].uncertainty
                if len(items) == 1
                else uncertainty_report(
                    max(item.uncertainty.score for item in items),
                    method="batch_max_uncertainty",
                    coverage=1.0,
                    reasons=("batch_summary",),
                )
            ),
            label=label,
            risk_score=risk,
            confidence=confidence,
            probabilities=probabilities,
            details={
                "input_count": len(items),
                "device": predictor.loaded.device,
                "base_model_id": predictor.loaded.manifest.base_model_id,
                "summary": "highest_risk_item",
            },
        )


class GraphArtifactAdapter(BaseModelAdapter):
    """Verified graph model adapter over a synthetic SecurityGraph."""

    adapter_id = "graph-artifact"
    task = InferenceTask.GRAPH_RISK
    artifact_format = ArtifactFormat.TORCH_STATE_DICT

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        try:
            from ml_engine.graph_intelligence.gnn_model import GraphModelPredictor
        except Exception as exc:
            raise AdapterUnavailable(
                f"graph runtime is unavailable: {exc}"
            ) from exc
        try:
            return GraphModelPredictor.from_artifact(
                path, expected_artifact_hash=entry.artifact_hash
            )
        except Exception as exc:
            raise AdapterUnavailable(
                f"graph artifact cannot be loaded: {exc}"
            ) from exc

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        if not isinstance(request, GraphRiskAssessmentRequest):
            raise AdapterUnavailable(
                "the graph adapter only supports graph risk assessment"
            )
        try:
            from ml_engine.graph_intelligence.gnn_model import CLASS_ORDER
            from ml_engine.graph_intelligence.graph_builder import SecurityGraph
        except Exception as exc:
            raise AdapterUnavailable(
                f"graph contracts are unavailable: {exc}"
            ) from exc
        payload = {
            "organization_id": request.graph_organization_id,
            "snapshot_id": request.snapshot_id,
            "cutoff": request.cutoff,
            "nodes": {
                node.node_id: node.model_dump(mode="json")
                for node in request.nodes
            },
            "edges": {
                edge.edge_id: edge.model_dump(mode="json")
                for edge in request.edges
            },
            "metadata": request.graph_metadata,
            "synthetic": True,
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
        }
        graph = SecurityGraph.model_validate(payload)
        prediction = handle.predict(graph)
        items: list[GraphNodeRiskItem] = []
        for index, node_id in enumerate(prediction.node_ids):
            probabilities = {
                label: float(value)
                for label, value in zip(
                    CLASS_ORDER, prediction.probabilities[index], strict=True
                )
            }
            uncertainty = uncertainty_from_probabilities(
                probabilities,
                method="graph_entropy_margin",
            )
            items.append(
                GraphNodeRiskItem(
                    node_id=node_id,
                    label=prediction.labels[index],
                    risk_score=float(prediction.risk_scores[index]),
                    confidence=float(prediction.confidence[index]),
                    probabilities=probabilities,
                    uncertainty=uncertainty,
                )
            )
        label, risk, confidence, probabilities = _summary_from_items(items)
        return AdapterOutput(
            items=tuple(items),
            uncertainty=(
                items[0].uncertainty
                if len(items) == 1
                else uncertainty_report(
                    max(item.uncertainty.score for item in items),
                    method="batch_max_uncertainty",
                    coverage=1.0,
                    reasons=("batch_summary",),
                )
            ),
            label=label,
            risk_score=risk,
            confidence=confidence,
            probabilities=probabilities,
            details={
                "node_count": len(request.nodes),
                "edge_count": len(request.edges),
                "snapshot_id": request.snapshot_id,
                "summary": "highest_risk_node",
            },
        )


class FunctionTaskAdapter(BaseModelAdapter):
    """Opt-in adapter for an approved in-process component."""

    def __init__(
        self,
        *,
        adapter_id: str,
        task: InferenceTask,
        predictor: Callable[[Any, InferenceRequest], AdapterOutput],
        loader: Callable[[ModelRegistryEntry, Path, str], Any] | None = None,
    ) -> None:
        if not adapter_id or len(adapter_id) > 96:
            raise ValueError("adapter_id must be 1-96 characters")
        self.adapter_id = adapter_id
        self.task = task
        self.artifact_format = ArtifactFormat.COMPONENT
        self._predictor = predictor
        self._loader = loader

    def supports(self, entry: ModelRegistryEntry) -> bool:
        return entry.task is self.task and entry.adapter_id == self.adapter_id

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        if self._loader is None:
            return None
        return self._loader(entry, path, device)

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        output = self._predictor(handle, request)
        if not isinstance(output, AdapterOutput):
            raise InferenceServiceError(
                "component adapter must return an AdapterOutput"
            )
        return output


class MockTaskAdapter:
    """Deterministic, clearly labelled placeholder for disabled models."""

    adapter_id = "mock"

    def __init__(
        self, task: InferenceTask, *, labels: Sequence[str] | None = None
    ) -> None:
        self.task = task
        self.labels = tuple(labels or ("benign", "suspicious", "malicious"))

    def supports(self, entry: ModelRegistryEntry) -> bool:
        return entry.task is self.task and entry.adapter_id == self.adapter_id

    def load(self, entry: ModelRegistryEntry, path: Path, *, device: str) -> Any:
        return None

    def unload(self, handle: Any) -> None:
        return None

    def _seed(self, request: InferenceRequest) -> int:
        payload = request.model_dump(mode="json", exclude={"request_id"})
        return int(sha256_bytes(canonical_json(payload))[7:15], 16)

    def predict(self, handle: Any, request: InferenceRequest) -> AdapterOutput:
        seed = self._seed(request)
        label = self.labels[seed % len(self.labels)]
        risk = round((seed % 1_001) / 1_000.0, 6)
        probabilities = {
            item: (0.6 if item == label else 0.4 / max(1, len(self.labels) - 1))
            for item in self.labels
        }
        uncertainty = uncertainty_report(
            0.75,
            method="mock",
            coverage=0.0,
            reasons=("mock_response", "not_a_model_prediction"),
            interpretation=(
                "This is a deterministic mock response, not a genuine model "
                "prediction, and must not be used as evidence."
            ),
        )
        items = self._items(request, label=label, risk=risk)
        return AdapterOutput(
            items=items,
            uncertainty=uncertainty,
            label=label,
            risk_score=risk,
            confidence=0.25,
            probabilities=probabilities,
            details={
                "mock": True,
                "seed": seed,
                "reason": "mock inference is explicitly enabled",
            },
        )

    def _items(
        self, request: InferenceRequest, *, label: str, risk: float
    ) -> tuple[BaseModel, ...]:
        if isinstance(request, InputClassificationRequest):
            return tuple(
                ClassificationItem(
                    input_index=index,
                    label=label,
                    risk_score=risk,
                    confidence=0.25,
                    probabilities={
                        item: (
                            0.6
                            if item == label
                            else 0.4 / max(1, len(self.labels) - 1)
                        )
                        for item in self.labels
                    },
                    uncertainty=uncertainty_report(0.75, method="mock"),
                )
                for index, _ in enumerate(request.texts)
            )
        if isinstance(request, HybridSecurityAssessmentRequest):
            total = sum(item.weight for item in request.signals) or 1.0
            return tuple(
                HybridSignalAssessmentItem(
                    detector_id=signal.detector_id,
                    status="mock",
                    label=signal.label or label,
                    risk=signal.risk if signal.risk is not None else risk,
                    confidence=signal.confidence,
                    effective_weight=signal.weight / total,
                    contribution=(
                        (signal.risk if signal.risk is not None else risk)
                        * signal.weight
                        / total
                    ),
                    reasons=("mock_response",),
                )
                for signal in request.signals
            )
        if isinstance(request, BehavioralAnomalyAssessmentRequest):
            return tuple(
                BehaviorAnomalyItem(
                    entity_id=event.entity_id,
                    label=label,
                    anomaly_score=risk,
                    confidence=0.25,
                    top_features=tuple(sorted(event.features)[:5]),
                    uncertainty=uncertainty_report(0.75, method="mock"),
                )
                for event in request.events
            )
        if isinstance(request, GraphRiskAssessmentRequest):
            return tuple(
                GraphNodeRiskItem(
                    node_id=node.node_id,
                    label=label,
                    risk_score=risk,
                    confidence=0.25,
                    probabilities={item: 1.0 / len(self.labels) for item in self.labels},
                    uncertainty=uncertainty_report(0.75, method="mock"),
                )
                for node in request.nodes
            )
        if isinstance(request, DriftAssessmentRequest):
            return tuple(
                DriftFeatureItem(
                    feature=name,
                    drift=False,
                    statistic=0.0,
                    threshold=None,
                    p_value=None,
                    reference_mean=sum(values) / len(values),
                    current_mean=sum(request.current[name]) / len(request.current[name]),
                    mean_delta=(
                        sum(request.current[name]) / len(request.current[name])
                        - sum(values) / len(values)
                    ),
                )
                for name, values in request.reference.items()
            )
        if isinstance(request, ExplainableAIRequest):
            total = sum(abs(item.contribution) for item in request.evidence) or 1.0
            return tuple(
                ExplanationEvidenceItem(
                    evidence_id=item.evidence_id,
                    label=item.label,
                    contribution=item.contribution,
                    share=abs(item.contribution) / total,
                    direction=(
                        "increases"
                        if item.contribution > 0
                        else "decreases"
                        if item.contribution < 0
                        else "neutral"
                    ),
                    rank=index + 1,
                    available=item.available,
                )
                for index, item in enumerate(
                    sorted(
                        request.evidence,
                        key=lambda row: abs(row.contribution),
                        reverse=True,
                    )
                )
            )
        if isinstance(request, CollaborativeSecurityAssessmentRequest):
            return (
                CollaborativeAgentItem(
                    agent_id="mock-agent",
                    role="mock",
                    label=label,
                    risk_score=risk,
                    confidence=0.25,
                    status="mock",
                    weight=1.0,
                ),
            )
        return ()


def _cuda_available() -> bool:
    try:
        import torch
    except Exception:  # noqa: BLE001 - optional dependency boundary
        return False
    try:
        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001 - device probe must not raise
        return False


def _mps_available() -> bool:
    try:
        import torch
    except Exception:  # noqa: BLE001 - optional dependency boundary
        return False
    try:
        return bool(torch.backends.mps.is_available())
    except Exception:  # noqa: BLE001 - device probe must not raise
        return False


def available_memory_mb() -> float | None:
    """Return available physical memory without requiring psutil."""
    try:
        import psutil
    except Exception:  # noqa: BLE001 - optional dependency boundary
        return None
    try:
        return float(psutil.virtual_memory().available) / (1024.0 * 1024.0)
    except Exception:  # noqa: BLE001 - memory probe must not raise
        return None


def resolve_device(preference: str, supported: Sequence[str]) -> str:
    """Resolve ``auto`` and reject a device the artifact does not support."""
    supported_tuple = tuple(supported) or ("cpu",)
    if preference == "auto":
        if "cuda" in supported_tuple and _cuda_available():
            return "cuda"
        if "mps" in supported_tuple and _mps_available():
            return "mps"
        if "cpu" in supported_tuple:
            return "cpu"
        raise AdapterUnavailable(
            f"no supported device is available from {supported_tuple}"
        )
    if preference not in supported_tuple:
        raise AdapterUnavailable(
            f"device {preference!r} is not supported; expected {supported_tuple}"
        )
    if preference == "cuda" and not _cuda_available():
        raise AdapterUnavailable("CUDA was requested but is not available")
    if preference == "mps" and not _mps_available():
        raise AdapterUnavailable("MPS was requested but is not available")
    return preference


def _sanitize_reason(value: object) -> str:
    text = " ".join(str(value).split())
    return text[:512] if text else "inference failed"


def _classify_error(error: Exception) -> tuple[str, str]:
    if isinstance(error, InferenceServiceError):
        return error.code, _sanitize_reason(error)
    if isinstance(error, ModelNotApproved):
        return ERROR_MODEL_NOT_APPROVED, _sanitize_reason(error)
    if isinstance(error, ModelNotFound):
        return ERROR_MODEL_NOT_FOUND, _sanitize_reason(error)
    if isinstance(error, ArtifactPathError):
        return ERROR_ARTIFACT_INTEGRITY, _sanitize_reason(error)
    if isinstance(error, ArtifactIntegrityError):
        return ERROR_ARTIFACT_INTEGRITY, _sanitize_reason(error)
    if isinstance(error, ModelRegistryError):
        return ERROR_INFERENCE_FAILED, _sanitize_reason(error)
    if isinstance(error, TimeoutError):
        return ERROR_TIMEOUT, "the inference call exceeded its deadline"
    return ERROR_INFERENCE_FAILED, _sanitize_reason(
        f"{type(error).__name__}: {error}"
    )


@dataclass(frozen=True)
class LoadedModel:
    """One verified artifact or component held in the process."""

    entry: ModelRegistryEntry
    adapter: ModelAdapter
    handle: Any
    device: str
    loaded_at: datetime
    cache_key: str


class ApprovedModelLoader:
    """Load only approved, hash-verified artifacts and bound their resources."""

    def __init__(
        self,
        registry: ModelRegistry,
        adapters: Sequence[ModelAdapter] = (),
        *,
        default_device: str = "auto",
        max_loaded_models: int = 8,
        memory_limit_mb: float | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if max_loaded_models < 1:
            raise ValueError("max_loaded_models must be positive")
        if memory_limit_mb is not None and memory_limit_mb <= 0.0:
            raise ValueError("memory_limit_mb must be positive when set")
        self.registry = registry
        self.default_device = default_device
        self.max_loaded_models = max_loaded_models
        self.memory_limit_mb = memory_limit_mb
        self._clock = clock
        self._adapters: dict[str, ModelAdapter] = {}
        self._loaded: dict[str, LoadedModel] = {}
        self._lock = threading.RLock()
        for adapter in adapters:
            self.register_adapter(adapter)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise InferenceServiceError("loader clock must return an aware datetime")
        return value.astimezone(UTC)

    def register_adapter(
        self, adapter: ModelAdapter, *, replace: bool = False
    ) -> None:
        with self._lock:
            if adapter.adapter_id in self._adapters and not replace:
                raise InferenceServiceError(
                    f"adapter {adapter.adapter_id!r} is already registered"
                )
            self._adapters[adapter.adapter_id] = adapter

    def _select_adapter(self, entry: ModelRegistryEntry) -> ModelAdapter:
        with self._lock:
            adapters = tuple(self._adapters.values())
        if entry.adapter_id is not None:
            adapter = self._adapters.get(entry.adapter_id)
            if adapter is None:
                raise AdapterUnavailable(
                    f"adapter {entry.adapter_id!r} is not registered"
                )
            if not adapter.supports(entry):
                raise AdapterUnavailable(
                    f"adapter {entry.adapter_id!r} does not support this artifact"
                )
            return adapter
        for adapter in adapters:
            if adapter.supports(entry):
                return adapter
        raise AdapterUnavailable(
            f"no adapter supports {entry.artifact_format.value} for task "
            f"{entry.task.value}"
        )

    @staticmethod
    def cache_key(entry: ModelRegistryEntry, device: str) -> str:
        return (
            f"{entry.model_id}@{entry.model_version}#{entry.artifact_hash}"
            f"@{device}"
        )

    def _estimated_memory_mb(self, entry: ModelRegistryEntry) -> float:
        return float(entry.limits.estimated_memory_mb or 64.0)

    def _memory_guard(self, entry: ModelRegistryEntry) -> None:
        estimated = self._estimated_memory_mb(entry)
        current = sum(
            self._estimated_memory_mb(item.entry)
            for item in self._loaded.values()
        )
        if (
            self.memory_limit_mb is not None
            and current + estimated > self.memory_limit_mb
        ):
            raise ResourceLimitExceeded(
                "the model would exceed the configured inference memory budget"
            )
        available = available_memory_mb()
        if available is not None and estimated > available * 0.8:
            raise ResourceLimitExceeded(
                "the model estimate exceeds 80% of currently available memory"
            )

    def get_or_load(
        self, entry: ModelRegistryEntry, preference: str = "auto"
    ) -> tuple[LoadedModel, bool]:
        """Return a cached model or load it once under the loader lock."""
        with self._lock:
            entry.require_loadable(now=self._now())
            adapter = self._select_adapter(entry)
            device = resolve_device(preference, entry.supported_devices)
            key = self.cache_key(entry, device)
            cached = self._loaded.get(key)
            if cached is not None:
                return cached, False
            if len(self._loaded) >= self.max_loaded_models:
                raise ResourceLimitExceeded(
                    "the maximum number of loaded models is already reached"
                )
            self._memory_guard(entry)
            verification = self.registry.verify_entry(entry)
            verification.require_ok()
            path = self.registry.artifact_path(entry)
            handle = adapter.load(entry, path, device=device)
            loaded = LoadedModel(
                entry=entry,
                adapter=adapter,
                handle=handle,
                device=device,
                loaded_at=self._now(),
                cache_key=key,
            )
            self._loaded[key] = loaded
            return loaded, True

    def is_loaded(self, entry: ModelRegistryEntry) -> bool:
        with self._lock:
            return any(
                item.entry.model_id == entry.model_id
                and item.entry.model_version == entry.model_version
                and item.entry.artifact_hash == entry.artifact_hash
                for item in self._loaded.values()
            )

    def loaded_models(self) -> tuple[LoadedModel, ...]:
        with self._lock:
            return tuple(
                sorted(self._loaded.values(), key=lambda item: item.cache_key)
            )

    def unload(self, model_id: str, model_version: str | None = None) -> int:
        with self._lock:
            keys = [
                key
                for key, item in self._loaded.items()
                if item.entry.model_id == model_id
                and (
                    model_version is None
                    or item.entry.model_version == model_version
                )
            ]
            for key in keys:
                loaded = self._loaded.pop(key)
                try:
                    loaded.adapter.unload(loaded.handle)
                except Exception:  # noqa: BLE001, S112 - best-effort unload
                    continue
            return len(keys)

    def unload_all(self) -> int:
        with self._lock:
            keys = list(self._loaded)
        for key in keys:
            with self._lock:
                loaded = self._loaded.pop(key, None)
            if loaded is not None:
                try:
                    loaded.adapter.unload(loaded.handle)
                except Exception:  # noqa: BLE001, S112 - best-effort unload
                    continue
        return len(keys)


class InferenceService:
    """Approved-model inference with explicit fallback and unavailable states."""

    def __init__(
        self,
        registry: ModelRegistry,
        *,
        adapters: Sequence[ModelAdapter] | None = None,
        default_device: str = "auto",
        allow_mock: bool = False,
        event_sink: EventSink | None = None,
        clock: Callable[[], datetime] = utc_now,
        max_loaded_models: int = 8,
        max_batch_size: int = 64,
        max_input_bytes: int = 1_000_000,
        default_timeout_seconds: float = 10.0,
        memory_limit_mb: float | None = None,
        max_workers: int = 4,
        latency_records: int = 4_096,
    ) -> None:
        if default_device not in {item.value for item in DevicePreference}:
            raise ValueError("default_device must be auto, cpu, cuda or mps")
        if max_batch_size < 1:
            raise ValueError("max_batch_size must be positive")
        if max_input_bytes < 1:
            raise ValueError("max_input_bytes must be positive")
        if default_timeout_seconds <= 0.0:
            raise ValueError("default_timeout_seconds must be positive")
        self.registry = registry
        self.default_device = default_device
        self.allow_mock = allow_mock
        self.max_batch_size = max_batch_size
        self.max_input_bytes = max_input_bytes
        self.default_timeout_seconds = default_timeout_seconds
        self._clock = clock
        self._started_at = self._now()
        self._started_monotonic = time.monotonic()
        self._lock = threading.RLock()
        self._event_sink = event_sink or NullEventSink()
        self._event_errors = 0
        self._counters: dict[str, int] = {
            "completed": 0,
            "degraded": 0,
            "unavailable": 0,
            "failed": 0,
            "timeouts": 0,
            "fallbacks": 0,
            "mock_responses": 0,
        }
        self._seen_models: set[str] = set()
        self._last_error_code: str | None = None
        self._last_error_at: datetime | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="sentinel-inference",
        )
        default_adapters: list[ModelAdapter] = [
            LinearTextAdapter(),
            BaselineSkopsAdapter(),
            TransformerTextAdapter(),
            GraphArtifactAdapter(),
        ]
        if adapters is not None:
            default_adapters.extend(adapters)
        self.loader = ApprovedModelLoader(
            registry,
            default_adapters,
            default_device=default_device,
            max_loaded_models=max_loaded_models,
            memory_limit_mb=memory_limit_mb,
            clock=clock,
        )
        self.latency = LatencyMonitor(max_records=latency_records)
        self._mocks: dict[InferenceTask, MockTaskAdapter] = {
            task: MockTaskAdapter(task) for task in InferenceTask
        } if allow_mock else {}

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise InferenceServiceError(
                "service clock must return an aware datetime"
            )
        return value.astimezone(UTC)

    @classmethod
    def from_registry_file(
        cls,
        registry_path: str | Path,
        artifact_root: str | Path,
        *,
        allow_restricted_formats: bool = False,
        **kwargs: Any,
    ) -> InferenceService:
        registry = ModelRegistry(
            registry_path,
            artifact_root,
            allow_restricted_formats=allow_restricted_formats,
        )
        return cls(registry, **kwargs)

    def enable_mock(
        self, task: InferenceTask, *, labels: Sequence[str] | None = None
    ) -> None:
        """Enable a deterministic mock for one task; it is never a model."""
        with self._lock:
            self._mocks[task] = MockTaskAdapter(task, labels=labels)

    def register_component(
        self,
        *,
        model_id: str,
        model_version: str,
        task: InferenceTask,
        adapter_id: str,
        predictor: Callable[[Any, InferenceRequest], AdapterOutput],
        metadata: ModelMetadata | None = None,
        approval: ModelApproval | None = None,
        limits: ModelLimits | None = None,
        supported_devices: Sequence[str] = ("cpu",),
        provenance: ModelProvenance | None = None,
        notes: str = "",
    ) -> RegistrationResult:
        """Register an approved in-process component with no remote code."""
        adapter = FunctionTaskAdapter(
            adapter_id=adapter_id,
            task=task,
            predictor=predictor,
        )
        self.loader.register_adapter(adapter, replace=True)
        expected_hash = component_artifact_hash(
            model_id=model_id,
            model_version=model_version,
            task=task,
            adapter_id=adapter_id,
        )
        if approval is not None and approval.artifact_hash != expected_hash:
            raise ModelNotApproved(
                "component approval does not cover the component identity hash"
            )
        resolved_metadata = metadata or ModelMetadata(
            display_name=model_id,
            description=(
                "Approved in-process component adapter. It executes no "
                "downloaded code and is advisory only."
            ),
            task=task,
            framework="python-component",
        )
        return self.registry.register_artifact(
            model_id=model_id,
            model_version=model_version,
            task=task,
            artifact_format=ArtifactFormat.COMPONENT,
            artifact_path=f"components/{model_id}/{model_version}/{adapter_id}",
            metadata=resolved_metadata,
            adapter_id=adapter_id,
            limits=limits,
            approval=approval,
            supported_devices=supported_devices,
            provenance=provenance,
            notes=notes,
        )

    def register_linear_text(
        self,
        *,
        artifact_path: str,
        model_id: str,
        model_version: str,
        metadata: ModelMetadata | None = None,
        approval: ModelApproval | None = None,
        limits: ModelLimits | None = None,
        supported_devices: Sequence[str] = ("cpu",),
        provenance: ModelProvenance | None = None,
        notes: str = "",
    ) -> RegistrationResult:
        """Register a hash-addressed linear text JSON artifact."""
        resolved_metadata = metadata or ModelMetadata(
            display_name=model_id,
            description=(
                "Dependency-free linear text classifier with auditable JSON "
                "parameters and no executable content."
            ),
            task=InferenceTask.INPUT_CLASSIFICATION,
            framework="sentinelai-linear-text",
        )
        return self.registry.register_artifact(
            model_id=model_id,
            model_version=model_version,
            task=InferenceTask.INPUT_CLASSIFICATION,
            artifact_format=ArtifactFormat.LINEAR_TEXT_JSON,
            artifact_path=artifact_path,
            metadata=resolved_metadata,
            adapter_id="linear-text",
            limits=limits,
            approval=approval,
            supported_devices=supported_devices,
            provenance=provenance,
            notes=notes,
        )

    def _catalog_entry(self, entry: ModelRegistryEntry) -> ModelInfo:
        now = self._now()
        loadable = entry.is_loadable(now=now)
        return ModelInfo(
            model_id=entry.model_id,
            model_version=entry.model_version,
            task=entry.task,
            status=entry.status,
            artifact_format=entry.artifact_format,
            artifact_hash=entry.artifact_hash,
            artifact_size_bytes=entry.artifact_size_bytes,
            adapter_id=entry.adapter_id,
            display_name=entry.metadata.display_name,
            description=entry.metadata.description,
            labels=entry.metadata.labels,
            framework=entry.metadata.framework,
            framework_version=entry.metadata.framework_version,
            license_id=entry.metadata.license_id,
            approved=loadable,
            loadable=loadable,
            loaded=self.loader.is_loaded(entry),
            supported_devices=entry.supported_devices,
            limits=entry.limits,
            validation_metrics=entry.metadata.validation_metrics,
            intended_use=entry.metadata.intended_use,
            limitations=entry.metadata.limitations,
        )

    def catalog(self) -> list[ModelInfo]:
        return [self._catalog_entry(entry) for entry in self.registry.list_entries()]

    def model_info(
        self, model_id: str, model_version: str | None = None
    ) -> ModelInfo:
        entry = self.registry.resolve(
            model_id, model_version, require_approved=False
        )
        if entry is None:
            raise ModelNotFound(f"{model_id} is not registered")
        return self._catalog_entry(entry)

    def _device_available(self, preference: str) -> bool:
        if preference in {"auto", "cpu"}:
            return True
        if preference == "cuda":
            return _cuda_available()
        if preference == "mps":
            return _mps_available()
        return False

    def health(self) -> HealthReport:
        now = self._now()
        entries = self.registry.list_entries()
        loadable = [entry for entry in entries if entry.is_loadable(now=now)]
        loaded = self.loader.loaded_models()
        device_available = self._device_available(self.default_device)
        if not device_available:
            state = HealthState.UNHEALTHY
        elif not loadable:
            state = HealthState.DEGRADED
        else:
            state = HealthState.HEALTHY
        return HealthReport(
            state=state,
            uptime_seconds=max(0.0, time.monotonic() - self._started_monotonic),
            registry_revision=self.registry.revision,
            models_registered=len(entries),
            models_loadable=len(loadable),
            models_loaded=len(loaded),
            default_device=self.default_device,
            event_sink_errors=self._event_errors,
            details={
                "tasks": sorted({entry.task.value for entry in entries}),
                "loaded_models": [item.cache_key for item in loaded],
                "mock_enabled": self.allow_mock,
                "device_available": device_available,
            },
        )

    def readiness(self) -> ReadinessReport:
        now = self._now()
        entries = self.registry.list_entries()
        loadable = [entry for entry in entries if entry.is_loadable(now=now)]
        checks = {
            "registry_accessible": True,
            "approved_models_available": bool(loadable),
            "device_available": self._device_available(self.default_device),
            "loaded_models_within_limit": (
                len(self.loader.loaded_models()) <= self.loader.max_loaded_models
            ),
        }
        reasons: list[str] = []
        if not checks["approved_models_available"]:
            reasons.append("no approved or active model version is available")
        if not checks["device_available"]:
            reasons.append(
                f"default device {self.default_device!r} is unavailable"
            )
        if not checks["loaded_models_within_limit"]:
            reasons.append("the loaded-model limit has been reached")
        return ReadinessReport(
            ready=all(checks.values()),
            checks=checks,
            reasons=tuple(reasons),
        )

    def _validate_request(self, request: InferenceRequest) -> None:
        if not isinstance(
            request,
            (
                InputClassificationRequest,
                HybridSecurityAssessmentRequest,
                BehavioralAnomalyAssessmentRequest,
                GraphRiskAssessmentRequest,
                DriftAssessmentRequest,
                ExplainableAIRequest,
                CollaborativeSecurityAssessmentRequest,
            ),
        ):
            raise InvalidInferenceRequest("unsupported inference request type")
        if isinstance(request, InputClassificationRequest):
            if len(request.texts) > self.max_batch_size:
                raise InvalidInferenceRequest(
                    "the request exceeds the service batch-size limit"
                )
            total = sum(len(text.encode("utf-8")) for text in request.texts)
            if total > self.max_input_bytes:
                raise InvalidInferenceRequest(
                    "the request exceeds the service input-byte limit"
                )
        if isinstance(request, GraphRiskAssessmentRequest) and (
            len(request.nodes) > 100_000 or len(request.edges) > 1_000_000
        ):
            raise InvalidInferenceRequest(
                "the graph exceeds the service node or edge limit"
            )
        if isinstance(request, DriftAssessmentRequest) and len(request.reference) > 128:
            raise InvalidInferenceRequest(
                "the drift request exceeds the feature limit"
            )
        if isinstance(request, ExplainableAIRequest) and len(request.evidence) > 100:
            raise InvalidInferenceRequest(
                "the explanation exceeds the evidence-row limit"
            )

    def _validate_against_entry(
        self, request: InferenceRequest, entry: ModelRegistryEntry
    ) -> None:
        limits = entry.limits
        if isinstance(request, InputClassificationRequest):
            if len(request.texts) > limits.max_batch_size:
                raise ResourceLimitExceeded(
                    f"the model accepts at most {limits.max_batch_size} inputs"
                )
            total = sum(len(text.encode("utf-8")) for text in request.texts)
            if total > limits.max_input_bytes:
                raise ResourceLimitExceeded(
                    f"the model accepts at most {limits.max_input_bytes} input bytes"
                )
            if limits.max_sequence_length is not None:
                longest = max(len(_tokens(text)) for text in request.texts)
                if longest > limits.max_sequence_length:
                    raise ResourceLimitExceeded(
                        "an input exceeds the model sequence-length limit"
                    )
        if isinstance(request, GraphRiskAssessmentRequest):
            if (
                limits.max_graph_nodes is not None
                and len(request.nodes) > limits.max_graph_nodes
            ):
                raise ResourceLimitExceeded(
                    "the graph exceeds the model node limit"
                )
            if (
                limits.max_graph_edges is not None
                and len(request.edges) > limits.max_graph_edges
            ):
                raise ResourceLimitExceeded(
                    "the graph exceeds the model edge limit"
                )

    def _predict_with_timeout(
        self,
        loaded: LoadedModel,
        request: InferenceRequest,
        entry: ModelRegistryEntry,
    ) -> AdapterOutput:
        requested = request.timeout_seconds or entry.limits.timeout_seconds
        timeout = min(
            float(requested),
            float(entry.limits.timeout_seconds),
            float(self.default_timeout_seconds),
        )
        if timeout <= 0.0:
            raise InferenceTimeout("the inference deadline is not positive")
        future = self._executor.submit(
            loaded.adapter.predict, loaded.handle, request
        )
        try:
            output = future.result(timeout=timeout)
        except TimeoutError as exc:
            future.cancel()
            raise InferenceTimeout(
                f"the model did not finish within {timeout:.3f} seconds"
            ) from exc
        if not isinstance(output, AdapterOutput):
            raise InferenceServiceError(
                "adapter returned an invalid output type"
            )
        if len(output.items) > _MAX_RESULT_ITEMS:
            raise ResourceLimitExceeded(
                "the adapter returned too many result items"
            )
        return output

    def _limitations(self, entry: ModelRegistryEntry | None) -> tuple[str, ...]:
        values = [
            "Advisory only; this result cannot grant, deny or change a permission.",
            "A model output is not proof of malicious intent.",
            (
                "Evaluation evidence is synthetic unless the model card states "
                "otherwise."
            ),
        ]
        if entry is not None:
            values.extend(entry.metadata.limitations)
        seen: set[str] = set()
        unique: list[str] = []
        for item in values:
            if item and item not in seen:
                seen.add(item)
                unique.append(item)
        return tuple(unique[:12])

    def _build_result(
        self,
        *,
        request: InferenceRequest,
        entry: ModelRegistryEntry,
        loaded: LoadedModel,
        output: AdapterOutput,
        status: InferenceStatus,
        fallback: FallbackReport | None,
        latency_ms: float,
    ) -> AnyInferenceResult:
        return InferenceResult(
            request_id=request.request_id,
            organization_id=request.organization_id,
            correlation_id=request.correlation_id or uuid4(),
            task=entry.task,
            status=status,
            origin=PredictionOrigin.MODEL,
            service_available=True,
            model_id=entry.model_id,
            model_version=entry.model_version,
            artifact_hash=entry.artifact_hash,
            adapter_id=loaded.adapter.adapter_id,
            device=loaded.device,
            model_loaded=True,
            label=output.label,
            risk_score=output.risk_score,
            confidence=output.confidence,
            probabilities=output.probabilities,
            uncertainty=output.uncertainty,
            items=output.items,
            fallback=fallback,
            latency_ms=max(0.0, latency_ms),
            details=output.details if request.include_details else {},
            limitations=self._limitations(entry),
        )

    def _unavailable_result(
        self,
        *,
        request: AnyInferenceRequest,
        started: float,
        code: str,
        reason: str,
        fallback: FallbackReport | None = None,
        status: InferenceStatus = InferenceStatus.UNAVAILABLE,
    ) -> AnyInferenceResult:
        latency_ms = (time.perf_counter() - started) * 1_000.0
        uncertainty = uncertainty_report(
            1.0,
            method="unavailable",
            coverage=0.0,
            reasons=(code,),
            interpretation=(
                "No approved model produced a prediction. This is an explicit "
                "service-unavailable state, not a negative classification."
            ),
        )
        result = InferenceResult(
            request_id=request.request_id,
            organization_id=request.organization_id,
            correlation_id=request.correlation_id or uuid4(),
            task=request.task,
            status=status,
            origin=PredictionOrigin.UNAVAILABLE,
            service_available=False,
            model_id=request.model_id,
            model_version=request.model_version or "unresolved",
            artifact_hash=None,
            adapter_id=None,
            device="unavailable",
            model_loaded=False,
            label=None,
            risk_score=None,
            confidence=0.0,
            probabilities={},
            uncertainty=uncertainty,
            items=(),
            fallback=fallback,
            latency_ms=max(0.0, latency_ms),
            reason_code=code,
            reason=_sanitize_reason(reason),
            details={"error_code": code},
            limitations=self._limitations(None),
        )
        outcome = "unavailable"
        if code == ERROR_TIMEOUT:
            outcome = "timeout"
        elif status is InferenceStatus.FAILED:
            outcome = "error"
        self._record_metrics(
            entry=None,
            task=request.task,
            latency_ms=latency_ms,
            status=status,
            origin=PredictionOrigin.UNAVAILABLE,
            fallback=fallback,
            code=code,
            outcome=outcome,
        )
        self._emit_event(
            InferenceEventKind.INFERENCE_UNAVAILABLE,
            request=request,
            model_id=result.model_id,
            model_version=result.model_version,
            task=result.task,
            origin=result.origin,
            status=result.status,
            latency_ms=result.latency_ms,
            reason_code=code,
            reason=result.reason,
        )
        return result

    def _mock_result(
        self,
        *,
        request: AnyInferenceRequest,
        started: float,
        mock: MockTaskAdapter,
    ) -> AnyInferenceResult:
        try:
            output = mock.predict(None, request)
        except Exception as exc:  # noqa: BLE001 - convert to explicit state
            code, reason = _classify_error(exc)
            return self._unavailable_result(
                request=request,
                started=started,
                code=code,
                reason=reason,
            )
        latency_ms = (time.perf_counter() - started) * 1_000.0
        result = InferenceResult(
            request_id=request.request_id,
            organization_id=request.organization_id,
            correlation_id=request.correlation_id or uuid4(),
            task=request.task,
            status=InferenceStatus.DEGRADED,
            origin=PredictionOrigin.MOCK,
            service_available=True,
            model_id=request.model_id,
            model_version=request.model_version or "mock",
            artifact_hash=None,
            adapter_id="mock",
            device="cpu",
            model_loaded=False,
            label=output.label,
            risk_score=output.risk_score,
            confidence=output.confidence,
            probabilities=output.probabilities,
            uncertainty=output.uncertainty,
            items=output.items,
            fallback=None,
            latency_ms=max(0.0, latency_ms),
            details={
                **output.details,
                "mock": True,
                "warning": "This is not a genuine model prediction.",
            }
            if request.include_details
            else {"mock": True},
            mock=True,
            limitations=self._limitations(None),
        )
        self._record_metrics(
            entry=None,
            task=request.task,
            latency_ms=latency_ms,
            status=result.status,
            origin=PredictionOrigin.MOCK,
            fallback=None,
            code=None,
            outcome="mock",
        )
        self._emit_event(
            InferenceEventKind.INFERENCE_COMPLETED,
            request=request,
            model_id=result.model_id,
            model_version=result.model_version,
            task=result.task,
            origin=result.origin,
            status=result.status,
            latency_ms=result.latency_ms,
            reason_code="mock_response",
            reason="mock inference is explicitly enabled",
        )
        return result

    def _record_metrics(
        self,
        *,
        entry: ModelRegistryEntry | None,
        task: InferenceTask,
        latency_ms: float,
        status: InferenceStatus,
        origin: PredictionOrigin,
        fallback: FallbackReport | None,
        code: str | None,
        outcome: str,
    ) -> None:
        model_key = (
            "unresolved"
            if entry is None
            else f"{entry.model_id}@{entry.model_version}"
        )
        with self._lock:
            if origin is PredictionOrigin.MOCK:
                self._counters["mock_responses"] += 1
                self._counters["degraded"] += 1
            elif status is InferenceStatus.OK:
                self._counters["completed"] += 1
            elif status is InferenceStatus.DEGRADED:
                self._counters["degraded"] += 1
            else:
                self._counters["unavailable"] += 1
            if fallback is not None and fallback.used:
                self._counters["fallbacks"] += 1
            if code == ERROR_TIMEOUT:
                self._counters["timeouts"] += 1
            if status is InferenceStatus.FAILED:
                self._counters["failed"] += 1
            if code is not None:
                self._last_error_code = code
                self._last_error_at = self._now()
            self._seen_models.add(model_key)
        self.latency.record(
            model_key=model_key,
            task=task,
            latency_ms=latency_ms,
            outcome=outcome,
        )

    def _emit_event(
        self,
        kind: InferenceEventKind,
        *,
        request: InferenceRequest,
        model_id: str,
        model_version: str,
        task: InferenceTask | None,
        origin: PredictionOrigin | None = None,
        status: InferenceStatus | None = None,
        latency_ms: float | None = None,
        reason_code: str | None = None,
        reason: str | None = None,
        artifact_hash: str | None = None,
    ) -> None:
        event = InferenceEvent(
            kind=kind,
            request_id=request.request_id,
            correlation_id=request.correlation_id,
            organization_id=request.organization_id,
            model_id=model_id,
            model_version=model_version,
            task=task,
            origin=origin,
            status=status,
            latency_ms=latency_ms,
            reason_code=reason_code,
            reason=reason,
            artifact_hash=artifact_hash,
        )
        try:
            self._event_sink.publish(event)
        except Exception:  # noqa: BLE001 - observability must not fail inference
            with self._lock:
                self._event_errors += 1

    def infer(self, request: AnyInferenceRequest) -> AnyInferenceResult:
        """Run one bounded inference call and return an explicit result."""
        started = time.perf_counter()
        self._validate_request(request)
        with self._lock:
            self._counters.setdefault("total_requests", 0)
            self._counters["total_requests"] += 1
        primary = self.registry.resolve(
            request.model_id,
            request.model_version,
            require_approved=True,
        )
        if primary is None:
            if request.allow_mock and self.allow_mock:
                mock = self._mocks.get(request.task)
                if mock is not None:
                    return self._mock_result(
                        request=request, started=started, mock=mock
                    )
            return self._unavailable_result(
                request=request,
                started=started,
                code=ERROR_MODEL_NOT_FOUND,
                reason=(
                    "no approved or active model version matches the request"
                ),
            )
        candidates: list[tuple[ModelRegistryEntry, FallbackReport | None]] = [
            (primary, None)
        ]
        fallback_report: FallbackReport | None = None
        if request.allow_fallback:
            fallback_entry = self.registry.fallback(
                request.model_id, exclude_version=primary.model_version
            )
            if fallback_entry is not None:
                fallback_report = FallbackReport(
                    attempted=True,
                    used=False,
                    from_model_id=primary.model_id,
                    from_model_version=primary.model_version,
                    to_model_id=fallback_entry.model_id,
                    to_model_version=fallback_entry.model_version,
                )
                candidates.append((fallback_entry, fallback_report))
        last_code: str | None = None
        last_reason: str | None = None
        for index, (entry, fallback) in enumerate(candidates):
            attempt_started = time.perf_counter()
            try:
                self._validate_against_entry(request, entry)
                loaded, loaded_now = self.loader.get_or_load(
                    entry, request.device.value
                )
                if loaded_now:
                    self._emit_event(
                        InferenceEventKind.MODEL_LOADED,
                        request=request,
                        model_id=entry.model_id,
                        model_version=entry.model_version,
                        task=entry.task,
                        artifact_hash=entry.artifact_hash,
                    )
                output = self._predict_with_timeout(loaded, request, entry)
            except Exception as exc:  # noqa: BLE001 - explicit fallback path
                code, reason = _classify_error(exc)
                last_code, last_reason = code, reason
                if fallback is not None:
                    self._emit_event(
                        InferenceEventKind.INFERENCE_FALLBACK,
                        request=request,
                        model_id=entry.model_id,
                        model_version=entry.model_version,
                        task=entry.task,
                        reason_code=code,
                        reason=reason,
                        artifact_hash=entry.artifact_hash,
                    )
                continue
            latency_ms = (time.perf_counter() - attempt_started) * 1_000.0
            used_fallback = fallback
            if used_fallback is not None:
                used_fallback = used_fallback.model_copy(update={"used": True})
            status = (
                InferenceStatus.OK
                if index == 0
                else InferenceStatus.DEGRADED
            )
            result = self._build_result(
                request=request,
                entry=entry,
                loaded=loaded,
                output=output,
                status=status,
                fallback=used_fallback,
                latency_ms=latency_ms,
            )
            self._record_metrics(
                entry=entry,
                task=entry.task,
                latency_ms=latency_ms,
                status=status,
                origin=PredictionOrigin.MODEL,
                fallback=used_fallback,
                code=None,
                outcome="ok" if status is InferenceStatus.OK else "degraded",
            )
            self._emit_event(
                InferenceEventKind.INFERENCE_COMPLETED,
                request=request,
                model_id=entry.model_id,
                model_version=entry.model_version,
                task=entry.task,
                origin=PredictionOrigin.MODEL,
                status=status,
                latency_ms=result.latency_ms,
                artifact_hash=entry.artifact_hash,
            )
            return result
        if request.allow_mock and self.allow_mock:
            mock = self._mocks.get(request.task)
            if mock is not None:
                return self._mock_result(
                    request=request, started=started, mock=mock
                )
        if fallback_report is not None:
            fallback_report = fallback_report.model_copy(
                update={
                    "used": False,
                    "reason_code": last_code,
                    "reason": last_reason,
                }
            )
        return self._unavailable_result(
            request=request,
            started=started,
            code=last_code or ERROR_INFERENCE_FAILED,
            reason=last_reason or "no approved model produced a prediction",
            fallback=fallback_report,
            status=(
                InferenceStatus.FAILED
                if last_code == ERROR_INFERENCE_FAILED
                else InferenceStatus.UNAVAILABLE
            ),
        )

    async def infer_async(
        self, request: AnyInferenceRequest
    ) -> AnyInferenceResult:
        """Run inference in a worker thread with an outer deadline."""
        started = time.perf_counter()
        timeout = min(
            float(request.timeout_seconds or self.default_timeout_seconds),
            300.0,
        ) * 2.0 + 5.0
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.infer, request), timeout=timeout
            )
        except TimeoutError:
            return self._unavailable_result(
                request=request,
                started=started,
                code=ERROR_TIMEOUT,
                reason="the asynchronous inference call exceeded its deadline",
            )

    def infer_batch(
        self, requests: Sequence[AnyInferenceRequest]
    ) -> list[AnyInferenceResult]:
        if len(requests) > self.max_batch_size:
            raise InvalidInferenceRequest(
                "the batch exceeds the service batch-size limit"
            )
        return [self.infer(request) for request in requests]

    async def infer_batch_async(
        self, requests: Sequence[AnyInferenceRequest]
    ) -> list[AnyInferenceResult]:
        if len(requests) > self.max_batch_size:
            raise InvalidInferenceRequest(
                "the batch exceeds the service batch-size limit"
            )
        return list(
            await asyncio.gather(
                *(self.infer_async(request) for request in requests)
            )
        )

    def input_classification(
        self, request: InputClassificationRequest
    ) -> InputClassificationResult:
        return cast(InputClassificationResult, self.infer(request))

    def hybrid_security_assessment(
        self, request: HybridSecurityAssessmentRequest
    ) -> HybridSecurityAssessmentResult:
        return cast(HybridSecurityAssessmentResult, self.infer(request))

    def behavioral_anomaly(
        self, request: BehavioralAnomalyAssessmentRequest
    ) -> BehavioralAnomalyAssessmentResult:
        return cast(BehavioralAnomalyAssessmentResult, self.infer(request))

    def graph_risk(
        self, request: GraphRiskAssessmentRequest
    ) -> GraphRiskAssessmentResult:
        return cast(GraphRiskAssessmentResult, self.infer(request))

    def drift_assessment(
        self, request: DriftAssessmentRequest
    ) -> DriftAssessmentResult:
        return cast(DriftAssessmentResult, self.infer(request))

    def explainable_ai(
        self, request: ExplainableAIRequest
    ) -> ExplainableAIResult:
        return cast(ExplainableAIResult, self.infer(request))

    def collaborative_security_assessment(
        self, request: CollaborativeSecurityAssessmentRequest
    ) -> CollaborativeSecurityAssessmentResult:
        return cast(CollaborativeSecurityAssessmentResult, self.infer(request))

    def metrics(self) -> InferenceMetrics:
        with self._lock:
            counters = dict(self._counters)
            seen_models = tuple(sorted(self._seen_models))
            last_code = self._last_error_code
            last_at = self._last_error_at
            event_errors = self._event_errors
        by_task: dict[str, LatencySummary] = {}
        for task in InferenceTask:
            summary = self.latency.summary(task=task)
            if summary.count > 0:
                by_task[task.value] = summary
        by_model: dict[str, LatencySummary] = {}
        for key in seen_models:
            summary = self.latency.summary(model_key=key)
            if summary.count > 0:
                by_model[key] = summary
        return InferenceMetrics(
            started_at=self._started_at,
            uptime_seconds=max(
                0.0, time.monotonic() - self._started_monotonic
            ),
            total_requests=counters.get("total_requests", 0),
            completed=counters.get("completed", 0),
            degraded=counters.get("degraded", 0),
            unavailable=counters.get("unavailable", 0),
            failed=counters.get("failed", 0),
            timeouts=counters.get("timeouts", 0),
            fallbacks=counters.get("fallbacks", 0),
            mock_responses=counters.get("mock_responses", 0),
            event_publication_errors=event_errors,
            by_task=by_task,
            by_model=by_model,
            last_error_code=last_code,
            last_error_at=last_at,
        )

    def unload(self, model_id: str, model_version: str | None = None) -> int:
        count = self.loader.unload(model_id, model_version)
        if count:
            self._emit_event(
                InferenceEventKind.MODEL_UNLOADED,
                request=InputClassificationRequest(
                    model_id=model_id,
                    model_version=model_version,
                    texts=("",),
                ),
                model_id=model_id,
                model_version=model_version or "all",
                task=None,
            )
        return count

    def shutdown(self) -> None:
        self.loader.unload_all()
        self._executor.shutdown(wait=False, cancel_futures=True)


class AdminLifecycleRequest(BaseModel):
    """Administrative lifecycle input; the token is verified by the app."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    actor_ref: str = Field(min_length=1, max_length=160)
    reason: str = Field(default="", max_length=1_024)
    approval_id: str | None = Field(default=None, max_length=128)
    approved_by: str | None = Field(default=None, max_length=160)
    approval_scope: str = Field(default="inference", max_length=128)
    approval_expires_at: AwareDatetime | None = None
    notes: str = Field(default="", max_length=1_024)


def _admin_approval(
    entry: ModelRegistryEntry, payload: AdminLifecycleRequest
) -> ModelApproval:
    if payload.approval_id is None or payload.approved_by is None:
        raise InvalidInferenceRequest(
            "promotion and rollback require approval_id and approved_by"
        )
    return ModelApproval(
        approval_id=payload.approval_id,
        approved_by=payload.approved_by,
        approved_at=utc_now(),
        artifact_hash=entry.artifact_hash,
        scope=payload.approval_scope,
        expires_at=payload.approval_expires_at,
        notes=payload.notes,
    )


def create_app(
    service: InferenceService,
    *,
    admin_token: str | None = None,
    title: str = "SentinelAI X inference service",
    version: str = SERVICE_VERSION,
) -> Any:
    """Build a FastAPI application around an ``InferenceService``.

    Admin lifecycle routes are registered only when ``admin_token`` is set.
    The token is a deployment secret; it is compared in constant time and is
    never written to a result or event.
    """
    from fastapi import Depends, FastAPI, Header, HTTPException
    from fastapi.responses import JSONResponse

    app = FastAPI(
        title=title,
        version=version,
        description=(
            "Approved-model inference for SentinelAI X. Every prediction is "
            "advisory-only: `authorization_effect=\"none\"`, "
            "`authorization_evaluated=false`, and the independent security "
            "gateway remains the decision authority. Only hash-verified "
            "artifacts under the configured artifact root are loaded. "
            "Pickle and joblib artifacts are rejected, remote model code is "
            "never downloaded, and unavailable or mock results are marked "
            "explicitly."
        ),
        openapi_tags=[
            {
                "name": "health",
                "description": "Liveness, readiness and bounded capacity checks.",
            },
            {
                "name": "catalog",
                "description": "Approved model metadata and lifecycle status.",
            },
            {
                "name": "inference",
                "description": "Typed, advisory inference contracts.",
            },
            {
                "name": "observability",
                "description": "Process-local latency and outcome metrics.",
            },
            {
                "name": "admin",
                "description": (
                    "Token-protected promotion, rollback and lifecycle routes. "
                    "These routes do not grant authorization."
                ),
            },
        ],
    )
    app.state.service = service

    @app.get("/", tags=["health"])
    def root() -> dict[str, Any]:
        return {
            "service": SERVICE_NAME,
            "version": SERVICE_VERSION,
            "docs": "/docs",
            "openapi": "/openapi.json",
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
            "decision_authority": DECISION_AUTHORITY,
        }

    @app.get("/healthz", response_model=HealthReport, tags=["health"])
    def health(response: _FastAPIResponse) -> HealthReport:
        report = service.health()
        if report.state is HealthState.UNHEALTHY:
            response.status_code = 503
        return report

    @app.get("/readyz", response_model=ReadinessReport, tags=["health"])
    def ready(response: _FastAPIResponse) -> ReadinessReport:
        report = service.readiness()
        if not report.ready:
            response.status_code = 503
        return report

    @app.get("/v1/models", response_model=list[ModelInfo], tags=["catalog"])
    def catalog() -> list[ModelInfo]:
        return service.catalog()

    @app.get(
        "/v1/models/{model_id}", response_model=ModelInfo, tags=["catalog"]
    )
    def model_info(model_id: str, model_version: str | None = None) -> ModelInfo:
        return service.model_info(model_id, model_version)

    @app.post(
        "/v1/inference",
        response_model=AnyInferenceResult,
        tags=["inference"],
    )
    def infer(request: AnyInferenceRequest) -> AnyInferenceResult:
        return service.infer(request)

    @app.post(
        "/v1/inference/batch",
        response_model=list[AnyInferenceResult],
        tags=["inference"],
    )
    def infer_batch(payload: BatchInferenceRequest) -> list[AnyInferenceResult]:
        return service.infer_batch(payload.requests)

    @app.post(
        "/v1/inference/input-classification",
        response_model=InputClassificationResult,
        tags=["inference"],
    )
    def input_classification(
        request: InputClassificationRequest,
    ) -> InputClassificationResult:
        return service.input_classification(request)

    @app.post(
        "/v1/inference/hybrid-assessment",
        response_model=HybridSecurityAssessmentResult,
        tags=["inference"],
    )
    def hybrid_assessment(
        request: HybridSecurityAssessmentRequest,
    ) -> HybridSecurityAssessmentResult:
        return service.hybrid_security_assessment(request)

    @app.post(
        "/v1/inference/behavioral-anomaly",
        response_model=BehavioralAnomalyAssessmentResult,
        tags=["inference"],
    )
    def behavioral_anomaly(
        request: BehavioralAnomalyAssessmentRequest,
    ) -> BehavioralAnomalyAssessmentResult:
        return service.behavioral_anomaly(request)

    @app.post(
        "/v1/inference/graph-risk",
        response_model=GraphRiskAssessmentResult,
        tags=["inference"],
    )
    def graph_risk(
        request: GraphRiskAssessmentRequest,
    ) -> GraphRiskAssessmentResult:
        return service.graph_risk(request)

    @app.post(
        "/v1/inference/drift-assessment",
        response_model=DriftAssessmentResult,
        tags=["inference"],
    )
    def drift_assessment(
        request: DriftAssessmentRequest,
    ) -> DriftAssessmentResult:
        return service.drift_assessment(request)

    @app.post(
        "/v1/inference/explainable-ai",
        response_model=ExplainableAIResult,
        tags=["inference"],
    )
    def explainable_ai(
        request: ExplainableAIRequest,
    ) -> ExplainableAIResult:
        return service.explainable_ai(request)

    @app.post(
        "/v1/inference/collaborative-assessment",
        response_model=CollaborativeSecurityAssessmentResult,
        tags=["inference"],
    )
    def collaborative_assessment(
        request: CollaborativeSecurityAssessmentRequest,
    ) -> CollaborativeSecurityAssessmentResult:
        return service.collaborative_security_assessment(request)

    @app.get(
        "/v1/metrics", response_model=InferenceMetrics, tags=["observability"]
    )
    def metrics() -> InferenceMetrics:
        return service.metrics()

    @app.exception_handler(ModelNotFound)
    async def _model_not_found(request: Any, exc: ModelNotFound) -> Any:
        return JSONResponse(
            status_code=404,
            content={
                "error": {
                    "code": ERROR_MODEL_NOT_FOUND,
                    "message": _sanitize_reason(exc),
                }
            },
        )

    @app.exception_handler(ModelNotApproved)
    async def _model_not_approved(
        request: Any, exc: ModelNotApproved
    ) -> Any:
        return JSONResponse(
            status_code=409,
            content={
                "error": {
                    "code": ERROR_MODEL_NOT_APPROVED,
                    "message": _sanitize_reason(exc),
                }
            },
        )

    @app.exception_handler(ArtifactIntegrityError)
    async def _artifact_integrity(
        request: Any, exc: ArtifactIntegrityError
    ) -> Any:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": ERROR_ARTIFACT_INTEGRITY,
                    "message": _sanitize_reason(exc),
                }
            },
        )

    @app.exception_handler(InferenceServiceError)
    async def _inference_error(
        request: Any, exc: InferenceServiceError
    ) -> Any:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": exc.code,
                    "message": _sanitize_reason(exc),
                }
            },
        )

    @app.exception_handler(ModelRegistryError)
    async def _registry_error(
        request: Any, exc: ModelRegistryError
    ) -> Any:
        return JSONResponse(
            status_code=409,
            content={
                "error": {
                    "code": ERROR_INFERENCE_FAILED,
                    "message": _sanitize_reason(exc),
                }
            },
        )

    if admin_token:
        def require_admin(
            x_admin_token: str = Header(default="", alias="X-Admin-Token")
        ) -> None:
            if not hmac.compare_digest(x_admin_token, admin_token):
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "unauthorized",
                        "message": "a valid X-Admin-Token is required",
                    },
                )

        admin_dependency = [Depends(require_admin)]

        @app.post(
            "/v1/admin/models/{model_id}/{model_version}/promote",
            response_model=LifecycleResult,
            tags=["admin"],
            dependencies=admin_dependency,
        )
        def promote(
            model_id: str,
            model_version: str,
            payload: AdminLifecycleRequest,
        ) -> LifecycleResult:
            entry = service.registry.resolve(
                model_id, model_version, require_approved=False
            )
            if entry is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            approval = _admin_approval(entry, payload)
            return service.registry.promote(
                model_id,
                model_version,
                approval,
                actor_ref=payload.actor_ref,
                reason=payload.reason,
            )

        @app.post(
            "/v1/admin/models/{model_id}/{model_version}/rollback",
            response_model=LifecycleResult,
            tags=["admin"],
            dependencies=admin_dependency,
        )
        def rollback(
            model_id: str,
            model_version: str,
            payload: AdminLifecycleRequest,
        ) -> LifecycleResult:
            entry = service.registry.resolve(
                model_id, model_version, require_approved=False
            )
            if entry is None:
                raise ModelNotFound(f"{model_id} v{model_version} is not registered")
            approval = _admin_approval(entry, payload)
            return service.registry.rollback(
                model_id,
                model_version,
                approval,
                actor_ref=payload.actor_ref,
                reason=payload.reason,
            )

        @app.post(
            "/v1/admin/models/{model_id}/{model_version}/deprecate",
            response_model=LifecycleResult,
            tags=["admin"],
            dependencies=admin_dependency,
        )
        def deprecate(
            model_id: str,
            model_version: str,
            payload: AdminLifecycleRequest,
        ) -> LifecycleResult:
            return service.registry.deprecate(
                model_id,
                model_version,
                actor_ref=payload.actor_ref,
                reason=payload.reason,
            )

        @app.post(
            "/v1/admin/models/{model_id}/{model_version}/reject",
            response_model=LifecycleResult,
            tags=["admin"],
            dependencies=admin_dependency,
        )
        def reject(
            model_id: str,
            model_version: str,
            payload: AdminLifecycleRequest,
        ) -> LifecycleResult:
            return service.registry.reject(
                model_id,
                model_version,
                actor_ref=payload.actor_ref,
                reason=payload.reason or "rejected by administrator",
            )

    return app


@runtime_checkable
class ClaudeCodeInferencePort(Protocol):
    """Typed integration surface for Claude Code and other orchestrators.

    The port exposes only advisory inference and lifecycle inspection. It has
    no method that grants, denies or changes a permission.
    """

    def health(self) -> HealthReport:  # pragma: no cover - protocol
        ...

    def readiness(self) -> ReadinessReport:  # pragma: no cover - protocol
        ...

    def catalog(self) -> list[ModelInfo]:  # pragma: no cover - protocol
        ...

    def model_info(
        self, model_id: str, model_version: str | None = None
    ) -> ModelInfo:  # pragma: no cover - protocol
        ...

    def input_classification(
        self, request: InputClassificationRequest
    ) -> InputClassificationResult:  # pragma: no cover - protocol
        ...

    def hybrid_security_assessment(
        self, request: HybridSecurityAssessmentRequest
    ) -> HybridSecurityAssessmentResult:  # pragma: no cover - protocol
        ...

    def behavioral_anomaly(
        self, request: BehavioralAnomalyAssessmentRequest
    ) -> BehavioralAnomalyAssessmentResult:  # pragma: no cover - protocol
        ...

    def graph_risk(
        self, request: GraphRiskAssessmentRequest
    ) -> GraphRiskAssessmentResult:  # pragma: no cover - protocol
        ...

    def drift_assessment(
        self, request: DriftAssessmentRequest
    ) -> DriftAssessmentResult:  # pragma: no cover - protocol
        ...

    def explainable_ai(
        self, request: ExplainableAIRequest
    ) -> ExplainableAIResult:  # pragma: no cover - protocol
        ...

    def collaborative_security_assessment(
        self, request: CollaborativeSecurityAssessmentRequest
    ) -> CollaborativeSecurityAssessmentResult:  # pragma: no cover - protocol
        ...

    def infer(
        self, request: AnyInferenceRequest
    ) -> AnyInferenceResult:  # pragma: no cover - protocol
        ...

    def infer_batch(
        self, requests: Sequence[AnyInferenceRequest]
    ) -> list[AnyInferenceResult]:  # pragma: no cover - protocol
        ...

    async def infer_async(
        self, request: AnyInferenceRequest
    ) -> AnyInferenceResult:  # pragma: no cover - protocol
        ...

    async def infer_batch_async(
        self, requests: Sequence[AnyInferenceRequest]
    ) -> list[AnyInferenceResult]:  # pragma: no cover - protocol
        ...

    def metrics(self) -> InferenceMetrics:  # pragma: no cover - protocol
        ...


__all__ = [
    "DECISION_AUTHORITY",
    "ERROR_ADAPTER_UNAVAILABLE",
    "ERROR_ARTIFACT_INTEGRITY",
    "ERROR_INFERENCE_FAILED",
    "ERROR_INVALID_REQUEST",
    "ERROR_MOCK_DISABLED",
    "ERROR_MODEL_NOT_APPROVED",
    "ERROR_MODEL_NOT_FOUND",
    "ERROR_RESOURCE_LIMIT",
    "ERROR_TIMEOUT",
    "SERVICE_NAME",
    "SERVICE_VERSION",
    "AdapterOutput",
    "AdapterUnavailable",
    "AdminLifecycleRequest",
    "AnyInferenceRequest",
    "AnyInferenceResult",
    "ApprovedModelLoader",
    "BaseModelAdapter",
    "BaselineSkopsAdapter",
    "BatchInferenceRequest",
    "BehaviorAnomalyItem",
    "BehaviorEventInput",
    "BehavioralAnomalyAssessmentRequest",
    "BehavioralAnomalyAssessmentResult",
    "ClassificationItem",
    "ClaudeCodeInferencePort",
    "CollaborativeAgentItem",
    "CollaborativeCaseInput",
    "CollaborativeSecurityAssessmentRequest",
    "CollaborativeSecurityAssessmentResult",
    "DevicePreference",
    "DriftAssessmentRequest",
    "DriftAssessmentResult",
    "DriftFeatureItem",
    "EventSink",
    "ExplainableAIRequest",
    "ExplainableAIResult",
    "ExplanationEvidenceInput",
    "ExplanationEvidenceItem",
    "FallbackReport",
    "FunctionTaskAdapter",
    "GraphArtifactAdapter",
    "GraphEdgeInput",
    "GraphNodeInput",
    "GraphNodeRiskItem",
    "GraphRiskAssessmentRequest",
    "GraphRiskAssessmentResult",
    "HealthReport",
    "HealthState",
    "HybridSecurityAssessmentRequest",
    "HybridSecurityAssessmentResult",
    "HybridSignalAssessmentItem",
    "HybridSignalInput",
    "InMemoryEventSink",
    "InferenceEvent",
    "InferenceEventKind",
    "InferenceItem",
    "InferenceMetrics",
    "InferenceRequest",
    "InferenceResult",
    "InferenceService",
    "InferenceServiceError",
    "InferenceStatus",
    "InferenceTimeout",
    "InputClassificationRequest",
    "InputClassificationResult",
    "InvalidInferenceRequest",
    "LatencyMonitor",
    "LatencySummary",
    "LinearTextAdapter",
    "LoadedModel",
    "MockTaskAdapter",
    "ModelAdapter",
    "ModelInfo",
    "ModelUnavailable",
    "NullEventSink",
    "PredictionOrigin",
    "ReadinessReport",
    "ResourceLimitExceeded",
    "TextInferenceRequest",
    "TransformerTextAdapter",
    "UncertaintyReport",
    "UncertaintyTier",
    "available_memory_mb",
    "create_app",
    "resolve_device",
    "uncertainty_from_probabilities",
    "uncertainty_report",
]
