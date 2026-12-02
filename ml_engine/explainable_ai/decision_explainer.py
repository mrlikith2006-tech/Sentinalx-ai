"""Decision-level explanations for SentinelAI X review surfaces.

This module sits above the statistical attribution engines. It does not invent
new attribution mathematics; it turns already-computed evidence into one
versioned, cacheable, frontend-ready explanation envelope:

* global model explanations from :mod:`feature_importance`,
* local prediction explanations from :mod:`shap_explainer`,
* integrated-gradient explanations for differentiable models,
* detector-ensemble contribution explanations,
* behavioural anomaly explanations,
* graph node and relationship risk explanations,
* confidence and uncertainty summaries,
* human-readable assessment summaries,
* composite assessment explanations for the future dashboard.

**What an explanation is.** Every number here describes how a model's output
responds to evidence under a stated baseline. It is an association, not a causal
effect. ``causal_claim`` is fixed ``False`` and ``association_only`` is fixed
``True``. No explanation grants, denies or changes a permission, and
``authorization_effect`` is always ``"none"``.

**Confidentiality.** The schemas deliberately have no field for a raw feature
value, prompt, credential or secret. Feature values are reduced to a coarse
:class:`ValueBucket`; free text is length-limited and screened for
secret-shaped strings; detector reasons are reduced to short machine codes.
Graph contributor values are never copied, only their names and contributions.

**Timeout behaviour.** The attribution engines enforce their own budgets. This
layer adds a composition budget: if the budget is exhausted the explanation is
marked degraded and its confidence is reduced. With ``strict_timeout=True`` the
call raises :class:`DecisionExplanationTimeout` instead.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID, uuid4

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ml_engine.explainable_ai.feature_importance import (
    ImportanceMethod,
    ImportanceReport,
)
from ml_engine.explainable_ai.shap_explainer import (
    ADVISORY_EFFECT,
    HASH_PATTERN,
    AttributionMethod,
    FeatureAttribution,
    LocalExplanation,
    ModelFamily,
    ValueBucket,
    integrated_gradients,
    recommend_method,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

DECISION_SCHEMA_VERSION = "1.0.0"
DECISION_METHOD_VERSION = "1.0.0"
_UNSET_HASH = "sha256:" + "0" * 64

DECISION_LIMITATIONS = (
    (
        "Every explanation describes statistical association within the "
        "explained model. It is not a causal effect and does not predict what "
        "would happen if an input were changed in the real system."
    ),
    (
        "Confidence and uncertainty summarize the evidence available to this "
        "explanation. They do not measure whether a security decision is "
        "correct."
    ),
    (
        "Explanations omit raw inputs by design. A reviewer who needs the "
        "underlying record must use an authorized audit path, not this payload."
    ),
    "An explanation never grants, denies or modifies a permission.",
)

_FORBIDDEN_SERIES_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "cookie",
        "credential",
        "credentials",
        "feature_value",
        "password",
        "prompt",
        "raw_input",
        "raw_value",
        "secret",
        "token",
    }
)
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:@/-]{1,128}$")
_SAFE_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
_SECRET_SHAPE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._-]{8,}|sk-[a-z0-9]{8,}|"
    r"password\s*[:=]|secret\s*[:=]|token\s*[:=]|api[_-]?key\s*[:=]|"
    r"-----begin)"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class DecisionExplanationError(ValueError):
    """The explanation request or evidence is internally inconsistent."""


class DecisionExplanationTimeout(TimeoutError):
    """The decision-layer composition budget was exhausted."""

    def __init__(self, message: str, *, stage: str) -> None:
        super().__init__(message)
        self.stage = stage


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    if not math.isfinite(value):
        return low
    return max(low, min(high, value))


def _tier(value: float) -> ConfidenceTier:
    if value <= 0.33:
        return ConfidenceTier.LOW
    if value <= 0.66:
        return ConfidenceTier.MODERATE
    return ConfidenceTier.HIGH


def _enum_value(value: object) -> str:
    return str(getattr(value, "value", value))


def _safe_identifier(value: object, *, fallback: str) -> str:
    text = str(value).strip()
    return text if _SAFE_IDENTIFIER.fullmatch(text) else fallback


def _safe_text(value: object, *, fallback: str, max_length: int = 320) -> str:
    text = " ".join(_CONTROL.sub(" ", str(value)).split())
    if not text or _SECRET_SHAPE.search(text):
        return fallback
    return text[:max_length]


def _safe_code(value: object, *, fallback: str) -> str:
    text = str(value).strip()
    return text if _SAFE_CODE.fullmatch(text) else fallback


def _direction(value: float, tolerance: float = 1e-9) -> Literal[
    "increases", "decreases", "neutral"
]:
    if value > tolerance:
        return "increases"
    if value < -tolerance:
        return "decreases"
    return "neutral"


class ExplanationKind(str, Enum):
    """The evidence family an explanation describes."""

    GLOBAL_MODEL = "global_model"
    LOCAL_PREDICTION = "local_prediction"
    DETECTOR_CONTRIBUTIONS = "detector_contributions"
    BEHAVIORAL_ANOMALY = "behavioral_anomaly"
    GRAPH_NODE_RISK = "graph_node_risk"
    GRAPH_RELATIONSHIP_RISK = "graph_relationship_risk"
    COMPOSITE_ASSESSMENT = "composite_assessment"


class EvidenceKind(str, Enum):
    """What one evidence row represents."""

    GLOBAL_IMPORTANCE = "global_importance"
    FEATURE_ATTRIBUTION = "feature_attribution"
    DETECTOR = "detector"
    BEHAVIORAL_SIGNAL = "behavioral_signal"
    GRAPH_STRUCTURE = "graph_structure"
    GRAPH_NEIGHBOR = "graph_neighbor"


class ConfidenceTier(str, Enum):
    """Coarse confidence or uncertainty tier."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class EvidenceItem(BaseModel):
    """One explainable factor in a decision-level explanation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=128)
    kind: EvidenceKind
    label: str = Field(min_length=1, max_length=128)
    contribution: float
    abs_contribution: float = Field(ge=0.0)
    share: float = Field(ge=0.0, le=1.0)
    direction: Literal["increases", "decreases", "neutral"]
    confidence: float = Field(ge=0.0, le=1.0)
    rank: int = Field(ge=1)
    value_bucket: ValueBucket = ValueBucket.UNKNOWN
    available: bool = True
    description: str = Field(min_length=1, max_length=320)
    raw_value_exposed: Literal[False] = False


class UncertaintySummary(BaseModel):
    """Confidence and uncertainty for one explanation.

    ``score`` is uncertainty on a unit scale: zero is fully certain and one is
    maximally uncertain. ``confidence`` is its complement after evidence
    coverage and method penalties are applied.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    score: float = Field(ge=0.0, le=1.0)
    tier: ConfidenceTier
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_tier: ConfidenceTier
    coverage: float = Field(ge=0.0, le=1.0)
    components: dict[str, float] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    interpretation: str = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def _consistent(self) -> UncertaintySummary:
        if abs(self.confidence - (1.0 - self.score)) > 1e-9:
            raise ValueError(
                "confidence must equal one minus the uncertainty score"
            )
        if self.tier != _tier(self.score):
            raise ValueError("uncertainty tier does not match the score")
        if self.confidence_tier != _tier(self.confidence):
            raise ValueError("confidence tier does not match the confidence")
        return self

    @field_validator("components")
    @classmethod
    def _bounded_components(cls, value: dict[str, float]) -> dict[str, float]:
        for name, item in value.items():
            if not _SAFE_CODE.fullmatch(name):
                raise ValueError(f"uncertainty component {name!r} is not a safe code")
            if not 0.0 <= float(item) <= 1.0:
                raise ValueError("uncertainty components must be in [0, 1]")
        return {name: float(item) for name, item in value.items()}


class HumanSummary(BaseModel):
    """Deterministic human-readable assessment summary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    headline: str = Field(min_length=1, max_length=240)
    narrative: str = Field(min_length=1, max_length=1_200)
    top_factors: tuple[str, ...] = ()
    review_recommended: bool
    caveats: tuple[str, ...] = ()


class VisualizationPayload(BaseModel):
    """Frontend-ready chart data with no raw values."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chart: Literal[
        "waterfall",
        "bars",
        "evidence_table",
        "graph_evidence",
        "timeline",
    ]
    title: str = Field(min_length=1, max_length=160)
    series: tuple[dict[str, float | int | str | bool], ...] = ()
    notes: tuple[str, ...] = ()

    @field_validator("series")
    @classmethod
    def _no_sensitive_keys(
        cls, value: tuple[dict[str, float | int | str | bool], ...]
    ) -> tuple[dict[str, float | int | str | bool], ...]:
        for row in value:
            for key in row:
                if key.lower() in _FORBIDDEN_SERIES_KEYS:
                    raise ValueError(
                        f"visualization series key {key!r} is not permitted"
                    )
        return value


class DecisionExplanation(BaseModel):
    """One versioned, cacheable, frontend-ready explanation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    explanation_id: UUID = Field(default_factory=uuid4)
    schema_version: str = DECISION_SCHEMA_VERSION
    method_version: str = DECISION_METHOD_VERSION
    generated_at: datetime = Field(default_factory=_utc_now)
    kind: ExplanationKind
    subject_id: str = Field(min_length=1, max_length=160)
    model_id: str | None = Field(default=None, max_length=128)
    model_version: str | None = Field(default=None, max_length=64)
    target_label: str | None = Field(default=None, max_length=128)
    score: float | None = None
    baseline_score: float | None = None
    score_direction: Literal["increases", "decreases", "neutral", "unknown"] = (
        "unknown"
    )
    evidence: tuple[EvidenceItem, ...] = ()
    uncertainty: UncertaintySummary
    summary: HumanSummary
    visualizations: tuple[VisualizationPayload, ...] = ()
    provenance: dict[str, str] = Field(default_factory=dict)
    degraded: bool = False
    timeout_reached: bool = False
    cache_hit: bool = False
    elapsed_ms: float = Field(default=0.0, ge=0.0)
    association_only: Literal[True] = True
    causal_claim: Literal[False] = False
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT
    limitations: tuple[str, ...] = DECISION_LIMITATIONS
    explanation_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def _consistent(self) -> DecisionExplanation:
        if self.advisory is not True:
            raise ValueError("decision explanations are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("decision explanations cannot affect authorization")
        if self.causal_claim is not False or self.association_only is not True:
            raise ValueError("decision explanations are associations, not causes")
        if len({item.evidence_id for item in self.evidence}) != len(self.evidence):
            raise ValueError("evidence_id values must be unique")
        computed = self.digest()
        if self.explanation_hash == _UNSET_HASH:
            object.__setattr__(self, "explanation_hash", computed)
        elif self.explanation_hash != computed:
            raise ValueError("explanation_hash does not match the content")
        return self

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "kind": self.kind.value,
            "subject_id": self.subject_id,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "target_label": self.target_label,
            "score": _round_optional(self.score),
            "baseline_score": _round_optional(self.baseline_score),
            "score_direction": self.score_direction,
            "evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "kind": item.kind.value,
                    "label": item.label,
                    "contribution": round(item.contribution, 10),
                    "share": round(item.share, 10),
                    "direction": item.direction,
                    "rank": item.rank,
                    "bucket": item.value_bucket.value,
                    "available": item.available,
                }
                for item in self.evidence
            ],
            "uncertainty": {
                "score": round(self.uncertainty.score, 10),
                "tier": self.uncertainty.tier.value,
                "confidence": round(self.uncertainty.confidence, 10),
                "coverage": round(self.uncertainty.coverage, 10),
            },
            "summary": {
                "headline": self.summary.headline,
                "top_factors": list(self.summary.top_factors),
                "review_recommended": self.summary.review_recommended,
            },
            "provenance": dict(sorted(self.provenance.items())),
            "degraded": self.degraded,
            "timeout_reached": self.timeout_reached,
        }

    def digest(self) -> str:
        return sha256_bytes(canonical_json(self._payload()))

    def with_hash(self) -> DecisionExplanation:
        return self.model_copy(update={"explanation_hash": self.digest()})

    def top(self, k: int = 3) -> tuple[EvidenceItem, ...]:
        return tuple(
            sorted(
                (item for item in self.evidence if item.available),
                key=lambda item: item.rank,
            )[: max(0, k)]
        )

    def to_frontend(self) -> dict[str, Any]:
        """Dashboard contract for OpenCode's frontend.

        The payload is intentionally flat and JSON-safe. It contains no raw
        feature values, prompts, credentials or internal configuration.
        """
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "explanation_id": str(self.explanation_id),
            "generated_at": self.generated_at.isoformat(),
            "kind": self.kind.value,
            "subject_id": self.subject_id,
            "model": {
                "model_id": self.model_id,
                "model_version": self.model_version,
            },
            "score": {
                "label": self.target_label,
                "value": _round_optional(self.score),
                "baseline": _round_optional(self.baseline_score),
                "direction": self.score_direction,
            },
            "confidence": {
                "value": round(self.uncertainty.confidence, 6),
                "tier": self.uncertainty.confidence_tier.value,
                "coverage": round(self.uncertainty.coverage, 6),
            },
            "uncertainty": {
                "score": round(self.uncertainty.score, 6),
                "tier": self.uncertainty.tier.value,
                "reasons": list(self.uncertainty.reasons),
                "interpretation": self.uncertainty.interpretation,
            },
            "summary": {
                "headline": self.summary.headline,
                "narrative": self.summary.narrative,
                "top_factors": list(self.summary.top_factors),
                "review_recommended": self.summary.review_recommended,
                "caveats": list(self.summary.caveats),
            },
            "evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "kind": item.kind.value,
                    "label": item.label,
                    "contribution": round(item.contribution, 6),
                    "abs_contribution": round(item.abs_contribution, 6),
                    "share": round(item.share, 6),
                    "direction": item.direction,
                    "confidence": round(item.confidence, 6),
                    "rank": item.rank,
                    "bucket": item.value_bucket.value,
                    "available": item.available,
                    "description": item.description,
                }
                for item in self.evidence
            ],
            "charts": [item.model_dump(mode="json") for item in self.visualizations],
            "versions": {
                "schema_version": self.schema_version,
                "method_version": self.method_version,
            },
            "provenance": dict(sorted(self.provenance.items())),
            "state": {
                "degraded": self.degraded,
                "timeout_reached": self.timeout_reached,
                "cache_hit": self.cache_hit,
                "elapsed_ms": round(self.elapsed_ms, 3),
            },
            "explanation_hash": self.explanation_hash,
            "association_only": True,
            "causal_claim": False,
            "advisory": True,
            "authorization_effect": self.authorization_effect,
            "limitations": list(self.limitations),
        }


class AssessmentExplanation(BaseModel):
    """Composite explanation across several evidence families."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    assessment_id: UUID = Field(default_factory=uuid4)
    schema_version: str = DECISION_SCHEMA_VERSION
    method_version: str = DECISION_METHOD_VERSION
    generated_at: datetime = Field(default_factory=_utc_now)
    subject_id: str = Field(min_length=1, max_length=160)
    sections: tuple[DecisionExplanation, ...] = Field(min_length=1)
    overall_confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: UncertaintySummary
    summary: HumanSummary
    provenance: dict[str, str] = Field(default_factory=dict)
    association_only: Literal[True] = True
    causal_claim: Literal[False] = False
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT
    limitations: tuple[str, ...] = DECISION_LIMITATIONS
    assessment_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def _consistent(self) -> AssessmentExplanation:
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("assessment explanations are advisory only")
        if self.causal_claim is not False or self.association_only is not True:
            raise ValueError("assessment explanations are associations, not causes")
        if abs(self.overall_confidence - self.uncertainty.confidence) > 1e-9:
            raise ValueError(
                "overall_confidence must match the uncertainty summary"
            )
        computed = self.digest()
        if self.assessment_hash == _UNSET_HASH:
            object.__setattr__(self, "assessment_hash", computed)
        elif self.assessment_hash != computed:
            raise ValueError("assessment_hash does not match the content")
        return self

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "subject_id": self.subject_id,
            "sections": [section.explanation_hash for section in self.sections],
            "overall_confidence": round(self.overall_confidence, 10),
            "uncertainty": {
                "score": round(self.uncertainty.score, 10),
                "tier": self.uncertainty.tier.value,
                "coverage": round(self.uncertainty.coverage, 10),
            },
            "summary": {
                "headline": self.summary.headline,
                "top_factors": list(self.summary.top_factors),
                "review_recommended": self.summary.review_recommended,
            },
        }

    def digest(self) -> str:
        return sha256_bytes(canonical_json(self._payload()))

    def with_hash(self) -> AssessmentExplanation:
        return self.model_copy(update={"assessment_hash": self.digest()})

    def to_frontend(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "assessment_id": str(self.assessment_id),
            "generated_at": self.generated_at.isoformat(),
            "subject_id": self.subject_id,
            "overall_confidence": round(self.overall_confidence, 6),
            "confidence_tier": self.uncertainty.confidence_tier.value,
            "uncertainty": {
                "score": round(self.uncertainty.score, 6),
                "tier": self.uncertainty.tier.value,
                "reasons": list(self.uncertainty.reasons),
                "interpretation": self.uncertainty.interpretation,
            },
            "summary": self.summary.model_dump(mode="json"),
            "sections": [section.to_frontend() for section in self.sections],
            "assessment_hash": self.assessment_hash,
            "association_only": True,
            "causal_claim": False,
            "advisory": True,
            "authorization_effect": self.authorization_effect,
            "limitations": list(self.limitations),
        }


def _round_optional(value: float | None) -> float | None:
    return None if value is None else round(float(value), 10)


# ---------------------------------------------------------------------------
# Input contracts for detector, behavioural and graph evidence
# ---------------------------------------------------------------------------


class DetectorContributionInput(BaseModel):
    """One detector's contribution, without free-form evidence payloads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str = Field(min_length=1, max_length=64)
    kind: str = Field(default="unknown", max_length=64)
    status: Literal["ok", "unavailable", "timeout", "error", "unknown"] = "ok"
    risk: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    configured_weight: float = Field(default=1.0, gt=0.0, le=1.0)
    effective_weight: float = Field(default=0.0, ge=0.0, le=1.0)
    normalized_share: float = Field(default=0.0, ge=0.0, le=1.0)
    contribution: float | None = Field(default=None, ge=0.0, le=1.0)
    label: str | None = Field(default=None, max_length=64)
    reasons: tuple[str, ...] = ()
    latency_ms: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _usable_evidence(self) -> DetectorContributionInput:
        if self.status == "ok":
            if self.risk is None or self.confidence is None:
                raise ValueError("usable detector contributions need risk and confidence")
        elif any(
            item is not None
            for item in (self.risk, self.confidence, self.contribution)
        ):
            raise ValueError(
                "unavailable, timed-out or failed detectors cannot report risk, "
                "confidence or contribution"
            )
        return self


class DetectorExplanationInput(BaseModel):
    """Aggregate detector evidence for one assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str = Field(min_length=1, max_length=160)
    model_id: str | None = Field(default=None, max_length=128)
    model_version: str | None = Field(default=None, max_length=64)
    overall_risk: float | None = Field(default=None, ge=0.0, le=1.0)
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    label: str = Field(default="UNKNOWN", max_length=64)
    evidence_sufficient: bool = False
    contributions: tuple[DetectorContributionInput, ...] = ()
    disagreement: float | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_score: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _consistent(self) -> DetectorExplanationInput:
        if self.contributions:
            ids = [item.detector_id for item in self.contributions]
            if len(set(ids)) != len(ids):
                raise ValueError("detector ids must be unique")
        return self

    @classmethod
    def from_hybrid_assessment(cls, assessment: Any) -> DetectorExplanationInput:
        """Build from a ``HybridAssessment``-shaped object without importing it.

        Only fields defined on this contract are copied. Free-form signal
        evidence dictionaries are intentionally ignored.
        """
        contributions: list[DetectorContributionInput] = []
        for item in getattr(assessment, "contributions", ()) or ():
            status = _enum_value(getattr(item, "status", "unknown"))
            if status not in {"ok", "unavailable", "timeout", "error", "unknown"}:
                status = "unknown"
            contributions.append(
                DetectorContributionInput(
                    detector_id=_safe_identifier(
                        getattr(item, "detector_id", "detector"),
                        fallback="detector",
                    ),
                    kind=_safe_code(
                        _enum_value(getattr(item, "kind", "unknown")),
                        fallback="unknown",
                    ),
                    status=status,
                    risk=getattr(item, "risk", None),
                    confidence=getattr(item, "confidence", None),
                    configured_weight=float(getattr(item, "configured_weight", 1.0)),
                    effective_weight=float(getattr(item, "effective_weight", 0.0)),
                    normalized_share=float(getattr(item, "normalized_share", 0.0)),
                    contribution=getattr(item, "contribution", None),
                    label=(
                        None
                        if getattr(item, "label", None) is None
                        else str(item.label)
                    ),
                    reasons=tuple(
                        _safe_code(reason, fallback="reason_withheld")
                        for reason in (
                            item.reasons if hasattr(item, "reasons") else ()
                        )
                    ),
                    latency_ms=getattr(item, "latency_ms", None),
                )
            )
        uncertainty = getattr(assessment, "uncertainty", None)
        disagreement = getattr(assessment, "disagreement", None)
        return cls(
            subject_id=_safe_identifier(
                getattr(assessment, "assessment_id", "detector-assessment"),
                fallback="detector-assessment",
            ),
            model_id=None,
            model_version=getattr(assessment, "config_version", None),
            overall_risk=getattr(assessment, "risk_score", None),
            overall_confidence=float(getattr(assessment, "confidence", 0.0)),
            coverage=float(getattr(assessment, "coverage", 0.0)),
            label=str(getattr(assessment, "label", "UNKNOWN")),
            evidence_sufficient=bool(
                getattr(assessment, "evidence_sufficient", False)
            ),
            contributions=tuple(contributions),
            disagreement=getattr(disagreement, "weighted_std", None),
            uncertainty_score=getattr(uncertainty, "score", None),
        )


class BehavioralSignal(BaseModel):
    """One label-free behavioural deviation signal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    signal: str = Field(min_length=1, max_length=96)
    deviation: float
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    description: str = Field(default="", max_length=320)

    @field_validator("deviation")
    @classmethod
    def _finite_deviation(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("deviation must be finite")
        return float(value)


class BehavioralAnomalyInput(BaseModel):
    """Behavioural anomaly evidence for one subject and window."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str = Field(min_length=1, max_length=160)
    model_id: str = Field(default="behavioral-anomaly", max_length=128)
    model_version: str = Field(default="1.0.0", max_length=64)
    anomaly_score: float = Field(ge=0.0, le=1.0)
    review_threshold: float = Field(ge=0.0, le=1.0)
    signals: tuple[BehavioralSignal, ...] = ()
    window_size: int = Field(default=1, ge=1)
    sequence_length: int = Field(default=0, ge=0)
    baseline_description: str = Field(
        default="synthetic behavioural baseline", max_length=160
    )


class GraphContributorInput(BaseModel):
    """One graph risk contributor without its raw feature value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = Field(default="structural", max_length=64)
    name: str = Field(min_length=1, max_length=96)
    contribution: float
    direction: Literal["increases", "decreases", "neutral"] = "increases"
    description: str = Field(default="", max_length=320)

    @field_validator("contribution")
    @classmethod
    def _finite_contribution(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("contribution must be finite")
        return float(value)


class GraphNeighborInput(BaseModel):
    """Occlusion influence of one neighbouring graph node."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1, max_length=160)
    delta: float
    description: str = Field(default="", max_length=320)

    @field_validator("delta")
    @classmethod
    def _finite_delta(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("delta must be finite")
        return float(value)


class GraphNodeExplanationInput(BaseModel):
    """Structured node risk evidence for the graph explanation surface."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str = Field(min_length=1, max_length=96)
    snapshot_id: str = Field(min_length=1, max_length=160)
    node_id: str = Field(min_length=1, max_length=160)
    node_type: str = Field(default="unknown", max_length=64)
    risk_score: float = Field(ge=0.0, le=1.0)
    risk_label: str = Field(default="UNKNOWN", max_length=64)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: float = Field(ge=0.0, le=1.0)
    uncertainty_tier: Literal["low", "moderate", "high"] = "moderate"
    anomaly_score: float = Field(ge=0.0, le=1.0)
    contributors: tuple[GraphContributorInput, ...] = ()
    neighbor_influence: tuple[GraphNeighborInput, ...] = ()
    explanation: str = Field(default="", max_length=1_200)
    model_id: str = Field(default="graph-risk", max_length=128)
    model_version: str = Field(default="1.0.0", max_length=64)
    graph_schema_version: str = Field(default="1.0.0", max_length=32)

    @classmethod
    def from_assessment(
        cls, report: Any, node_id: str
    ) -> GraphNodeExplanationInput:
        """Build from a ``GraphRiskReport``-shaped object without importing it."""
        node = next(
            (
                item
                for item in (getattr(report, "nodes", ()) or ())
                if str(getattr(item, "node_id", "")) == str(node_id)
            ),
            None,
        )
        if node is None:
            raise DecisionExplanationError(
                f"node {node_id!r} is not present in this graph risk report"
            )
        model = getattr(report, "model", {}) or {}
        return cls(
            organization_id=_safe_identifier(
                getattr(report, "organization_id", "unknown"),
                fallback="unknown",
            ),
            snapshot_id=_safe_identifier(
                getattr(report, "snapshot_id", "unknown"),
                fallback="unknown",
            ),
            node_id=_safe_identifier(node_id, fallback="node"),
            node_type=_safe_code(_enum_value(getattr(node, "node_type", "unknown")), fallback="unknown"),
            risk_score=float(getattr(node, "risk_score", 0.0)),
            risk_label=_safe_code(
                _enum_value(getattr(node, "risk_label", "UNKNOWN")),
                fallback="UNKNOWN",
            ),
            confidence=float(getattr(node, "confidence", 0.0)),
            uncertainty=float(getattr(node, "uncertainty", 1.0)),
            uncertainty_tier=str(getattr(node, "uncertainty_tier", "high")),
            anomaly_score=float(getattr(node, "anomaly_score", 0.0)),
            contributors=tuple(
                GraphContributorInput(
                    kind=_safe_code(
                        _enum_value(getattr(item, "kind", "structural")),
                        fallback="structural",
                    ),
                    name=_safe_identifier(
                        getattr(item, "name", "contributor"),
                        fallback="contributor",
                    ),
                    contribution=float(getattr(item, "contribution", 0.0)),
                    direction=_enum_value(getattr(item, "direction", "neutral")),
                    description=_safe_text(
                        getattr(item, "description", ""),
                        fallback="Graph contributor.",
                    ),
                )
                for item in (getattr(node, "contributors", ()) or ())
            ),
            neighbor_influence=tuple(
                GraphNeighborInput(
                    node_id=_safe_identifier(
                        getattr(item, "node_id", "neighbor"),
                        fallback="neighbor",
                    ),
                    delta=float(getattr(item, "delta", 0.0)),
                    description=_safe_text(
                        getattr(item, "description", ""),
                        fallback="Neighbour occlusion influence.",
                    ),
                )
                for item in (getattr(node, "neighbor_influence", ()) or ())
            ),
            explanation=_safe_text(
                getattr(node, "explanation", ""),
                fallback="Advisory graph risk assessment.",
                max_length=1_200,
            ),
            model_id=_safe_identifier(
                model.get("model_id", "graph-risk"), fallback="graph-risk"
            ),
            model_version=_safe_identifier(
                model.get("model_version", "1.0.0"), fallback="1.0.0"
            ),
            graph_schema_version=_safe_identifier(
                getattr(report, "schema_version", "1.0.0"), fallback="1.0.0"
            ),
        )


class GraphRelationshipExplanationInput(BaseModel):
    """Structured relationship risk evidence for the graph surface."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str = Field(min_length=1, max_length=96)
    snapshot_id: str = Field(min_length=1, max_length=160)
    edge_id: str = Field(min_length=1, max_length=160)
    edge_type: str = Field(default="unknown", max_length=64)
    source_id: str = Field(min_length=1, max_length=160)
    target_id: str = Field(min_length=1, max_length=160)
    risk_score: float = Field(ge=0.0, le=1.0)
    risk_label: str = Field(default="UNKNOWN", max_length=64)
    confidence: float = Field(ge=0.0, le=1.0)
    source_risk: float | None = Field(default=None, ge=0.0, le=1.0)
    target_risk: float | None = Field(default=None, ge=0.0, le=1.0)
    contributors: tuple[GraphContributorInput, ...] = ()
    explanation: str = Field(default="", max_length=1_200)
    model_id: str = Field(default="graph-risk", max_length=128)
    model_version: str = Field(default="1.0.0", max_length=64)
    graph_schema_version: str = Field(default="1.0.0", max_length=32)

    @classmethod
    def from_assessment(
        cls, report: Any, edge_id: str
    ) -> GraphRelationshipExplanationInput:
        edge = next(
            (
                item
                for item in (getattr(report, "relationships", ()) or ())
                if str(getattr(item, "edge_id", "")) == str(edge_id)
            ),
            None,
        )
        if edge is None:
            raise DecisionExplanationError(
                f"relationship {edge_id!r} is not present in this graph risk report"
            )
        model = getattr(report, "model", {}) or {}
        return cls(
            organization_id=_safe_identifier(
                getattr(report, "organization_id", "unknown"),
                fallback="unknown",
            ),
            snapshot_id=_safe_identifier(
                getattr(report, "snapshot_id", "unknown"),
                fallback="unknown",
            ),
            edge_id=_safe_identifier(edge_id, fallback="edge"),
            edge_type=_safe_code(
                _enum_value(getattr(edge, "edge_type", "unknown")),
                fallback="unknown",
            ),
            source_id=_safe_identifier(
                getattr(edge, "source_id", "source"), fallback="source"
            ),
            target_id=_safe_identifier(
                getattr(edge, "target_id", "target"), fallback="target"
            ),
            risk_score=float(getattr(edge, "risk_score", 0.0)),
            risk_label=_safe_code(
                _enum_value(getattr(edge, "risk_label", "UNKNOWN")),
                fallback="UNKNOWN",
            ),
            confidence=float(getattr(edge, "confidence", 0.0)),
            source_risk=getattr(edge, "source_risk", None),
            target_risk=getattr(edge, "target_risk", None),
            contributors=tuple(
                GraphContributorInput(
                    kind=_safe_code(
                        _enum_value(getattr(item, "kind", "relationship")),
                        fallback="relationship",
                    ),
                    name=_safe_identifier(
                        getattr(item, "name", "contributor"),
                        fallback="contributor",
                    ),
                    contribution=float(getattr(item, "contribution", 0.0)),
                    direction=_enum_value(getattr(item, "direction", "neutral")),
                    description=_safe_text(
                        getattr(item, "description", ""),
                        fallback="Relationship contributor.",
                    ),
                )
                for item in (getattr(edge, "contributors", ()) or ())
            ),
            explanation=_safe_text(
                getattr(edge, "explanation", ""),
                fallback="Advisory relationship risk assessment.",
                max_length=1_200,
            ),
            model_id=_safe_identifier(
                model.get("model_id", "graph-risk"), fallback="graph-risk"
            ),
            model_version=_safe_identifier(
                model.get("model_version", "1.0.0"), fallback="1.0.0"
            ),
            graph_schema_version=_safe_identifier(
                getattr(report, "schema_version", "1.0.0"), fallback="1.0.0"
            ),
        )


# ---------------------------------------------------------------------------
# Configuration, cache and version tracking
# ---------------------------------------------------------------------------


class DecisionExplainerConfig(BaseModel):
    """Policy for decision-level composition; changing it changes the cache key."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_seconds: float = Field(default=2.0, gt=0.0, le=120.0)
    top_k: int = Field(default=5, ge=1, le=50)
    max_evidence: int = Field(default=12, ge=1, le=100)
    cache_ttl_seconds: float = Field(default=300.0, gt=0.0, le=86_400.0)
    cache_max_entries: int = Field(default=256, ge=1, le=10_000)
    strict_timeout: bool = False
    include_visualizations: bool = True
    review_confidence_floor: float = Field(default=0.5, ge=0.0, le=1.0)
    causal_claim: Literal[False] = False

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class DecisionCacheStats(BaseModel):
    """Cache counters for observability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hits: int = Field(default=0, ge=0)
    misses: int = Field(default=0, ge=0)
    evictions: int = Field(default=0, ge=0)
    expirations: int = Field(default=0, ge=0)
    entries: int = Field(default=0, ge=0)
    capacity: int = Field(ge=1)


class DecisionExplanationCache:
    """Bounded LRU cache with per-entry TTL for composed explanations."""

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise DecisionExplanationError("max_entries must be positive")
        if ttl_seconds <= 0.0:
            raise DecisionExplanationError("ttl_seconds must be positive")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, DecisionExplanation]] = (
            OrderedDict()
        )
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0

    def key(
        self,
        *,
        kind: ExplanationKind,
        subject_id: str,
        source_hash: str,
        config: DecisionExplainerConfig,
    ) -> str:
        return sha256_bytes(
            canonical_json(
                {
                    "kind": kind.value,
                    "subject_id": subject_id,
                    "source_hash": source_hash,
                    "config": config.fingerprint(),
                }
            )
        )

    def get(self, key: str) -> DecisionExplanation | None:
        entry = self._entries.get(key)
        if entry is None:
            self._misses += 1
            return None
        stored_at, explanation = entry
        if self._clock() - stored_at > self.ttl_seconds:
            del self._entries[key]
            self._expirations += 1
            self._misses += 1
            return None
        self._entries.move_to_end(key)
        self._hits += 1
        return explanation

    def put(self, key: str, explanation: DecisionExplanation) -> None:
        self._entries[key] = (self._clock(), explanation)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
            self._evictions += 1

    def clear(self) -> None:
        self._entries.clear()

    def stats(self) -> DecisionCacheStats:
        return DecisionCacheStats(
            hits=self._hits,
            misses=self._misses,
            evictions=self._evictions,
            expirations=self._expirations,
            entries=len(self._entries),
            capacity=self.max_entries,
        )


class ExplanationVersionRecord(BaseModel):
    """One entry in the append-only explanation version history."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: UUID = Field(default_factory=uuid4)
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=64)
    kind: ExplanationKind
    schema_version: str
    method_version: str
    explanation_hash: str = Field(pattern=HASH_PATTERN)
    generated_at: datetime
    source_hash: str | None = None
    supersedes: str | None = Field(default=None, pattern=HASH_PATTERN)


class ExplanationVersionStore:
    """In-memory, bounded history of generated explanation versions.

    This is an observability aid, not an audit ledger. Durable audit records
    belong to the security audit path, not to the ML engine.
    """

    def __init__(self, *, max_records_per_key: int = 32) -> None:
        if max_records_per_key < 1:
            raise DecisionExplanationError("max_records_per_key must be positive")
        self.max_records_per_key = max_records_per_key
        self._records: dict[
            tuple[str, str, ExplanationKind], list[ExplanationVersionRecord]
        ] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(
        model_id: str, model_version: str, kind: ExplanationKind
    ) -> tuple[str, str, ExplanationKind]:
        return (model_id, model_version, kind)

    def record(
        self,
        explanation: DecisionExplanation,
        *,
        source_hash: str | None = None,
    ) -> ExplanationVersionRecord:
        model_id = explanation.model_id or "unattributed"
        model_version = explanation.model_version or "unversioned"
        key = self._key(model_id, model_version, explanation.kind)
        with self._lock:
            history = self._records.setdefault(key, [])
            previous = history[-1].explanation_hash if history else None
            record = ExplanationVersionRecord(
                model_id=model_id,
                model_version=model_version,
                kind=explanation.kind,
                schema_version=explanation.schema_version,
                method_version=explanation.method_version,
                explanation_hash=explanation.explanation_hash,
                generated_at=explanation.generated_at,
                source_hash=source_hash,
                supersedes=previous,
            )
            history.append(record)
            if len(history) > self.max_records_per_key:
                del history[: len(history) - self.max_records_per_key]
            return record

    def history(
        self, model_id: str, model_version: str, kind: ExplanationKind
    ) -> tuple[ExplanationVersionRecord, ...]:
        with self._lock:
            return tuple(self._records.get(self._key(model_id, model_version, kind), ()))

    def latest(
        self, model_id: str, model_version: str, kind: ExplanationKind
    ) -> ExplanationVersionRecord | None:
        history = self.history(model_id, model_version, kind)
        return history[-1] if history else None

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "keys": len(self._records),
                "records": sum(len(items) for items in self._records.values()),
            }


class _Budget:
    """Monotonic composition deadline with an injectable clock for tests."""

    def __init__(self, seconds: float, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._end = clock() + seconds

    @property
    def expired(self) -> bool:
        return self._clock() >= self._end


def _uncertainty_summary(
    *,
    confidence: float,
    coverage: float,
    components: Mapping[str, float],
    reasons: Sequence[str],
    interpretation: str,
) -> UncertaintySummary:
    bounded_confidence = _clip(confidence, 0.0, 1.0)
    bounded_coverage = _clip(coverage, 0.0, 1.0)
    score = _clip(1.0 - bounded_confidence)
    return UncertaintySummary(
        score=score,
        tier=_tier(score),
        confidence=bounded_confidence,
        confidence_tier=_tier(bounded_confidence),
        coverage=bounded_coverage,
        components={
            name: _clip(float(value)) for name, value in components.items()
        },
        reasons=tuple(_safe_code(item, fallback="reason_withheld") for item in reasons),
        interpretation=_safe_text(
            interpretation, fallback="Confidence summary unavailable.", max_length=512
        ),
    )


def _evidence_share(values: Sequence[float]) -> list[float]:
    total = float(np.abs(np.asarray(values, dtype=np.float64)).sum())
    if total <= 0.0:
        return [0.0 for _ in values]
    return [float(abs(value) / total) for value in values]


def _waterfall(evidence: Sequence[EvidenceItem], *, title: str) -> VisualizationPayload:
    running = 0.0
    rows: list[dict[str, float | int | str | bool]] = []
    for item in sorted(
        (entry for entry in evidence if entry.available), key=lambda entry: entry.rank
    ):
        running += item.contribution
        rows.append(
            {
                "label": item.label,
                "contribution": round(item.contribution, 6),
                "cumulative": round(running, 6),
                "direction": item.direction,
                "bucket": item.value_bucket.value,
            }
        )
    return VisualizationPayload(
        chart="waterfall",
        title=title,
        series=tuple(rows),
        notes=("Cumulative steps are associations, not causal effects.",),
    )


def _bars(evidence: Sequence[EvidenceItem], *, title: str) -> VisualizationPayload:
    rows = [
        {
            "label": item.label,
            "value": round(item.abs_contribution, 6),
            "share": round(item.share, 6),
            "direction": item.direction,
            "rank": item.rank,
        }
        for item in sorted(
            (entry for entry in evidence if entry.available),
            key=lambda entry: entry.rank,
        )
    ]
    return VisualizationPayload(
        chart="bars",
        title=title,
        series=tuple(rows),
        notes=("Bars rank the evidence supplied to this explanation.",),
    )


def _evidence_table(
    evidence: Sequence[EvidenceItem], *, title: str
) -> VisualizationPayload:
    rows = [
        {
            "label": item.label,
            "kind": item.kind.value,
            "contribution": round(item.contribution, 6),
            "share": round(item.share, 6),
            "direction": item.direction,
            "confidence": round(item.confidence, 6),
            "rank": item.rank,
            "available": item.available,
        }
        for item in sorted(evidence, key=lambda entry: entry.rank)
    ]
    return VisualizationPayload(
        chart="evidence_table",
        title=title,
        series=tuple(rows),
        notes=("Unavailable evidence is retained so coverage is visible.",),
    )


# ---------------------------------------------------------------------------
# Decision explainer
# ---------------------------------------------------------------------------


class DecisionExplainer:
    """Compose versioned, cached and budget-bounded decision explanations."""

    def __init__(
        self,
        *,
        config: DecisionExplainerConfig | None = None,
        cache: DecisionExplanationCache | None = None,
        version_store: ExplanationVersionStore | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or DecisionExplainerConfig()
        self._clock = clock
        self.cache = cache or DecisionExplanationCache(
            max_entries=self.config.cache_max_entries,
            ttl_seconds=self.config.cache_ttl_seconds,
            clock=clock,
        )
        self.version_store = version_store or ExplanationVersionStore()

    # -- shared plumbing -------------------------------------------------

    def _cache_key(
        self, kind: ExplanationKind, subject_id: str, source_hash: str
    ) -> str:
        return self.cache.key(
            kind=kind,
            subject_id=subject_id,
            source_hash=source_hash,
            config=self.config,
        )

    def _cached(self, key: str) -> DecisionExplanation | None:
        cached = self.cache.get(key)
        if cached is None:
            return None
        return cached.model_copy(update={"cache_hit": True, "elapsed_ms": 0.0})

    def _started(self) -> tuple[float, _Budget]:
        return time.perf_counter(), _Budget(self.config.max_seconds, self._clock)

    def _enforce(self, deadline: _Budget, stage: str) -> bool:
        if not deadline.expired:
            return False
        if self.config.strict_timeout:
            raise DecisionExplanationTimeout(
                f"explanation budget exhausted during {stage}", stage=stage
            )
        return True

    def _degrade_for_timeout(
        self, explanation: DecisionExplanation, *, stage: str
    ) -> DecisionExplanation:
        uncertainty = explanation.uncertainty
        confidence = _clip(uncertainty.confidence - 0.20, 0.05, 1.0)
        updated_uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=min(uncertainty.coverage, 0.5),
            components={
                **uncertainty.components,
                "timeout": 0.20,
            },
            reasons=(*uncertainty.reasons, f"timeout_{stage}"),
            interpretation=(
                "The explanation composition budget was exhausted; confidence "
                "is reduced and the payload is marked degraded."
            ),
        )
        summary = explanation.summary.model_copy(
            update={
                "review_recommended": True,
                "caveats": (
                    *explanation.summary.caveats,
                    "Explanation generation exceeded its time budget.",
                ),
            }
        )
        return explanation.model_copy(
            update={
                "uncertainty": updated_uncertainty,
                "summary": summary,
                "degraded": True,
                "timeout_reached": True,
            }
        ).with_hash()

    def _complete(
        self,
        explanation: DecisionExplanation,
        *,
        started: float,
        deadline: _Budget,
        stage: str,
        cache_key: str,
        source_hash: str,
    ) -> DecisionExplanation:
        timed_out = self._enforce(deadline, stage)
        if timed_out:
            explanation = self._degrade_for_timeout(explanation, stage=stage)
        elapsed_ms = (time.perf_counter() - started) * 1_000.0
        final = explanation.model_copy(update={"elapsed_ms": elapsed_ms}).with_hash()
        self.cache.put(cache_key, final)
        self.version_store.record(final, source_hash=source_hash)
        return final

    def _visualizations(
        self,
        evidence: Sequence[EvidenceItem],
        *,
        subject: str,
        graph: bool = False,
    ) -> tuple[VisualizationPayload, ...]:
        if not self.config.include_visualizations:
            return ()
        charts: list[VisualizationPayload] = [
            _bars(evidence, title=f"Ranked evidence: {subject}"),
            _evidence_table(evidence, title=f"Evidence table: {subject}"),
        ]
        if any(item.available and item.contribution != 0.0 for item in evidence):
            charts.insert(0, _waterfall(evidence, title=f"Cumulative attribution: {subject}"))
        if graph:
            rows = [
                {
                    "label": item.label,
                    "kind": item.kind.value,
                    "contribution": round(item.contribution, 6),
                    "direction": item.direction,
                }
                for item in evidence
                if item.available
            ]
            charts.append(
                VisualizationPayload(
                    chart="graph_evidence",
                    title=f"Graph evidence: {subject}",
                    series=tuple(rows),
                    notes=("Graph evidence is advisory and cannot change access.",),
                )
            )
        return tuple(charts)

    # -- global explanations --------------------------------------------

    def explain_global_importance(
        self,
        report: ImportanceReport,
        *,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Turn a global importance report into a decision explanation."""
        subject = subject_id or f"{report.model_id}:{report.model_version}:global"
        source_hash = report.report_hash
        key = self._cache_key(ExplanationKind.GLOBAL_MODEL, subject, source_hash)
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "global_importance")

        method_confidence = {
            ImportanceMethod.PERMUTATION: 0.80,
            ImportanceMethod.MEAN_ABS_SHAP: 0.85,
            ImportanceMethod.LINEAR_COEFFICIENT: 1.00,
            ImportanceMethod.OCCLUSION: 0.55,
        }[report.method]
        stability = (
            report.stability.mean_pairwise_spearman
            if report.stability.available
            and report.stability.mean_pairwise_spearman is not None
            else 0.5
        )
        fidelity = (
            report.fidelity.fidelity_ratio
            if report.fidelity.available and report.fidelity.fidelity_ratio is not None
            else None
        )
        fidelity_factor = (
            1.0 if fidelity is None else _clip(fidelity / 2.0, 0.0, 1.0)
        )
        coverage = 0.6
        if report.stability.available:
            coverage += 0.2
        if report.fidelity.available:
            coverage += 0.2
        confidence = _clip(
            0.45 * method_confidence
            + 0.35 * max(0.0, stability)
            + 0.20 * fidelity_factor,
            0.05,
            0.99,
        )
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=coverage,
            components={
                "method_approximation": 1.0 - method_confidence,
                "rank_instability": 1.0 - max(0.0, stability),
                "fidelity_weakness": 1.0 - fidelity_factor,
            },
            reasons=(
                ("rank_instability",)
                if stability < 0.8
                else ()
            )
            + (("fidelity_not_measured",) if fidelity is None else ()),
            interpretation=(
                "Confidence reflects the importance method, measured rank "
                "stability and the deletion-fidelity ratio."
            ),
        )
        ordered = sorted(report.features, key=lambda item: item.rank)[
            : self.config.max_evidence
        ]
        evidence = tuple(
            EvidenceItem(
                evidence_id=f"global:{item.rank}:{_safe_identifier(item.feature, fallback='feature')}",
                kind=EvidenceKind.GLOBAL_IMPORTANCE,
                label=_safe_identifier(item.feature, fallback="feature"),
                contribution=float(item.importance),
                abs_contribution=float(abs(item.importance)),
                share=float(item.share),
                direction=item.direction,
                confidence=confidence
                * max(0.5, 1.0 - (item.rank - 1) / max(1, len(ordered))),
                rank=item.rank,
                description=(
                    f"Ranked #{item.rank} with {item.share:.0%} of measured "
                    f"global importance; it {item.direction} the model output."
                ),
            )
            for item in ordered
        )
        top = evidence[0] if evidence else None
        top_factors = tuple(item.label for item in evidence[: self.config.top_k])
        review = confidence < self.config.review_confidence_floor or (
            fidelity is not None and fidelity < 1.0
        )
        headline = f"Global model explanation: {report.model_id} {report.model_version}"
        narrative = (
            f"The global ranking uses {report.method.value} importance over the "
            f"supplied background. The most influential feature is "
            f"{top.label if top else 'unavailable'} "
            f"({top.share:.0%} of measured importance). Rank stability is "
            f"{stability:.2f} and explanation confidence is "
            f"{uncertainty.confidence:.2f}. These are associations, not causal "
            "effects."
        )
        summary = HumanSummary(
            headline=headline,
            narrative=narrative,
            top_factors=top_factors,
            review_recommended=review,
            caveats=(
                "Global importance describes this model over this background.",
                "It does not state what would happen if a feature changed.",
            ),
        )
        explanation = DecisionExplanation(
            kind=ExplanationKind.GLOBAL_MODEL,
            subject_id=subject,
            model_id=report.model_id,
            model_version=report.model_version,
            target_label=report.target_label,
            score=report.baseline_score,
            baseline_score=None,
            score_direction="unknown",
            evidence=evidence,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(evidence, subject=subject),
            provenance={
                "source_hash": report.report_hash,
                "importance_schema_version": report.schema_version,
                "importance_method": report.method.value,
                "seed": str(report.seed),
            },
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self._complete(
            explanation,
            started=started,
            deadline=deadline,
            stage="global_importance",
            cache_key=key,
            source_hash=source_hash,
        )

    # -- local explanations ---------------------------------------------

    def explain_local_prediction(
        self,
        explanation: LocalExplanation,
        *,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Turn a local attribution into a decision explanation."""
        subject = subject_id or (
            f"{explanation.model_id}:{explanation.model_version}:"
            f"{explanation.explanation_id}"
        )
        source_hash = explanation.explanation_hash
        key = self._cache_key(ExplanationKind.LOCAL_PREDICTION, subject, source_hash)
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "local_prediction")

        method_confidence = {
            AttributionMethod.EXACT_SHAPLEY: 1.00,
            AttributionMethod.LINEAR_ADDITIVE: 1.00,
            AttributionMethod.KERNEL_SHAP: 0.85,
            AttributionMethod.INTEGRATED_GRADIENTS: 0.90,
            AttributionMethod.OCCLUSION: 0.60,
        }[explanation.method]
        gap = abs(explanation.target_score - explanation.baseline_score)
        additivity_ratio = explanation.additivity_error / max(gap, 1e-9)
        additivity_penalty = _clip(additivity_ratio, 0.0, 0.5)
        if explanation.method in {
            AttributionMethod.LINEAR_ADDITIVE,
            AttributionMethod.INTEGRATED_GRADIENTS,
        }:
            # These methods do not estimate the value function from a background
            # sample; the background only supplies display buckets.
            background_factor = 1.0
        else:
            background_factor = 0.7 + 0.3 * _clip(
                math.log1p(explanation.background_size) / math.log1p(64),
                0.0,
                1.0,
            )
        degradation = 0.25 if explanation.degraded else 0.0
        timeout_penalty = 0.20 if explanation.timeout_reached else 0.0
        confidence = _clip(
            method_confidence
            * (1.0 - additivity_penalty)
            * background_factor
            * (1.0 - degradation)
            * (1.0 - timeout_penalty),
            0.05,
            0.99,
        )
        coverage = _clip(
            1.0
            - (0.5 if explanation.degraded else 0.0)
            - (0.3 if explanation.timeout_reached else 0.0),
            0.1,
            1.0,
        )
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=coverage,
            components={
                "method_approximation": 1.0 - method_confidence,
                "additivity_error": additivity_penalty,
                "background_limited": 1.0 - background_factor,
                "degraded_fallback": degradation,
                "timeout": timeout_penalty,
            },
            reasons=(
                (("degraded_fallback",) if explanation.degraded else ())
                + (("timeout",) if explanation.timeout_reached else ())
                + (("additivity_error",) if additivity_penalty > 0.05 else ())
            ),
            interpretation=(
                "Confidence reflects the attribution method, additivity error, "
                "background size and any degraded fallback."
            ),
        )
        ordered = sorted(explanation.attributions, key=lambda item: item.rank)[
            : self.config.max_evidence
        ]
        evidence = tuple(
            EvidenceItem(
                evidence_id=f"local:{item.rank}:{_safe_identifier(item.feature, fallback='feature')}",
                kind=EvidenceKind.FEATURE_ATTRIBUTION,
                label=_safe_identifier(item.feature, fallback="feature"),
                contribution=float(item.contribution),
                abs_contribution=float(item.abs_contribution),
                share=float(item.share),
                direction=item.direction,
                confidence=confidence
                * max(0.5, 1.0 - (item.rank - 1) / max(1, len(ordered))),
                rank=item.rank,
                value_bucket=item.value_bucket,
                description=(
                    f"Contributes {item.contribution:+.4f} to the score "
                    f"({item.share:.0%} of absolute attribution); the value is "
                    f"in the {item.value_bucket.value} range."
                ),
            )
            for item in ordered
        )
        top = evidence[0] if evidence else None
        review = (
            explanation.degraded
            or explanation.timeout_reached
            or confidence < self.config.review_confidence_floor
        )
        direction = _direction(explanation.target_score - explanation.baseline_score)
        summary = HumanSummary(
            headline=(
                f"Local prediction explanation: {explanation.target_label}"
            ),
            narrative=(
                f"The model assigned {explanation.target_score:.4f} to "
                f"{explanation.target_label}, compared with a background "
                f"baseline of {explanation.baseline_score:.4f}. The largest "
                f"attribution was {top.label if top else 'unavailable'} "
                f"({top.direction if top else 'neutral'}, "
                f"{top.share if top else 0.0:.0%}). Explanation confidence is "
                f"{uncertainty.confidence_tier.value} "
                f"({uncertainty.confidence:.2f}). Values are statistical "
                "associations, not causal effects."
            ),
            top_factors=tuple(item.label for item in evidence[: self.config.top_k]),
            review_recommended=review,
            caveats=(
                "Attributions depend on the background distribution.",
                "A contribution is not a permission or a causal claim.",
            ),
        )
        explanation_model = DecisionExplanation(
            kind=ExplanationKind.LOCAL_PREDICTION,
            subject_id=subject,
            model_id=explanation.model_id,
            model_version=explanation.model_version,
            target_label=explanation.target_label,
            score=explanation.target_score,
            baseline_score=explanation.baseline_score,
            score_direction=direction,
            evidence=evidence,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(evidence, subject=subject),
            provenance={
                "source_hash": explanation.explanation_hash,
                "attribution_schema_version": explanation.schema_version,
                "attribution_method": explanation.method.value,
                "seed": str(explanation.seed),
                "background_size": str(explanation.background_size),
            },
            degraded=timed_out or explanation.degraded,
            timeout_reached=timed_out or explanation.timeout_reached,
        ).with_hash()
        return self._complete(
            explanation_model,
            started=started,
            deadline=deadline,
            stage="local_prediction",
            cache_key=key,
            source_hash=source_hash,
        )

    def explain_integrated_gradients(
        self,
        *,
        model_id: str,
        model_version: str,
        feature_names: Sequence[str],
        score_fn: Callable[[np.ndarray], np.ndarray],
        gradient_fn: Callable[[np.ndarray], np.ndarray],
        instance: Sequence[float],
        baseline: Sequence[float],
        target_label: str,
        steps: int = 64,
        background: Sequence[Sequence[float]] | np.ndarray | None = None,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Compute an integrated-gradient explanation for a differentiable model.

        The path integral is appropriate when gradients are available and the
        baseline is meaningful. The completeness residual is reported rather
        than hidden.
        """
        values = np.asarray(list(instance), dtype=np.float64)
        start = np.asarray(list(baseline), dtype=np.float64)
        names = tuple(feature_names)
        if values.ndim != 1 or start.ndim != 1:
            raise DecisionExplanationError("instance and baseline must be 1-D")
        if values.size != start.size or values.size != len(names):
            raise DecisionExplanationError(
                "instance, baseline and feature_names must have equal length"
            )
        if not np.all(np.isfinite(values)) or not np.all(np.isfinite(start)):
            raise DecisionExplanationError("instance and baseline must be finite")
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "integrated_gradients")
        attribution, diagnostics = integrated_gradients(
            gradient_fn, values, start, steps=steps
        )
        target_score = float(
            np.asarray(score_fn(values.reshape(1, -1)), dtype=np.float64).reshape(-1)[0]
        )
        baseline_score = float(
            np.asarray(score_fn(start.reshape(1, -1)), dtype=np.float64).reshape(-1)[0]
        )
        additivity_error = abs(
            float(attribution.sum()) - (target_score - baseline_score)
        )
        if background is not None:
            background_matrix = np.asarray(background, dtype=np.float64)
            if background_matrix.ndim != 2 or background_matrix.shape[1] != values.size:
                raise DecisionExplanationError(
                    "background width must match the instance"
                )
            means = background_matrix.mean(axis=0)
            scales = background_matrix.std(axis=0)
            scales = np.where(scales <= 1e-12, 1.0, scales)
            z_scores = (values - means) / scales
            buckets = tuple(
                ValueBucket.LOW
                if z_score <= -1.0
                else (
                    ValueBucket.HIGH
                    if z_score >= 1.0
                    else ValueBucket.TYPICAL
                )
                for z_score in z_scores.tolist()
            )
            background_size = int(background_matrix.shape[0])
        else:
            buckets = tuple(ValueBucket.UNKNOWN for _ in names)
            background_size = 1
        total_abs = float(np.abs(attribution).sum())
        order = np.argsort(-np.abs(attribution), kind="stable")
        ranks = {int(index): position + 1 for position, index in enumerate(order)}
        attributions = tuple(
            FeatureAttribution(
                feature=names[index],
                contribution=float(attribution[index]),
                abs_contribution=float(abs(attribution[index])),
                share=(
                    float(abs(attribution[index]) / total_abs)
                    if total_abs > 0.0
                    else 0.0
                ),
                direction=_direction(float(attribution[index])),
                value_bucket=buckets[index],
                rank=ranks[index],
            )
            for index in range(values.size)
        )
        local = LocalExplanation(
            model_id=model_id,
            model_version=model_version,
            feature_names=names,
            target_label=target_label,
            target_score=target_score,
            baseline_score=baseline_score,
            attributions=attributions,
            method=AttributionMethod.INTEGRATED_GRADIENTS,
            method_notes=(
                "Midpoint path integral from the supplied baseline to the instance.",
                "Completeness residual is reported as additivity_error.",
            ),
            diagnostics=diagnostics,
            additivity_error=additivity_error,
            n_model_evaluations=max(2, steps + 2),
            elapsed_ms=(time.perf_counter() - started) * 1_000.0,
            background_size=background_size,
            seed=0,
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self.explain_local_prediction(local, subject_id=subject_id)

    # -- detector explanations ------------------------------------------

    def explain_detector_contributions(
        self,
        assessment: DetectorExplanationInput | Any,
        *,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Explain how configured detectors contributed to an aggregate score."""
        active = (
            assessment
            if isinstance(assessment, DetectorExplanationInput)
            else DetectorExplanationInput.from_hybrid_assessment(assessment)
        )
        subject = subject_id or active.subject_id
        source_hash = sha256_bytes(
            canonical_json(active.model_dump(mode="json"))
        )
        key = self._cache_key(
            ExplanationKind.DETECTOR_CONTRIBUTIONS, subject, source_hash
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "detector_contributions")

        usable = [item for item in active.contributions if item.status == "ok"]
        unavailable = [
            item for item in active.contributions if item.status != "ok"
        ]
        raw_contributions = [
            float(
                item.contribution
                if item.contribution is not None
                else (item.effective_weight * (item.risk or 0.0))
            )
            for item in usable
        ]
        shares = _evidence_share(raw_contributions)
        order = sorted(
            range(len(usable)),
            key=lambda index: (-raw_contributions[index], usable[index].detector_id),
        )
        evidence_rows: list[EvidenceItem] = []
        for rank, index in enumerate(order, start=1):
            item = usable[index]
            evidence_rows.append(
                EvidenceItem(
                    evidence_id=f"detector:{rank}:{_safe_identifier(item.detector_id, fallback='detector')}",
                    kind=EvidenceKind.DETECTOR,
                    label=_safe_identifier(item.detector_id, fallback="detector"),
                    contribution=raw_contributions[index],
                    abs_contribution=abs(raw_contributions[index]),
                    share=shares[index],
                    direction="increases" if raw_contributions[index] > 0 else "neutral",
                    confidence=float(item.confidence or 0.0),
                    rank=rank,
                    description=(
                        f"{item.kind} detector reported risk "
                        f"{float(item.risk or 0.0):.4f} at confidence "
                        f"{float(item.confidence or 0.0):.2f}; configured weight "
                        f"{item.configured_weight:.2f}, effective weight "
                        f"{item.effective_weight:.2f}."
                    ),
                )
            )
        next_rank = len(evidence_rows) + 1
        for item in sorted(unavailable, key=lambda entry: entry.detector_id):
            evidence_rows.append(
                EvidenceItem(
                    evidence_id=f"detector:{next_rank}:{_safe_identifier(item.detector_id, fallback='detector')}",
                    kind=EvidenceKind.DETECTOR,
                    label=_safe_identifier(item.detector_id, fallback="detector"),
                    contribution=0.0,
                    abs_contribution=0.0,
                    share=0.0,
                    direction="neutral",
                    confidence=0.0,
                    rank=next_rank,
                    available=False,
                    description=(
                        f"Detector status is {item.status}; it supplied no usable "
                        "evidence and was excluded from the aggregate."
                    ),
                )
            )
            next_rank += 1
        evidence = tuple(evidence_rows[: self.config.max_evidence])
        unavailable_count = len(unavailable)
        unavailable_fraction = (
            unavailable_count / len(active.contributions)
            if active.contributions
            else 1.0
        )
        disagreement = float(active.disagreement or 0.0)
        reported_uncertainty = float(active.uncertainty_score or 0.0)
        confidence = _clip(
            active.overall_confidence
            * (0.5 + 0.5 * active.coverage)
            * (0.8 if not active.evidence_sufficient else 1.0)
            * (1.0 - 0.15 * disagreement),
            0.05,
            0.99,
        )
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=active.coverage,
            components={
                "reported_uncertainty": reported_uncertainty,
                "detector_disagreement": disagreement,
                "evidence_coverage": 1.0 - active.coverage,
                "unavailable_detectors": unavailable_fraction,
            },
            reasons=(
                (("detector_disagreement",) if disagreement > 0.2 else ())
                + (("low_coverage",) if active.coverage < 0.5 else ())
                + (("unavailable_detector",) if unavailable_count else ())
                + (("insufficient_evidence",) if not active.evidence_sufficient else ())
            ),
            interpretation=(
                "Confidence combines detector confidence, evidence coverage, "
                "disagreement and unavailable detectors. It is not a measure of "
                "whether the aggregate label is correct."
            ),
        )
        top = evidence[0] if evidence else None
        review = (
            active.label in {"SUSPICIOUS", "HIGH_RISK", "UNKNOWN"}
            or not active.evidence_sufficient
            or confidence < self.config.review_confidence_floor
            or unavailable_count > 0
        )
        summary = HumanSummary(
            headline=f"Detector contributions: {active.label}",
            narrative=(
                f"The ensemble assigned {active.label} with risk "
                f"{active.overall_risk if active.overall_risk is not None else 'unavailable'} "
                f"at confidence {active.overall_confidence:.2f} and coverage "
                f"{active.coverage:.2f}. The largest usable contribution came "
                f"from {top.label if top else 'no detector'} "
                f"({top.share if top else 0.0:.0%} of measured contribution). "
                f"{unavailable_count} of {len(active.contributions)} configured "
                f"detectors were unavailable. Uncertainty is "
                f"{uncertainty.tier.value}."
            ),
            top_factors=tuple(item.label for item in evidence[: self.config.top_k]),
            review_recommended=review,
            caveats=(
                "Detector weights and contributions are advisory.",
                "An unavailable detector is not evidence of benign activity.",
            ),
        )
        explanation = DecisionExplanation(
            kind=ExplanationKind.DETECTOR_CONTRIBUTIONS,
            subject_id=subject,
            model_id=active.model_id,
            model_version=active.model_version,
            target_label=active.label,
            score=active.overall_risk,
            baseline_score=None,
            score_direction=(
                "increases" if (active.overall_risk or 0.0) > 0.0 else "unknown"
            ),
            evidence=evidence,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(evidence, subject=subject),
            provenance={
                "source_hash": source_hash,
                "detector_count": str(len(active.contributions)),
                "usable_detector_count": str(len(usable)),
                "unavailable_detector_count": str(unavailable_count),
            },
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self._complete(
            explanation,
            started=started,
            deadline=deadline,
            stage="detector_contributions",
            cache_key=key,
            source_hash=source_hash,
        )

    # -- behavioural explanations ---------------------------------------

    def explain_behavioral_anomaly(
        self,
        evidence: BehavioralAnomalyInput,
        *,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Explain a behavioural anomaly score from label-free deviations."""
        subject = subject_id or evidence.subject_id
        source_hash = sha256_bytes(
            canonical_json(evidence.model_dump(mode="json"))
        )
        key = self._cache_key(
            ExplanationKind.BEHAVIORAL_ANOMALY, subject, source_hash
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "behavioral_anomaly")

        contributions = [
            abs(item.deviation) * item.weight for item in evidence.signals
        ]
        shares = _evidence_share(contributions)
        order = sorted(
            range(len(evidence.signals)),
            key=lambda index: (-contributions[index], evidence.signals[index].signal),
        )
        rows: list[EvidenceItem] = []
        for rank, index in enumerate(order, start=1):
            signal = evidence.signals[index]
            rows.append(
                EvidenceItem(
                    evidence_id=f"behavioral:{rank}:{_safe_identifier(signal.signal, fallback='signal')}",
                    kind=EvidenceKind.BEHAVIORAL_SIGNAL,
                    label=_safe_identifier(signal.signal, fallback="signal"),
                    contribution=float(contributions[index]),
                    abs_contribution=float(abs(contributions[index])),
                    share=shares[index],
                    direction=_direction(signal.deviation),
                    confidence=_clip(
                        0.5 + 0.5 * min(1.0, abs(signal.deviation) / 3.0),
                        0.05,
                        0.99,
                    ),
                    rank=rank,
                    description=_safe_text(
                        signal.description
                        or (
                            f"Deviation {signal.deviation:+.2f} with weight "
                            f"{signal.weight:.2f}."
                        ),
                        fallback="Behavioural deviation signal.",
                    ),
                )
            )
        evidence_items = tuple(rows[: self.config.max_evidence])
        signal_factor = _clip(len(evidence.signals) / 3.0, 0.0, 1.0)
        threshold = max(evidence.review_threshold, 1.0 - evidence.review_threshold, 1e-9)
        margin = _clip(
            abs(evidence.anomaly_score - evidence.review_threshold) / threshold,
            0.0,
            1.0,
        )
        mean_strength = (
            float(np.mean([min(1.0, value) for value in contributions]))
            if contributions
            else 0.0
        )
        confidence = _clip(
            0.35 * signal_factor + 0.35 * margin + 0.30 * mean_strength,
            0.05,
            0.99,
        )
        coverage = _clip(len(evidence.signals) / 3.0, 0.0, 1.0)
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=coverage,
            components={
                "signal_coverage": 1.0 - coverage,
                "threshold_margin": 1.0 - margin,
                "deviation_strength": 1.0 - mean_strength,
                "short_window": 0.2 if evidence.window_size < 10 else 0.0,
            },
            reasons=(
                (("few_signals",) if len(evidence.signals) < 2 else ())
                + (("short_window",) if evidence.window_size < 10 else ())
                + (
                    ("near_review_threshold",)
                    if margin < 0.2
                    else ()
                )
            ),
            interpretation=(
                "Confidence reflects the number of deviation signals, the "
                "distance from the review threshold and the strength of the "
                "deviations. It does not assert malicious intent."
            ),
        )
        top = evidence_items[0] if evidence_items else None
        review = (
            evidence.anomaly_score >= evidence.review_threshold
            or confidence < self.config.review_confidence_floor
        )
        summary = HumanSummary(
            headline="Behavioural anomaly explanation",
            narrative=(
                f"The anomaly score is {evidence.anomaly_score:.4f} against a "
                f"review threshold of {evidence.review_threshold:.4f}. The "
                f"largest deviation was {top.label if top else 'no signal'} "
                f"({top.direction if top else 'neutral'}, "
                f"{top.share if top else 0.0:.0%} of measured deviation) over a "
                f"window of {evidence.window_size}. Explanation confidence is "
                f"{uncertainty.confidence:.2f}. This is a behavioural "
                "association, not proof of malicious intent."
            ),
            top_factors=tuple(
                item.label for item in evidence_items[: self.config.top_k]
            ),
            review_recommended=review,
            caveats=(
                "A deviation from a synthetic baseline is not an attack label.",
                "Behavioural evidence cannot grant or deny a permission.",
            ),
        )
        explanation = DecisionExplanation(
            kind=ExplanationKind.BEHAVIORAL_ANOMALY,
            subject_id=subject,
            model_id=evidence.model_id,
            model_version=evidence.model_version,
            target_label="BEHAVIORAL_ANOMALY",
            score=evidence.anomaly_score,
            baseline_score=evidence.review_threshold,
            score_direction=(
                "increases"
                if evidence.anomaly_score >= evidence.review_threshold
                else "neutral"
            ),
            evidence=evidence_items,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(evidence_items, subject=subject),
            provenance={
                "source_hash": source_hash,
                "window_size": str(evidence.window_size),
                "sequence_length": str(evidence.sequence_length),
                "baseline": _safe_text(
                    evidence.baseline_description,
                    fallback="synthetic baseline",
                    max_length=160,
                ),
            },
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self._complete(
            explanation,
            started=started,
            deadline=deadline,
            stage="behavioral_anomaly",
            cache_key=key,
            source_hash=source_hash,
        )

    # -- graph explanations ---------------------------------------------

    def explain_graph_node(
        self,
        evidence: GraphNodeExplanationInput | Any,
        *,
        node_id: str | None = None,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Explain one graph node's advisory risk assessment."""
        active = (
            evidence
            if isinstance(evidence, GraphNodeExplanationInput)
            else GraphNodeExplanationInput.from_assessment(evidence, node_id or "")
        )
        subject = subject_id or f"{active.organization_id}:{active.snapshot_id}:{active.node_id}"
        source_hash = sha256_bytes(canonical_json(active.model_dump(mode="json")))
        key = self._cache_key(ExplanationKind.GRAPH_NODE_RISK, subject, source_hash)
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "graph_node")

        raw_values: list[float] = []
        kinds: list[EvidenceKind] = []
        labels: list[str] = []
        descriptions: list[str] = []
        directions: list[Literal["increases", "decreases", "neutral"]] = []
        buckets: list[ValueBucket] = []
        for item in active.contributors:
            raw_values.append(float(item.contribution))
            kinds.append(
                EvidenceKind.FEATURE_ATTRIBUTION
                if item.kind == "model_feature"
                else EvidenceKind.GRAPH_STRUCTURE
            )
            labels.append(_safe_identifier(item.name, fallback="contributor"))
            descriptions.append(
                _safe_text(
                    item.description or "Graph risk contributor.",
                    fallback="Graph risk contributor.",
                )
            )
            directions.append(item.direction)
            buckets.append(ValueBucket.UNKNOWN)
        for item in active.neighbor_influence:
            raw_values.append(float(item.delta))
            kinds.append(EvidenceKind.GRAPH_NEIGHBOR)
            labels.append(_safe_identifier(item.node_id, fallback="neighbor"))
            descriptions.append(
                _safe_text(
                    item.description or "Neighbour occlusion influence.",
                    fallback="Neighbour occlusion influence.",
                )
            )
            directions.append(_direction(item.delta))
            buckets.append(ValueBucket.UNKNOWN)
        shares = _evidence_share(raw_values)
        order = sorted(
            range(len(raw_values)),
            key=lambda index: (-abs(raw_values[index]), labels[index]),
        )
        rows = tuple(
            EvidenceItem(
                evidence_id=f"graph:{rank}:{labels[index]}",
                kind=kinds[index],
                label=labels[index],
                contribution=raw_values[index],
                abs_contribution=abs(raw_values[index]),
                share=shares[index],
                direction=directions[index],
                confidence=_clip(
                    active.confidence
                    * max(0.5, 1.0 - (rank - 1) / max(1, len(order))),
                    0.05,
                    0.99,
                ),
                rank=rank,
                value_bucket=buckets[index],
                description=descriptions[index],
            )
            for rank, index in enumerate(order[: self.config.max_evidence], start=1)
        )
        coverage = 1.0 if active.contributors else 0.5
        confidence = _clip(
            active.confidence
            * (0.7 + 0.3 * coverage)
            * (1.0 - 0.5 * active.uncertainty),
            0.05,
            0.99,
        )
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=coverage,
            components={
                "model_uncertainty": active.uncertainty,
                "evidence_coverage": 1.0 - coverage,
                "anomaly_strength": 1.0 - active.anomaly_score,
            },
            reasons=(
                (("high_model_uncertainty",) if active.uncertainty > 0.5 else ())
                + (("no_contributors",) if not active.contributors else ())
            ),
            interpretation=(
                "Confidence combines the graph model's reported confidence and "
                "uncertainty with the availability of contributor evidence. "
                "Graph risk is advisory only."
            ),
        )
        top = rows[0] if rows else None
        review = (
            active.risk_label == "HIGH_RISK"
            or active.uncertainty_tier == "high"
            or confidence < self.config.review_confidence_floor
        )
        summary = HumanSummary(
            headline=f"Graph node risk: {active.risk_label}",
            narrative=(
                f"Node {active.node_id} ({active.node_type}) received advisory "
                f"risk {active.risk_score:.4f} with label {active.risk_label}. "
                f"The largest contributor was {top.label if top else 'none'} "
                f"({top.direction if top else 'neutral'}, "
                f"{top.share if top else 0.0:.0%} of measured contribution). "
                f"Model confidence is {active.confidence:.2f}; uncertainty is "
                f"{active.uncertainty_tier}. Graph evidence cannot change access."
            ),
            top_factors=tuple(item.label for item in rows[: self.config.top_k]),
            review_recommended=review,
            caveats=(
                "Graph risk is synthetic, advisory and organization-scoped.",
                "Neighbour influence is an occlusion association, not causation.",
            ),
        )
        explanation = DecisionExplanation(
            kind=ExplanationKind.GRAPH_NODE_RISK,
            subject_id=subject,
            model_id=active.model_id,
            model_version=active.model_version,
            target_label=active.risk_label,
            score=active.risk_score,
            baseline_score=None,
            score_direction=(
                "increases" if active.risk_score > 0.0 else "unknown"
            ),
            evidence=rows,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(rows, subject=subject, graph=True),
            provenance={
                "source_hash": source_hash,
                "organization_id": active.organization_id,
                "snapshot_id": active.snapshot_id,
                "graph_schema_version": active.graph_schema_version,
                "anomaly_score": f"{active.anomaly_score:.6f}",
            },
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self._complete(
            explanation,
            started=started,
            deadline=deadline,
            stage="graph_node",
            cache_key=key,
            source_hash=source_hash,
        )

    def explain_graph_relationship(
        self,
        evidence: GraphRelationshipExplanationInput | Any,
        *,
        edge_id: str | None = None,
        subject_id: str | None = None,
    ) -> DecisionExplanation:
        """Explain one graph relationship's advisory risk assessment."""
        active = (
            evidence
            if isinstance(evidence, GraphRelationshipExplanationInput)
            else GraphRelationshipExplanationInput.from_assessment(
                evidence, edge_id or ""
            )
        )
        subject = subject_id or f"{active.organization_id}:{active.snapshot_id}:{active.edge_id}"
        source_hash = sha256_bytes(canonical_json(active.model_dump(mode="json")))
        key = self._cache_key(
            ExplanationKind.GRAPH_RELATIONSHIP_RISK, subject, source_hash
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        started, deadline = self._started()
        timed_out = self._enforce(deadline, "graph_relationship")

        raw_values = [float(item.contribution) for item in active.contributors]
        shares = _evidence_share(raw_values)
        order = sorted(
            range(len(raw_values)),
            key=lambda index: (
                -abs(raw_values[index]),
                active.contributors[index].name,
            ),
        )
        rows = tuple(
            EvidenceItem(
                evidence_id=(
                    f"graph-edge:{rank}:"
                    f"{_safe_identifier(active.contributors[index].name, fallback='contributor')}"
                ),
                kind=EvidenceKind.GRAPH_STRUCTURE,
                label=_safe_identifier(
                    active.contributors[index].name, fallback="contributor"
                ),
                contribution=raw_values[index],
                abs_contribution=abs(raw_values[index]),
                share=shares[index],
                direction=active.contributors[index].direction,
                confidence=_clip(
                    active.confidence
                    * max(0.5, 1.0 - (rank - 1) / max(1, len(order))),
                    0.05,
                    0.99,
                ),
                rank=rank,
                description=_safe_text(
                    active.contributors[index].description
                    or "Relationship risk contributor.",
                    fallback="Relationship risk contributor.",
                ),
            )
            for rank, index in enumerate(order[: self.config.max_evidence], start=1)
        )
        coverage = 1.0 if active.contributors else 0.5
        confidence = _clip(active.confidence * (0.7 + 0.3 * coverage), 0.05, 0.99)
        uncertainty = _uncertainty_summary(
            confidence=confidence,
            coverage=coverage,
            components={
                "model_confidence": 1.0 - active.confidence,
                "evidence_coverage": 1.0 - coverage,
            },
            reasons=(("no_contributors",) if not active.contributors else ()),
            interpretation=(
                "Confidence reflects the relationship model's reported "
                "confidence and the availability of contributor evidence."
            ),
        )
        top = rows[0] if rows else None
        review = (
            active.risk_label == "HIGH_RISK"
            or confidence < self.config.review_confidence_floor
        )
        summary = HumanSummary(
            headline=f"Graph relationship risk: {active.risk_label}",
            narrative=(
                f"Relationship {active.edge_id} ({active.edge_type}) from "
                f"{active.source_id} to {active.target_id} received advisory "
                f"risk {active.risk_score:.4f} with label {active.risk_label}. "
                f"The largest contributor was {top.label if top else 'none'} "
                f"({top.share if top else 0.0:.0%} of measured contribution). "
                "Graph evidence cannot change access."
            ),
            top_factors=tuple(item.label for item in rows[: self.config.top_k]),
            review_recommended=review,
            caveats=(
                "Relationship risk is advisory and organization-scoped.",
                "Endpoint risk values are model outputs, not raw records.",
            ),
        )
        explanation = DecisionExplanation(
            kind=ExplanationKind.GRAPH_RELATIONSHIP_RISK,
            subject_id=subject,
            model_id=active.model_id,
            model_version=active.model_version,
            target_label=active.risk_label,
            score=active.risk_score,
            baseline_score=None,
            score_direction=(
                "increases" if active.risk_score > 0.0 else "unknown"
            ),
            evidence=rows,
            uncertainty=uncertainty,
            summary=summary,
            visualizations=self._visualizations(rows, subject=subject, graph=True),
            provenance={
                "source_hash": source_hash,
                "organization_id": active.organization_id,
                "snapshot_id": active.snapshot_id,
                "graph_schema_version": active.graph_schema_version,
                "source_risk": (
                    "unavailable"
                    if active.source_risk is None
                    else f"{active.source_risk:.6f}"
                ),
                "target_risk": (
                    "unavailable"
                    if active.target_risk is None
                    else f"{active.target_risk:.6f}"
                ),
            },
            degraded=timed_out,
            timeout_reached=timed_out,
        ).with_hash()
        return self._complete(
            explanation,
            started=started,
            deadline=deadline,
            stage="graph_relationship",
            cache_key=key,
            source_hash=source_hash,
        )

    # -- composite assessment -------------------------------------------

    def compose(
        self,
        sections: Sequence[DecisionExplanation],
        *,
        subject_id: str,
    ) -> AssessmentExplanation:
        """Combine several explanations into one assessment payload."""
        if not sections:
            raise DecisionExplanationError("at least one explanation section is required")
        subject = _safe_identifier(subject_id, fallback="assessment")
        source_hash = sha256_bytes(
            canonical_json([section.explanation_hash for section in sections])
        )
        total_weight = sum(max(1, len(section.evidence)) for section in sections)
        overall_confidence = _clip(
            sum(
                section.uncertainty.confidence * max(1, len(section.evidence))
                for section in sections
            )
            / max(1, total_weight),
            0.05,
            0.99,
        )
        mean_uncertainty = _clip(
            sum(section.uncertainty.score for section in sections) / len(sections)
        )
        degraded = any(section.degraded for section in sections)
        uncertainty = _uncertainty_summary(
            confidence=overall_confidence,
            coverage=_clip(
                sum(section.uncertainty.coverage for section in sections)
                / len(sections)
            ),
            components={
                "mean_section_uncertainty": mean_uncertainty,
                "degraded_section": 0.2 if degraded else 0.0,
            },
            reasons=(
                (("degraded_section",) if degraded else ())
                + (("mixed_evidence",) if len(sections) > 1 else ())
            ),
            interpretation=(
                "Composite confidence is the evidence-weighted mean of the "
                "section confidences. Sections answer different questions and "
                "are not averaged into a single truth claim."
            ),
        )
        top_factors = tuple(
            dict.fromkeys(
                factor
                for section in sections
                for factor in section.summary.top_factors[: self.config.top_k]
            )
        )[: self.config.top_k]
        review = any(section.summary.review_recommended for section in sections)
        summary = HumanSummary(
            headline="Combined assessment explanation",
            narrative=(
                "This assessment combines "
                f"{len(sections)} evidence families: "
                + ", ".join(section.kind.value for section in sections)
                + ". The strongest recurring factors are "
                + (", ".join(top_factors) if top_factors else "not available")
                + f". Overall explanation confidence is {overall_confidence:.2f}; "
                f"uncertainty is {uncertainty.tier.value}. Each section remains "
                "an association, not a causal claim."
            ),
            top_factors=top_factors,
            review_recommended=review,
            caveats=(
                "Sections are not independent votes and must not be summed.",
                "The composite payload is advisory and cannot change access.",
            ),
        )
        assessment = AssessmentExplanation(
            subject_id=subject,
            sections=tuple(sections),
            overall_confidence=overall_confidence,
            uncertainty=uncertainty,
            summary=summary,
            provenance={
                "source_hash": source_hash,
                "section_count": str(len(sections)),
                **{
                    f"section_{index}_hash": section.explanation_hash
                    for index, section in enumerate(sections)
                },
            },
        ).with_hash()
        self.version_store.record(
            DecisionExplanation(
                kind=ExplanationKind.COMPOSITE_ASSESSMENT,
                subject_id=subject,
                model_id="composite",
                model_version=DECISION_METHOD_VERSION,
                target_label=None,
                score=overall_confidence,
                baseline_score=None,
                score_direction="unknown",
                evidence=(),
                uncertainty=uncertainty,
                summary=summary,
                provenance=assessment.provenance,
            ),
            source_hash=source_hash,
        )
        return assessment


def explanation_method_guidance(
    *, n_features: int = 4
) -> dict[str, dict[str, str]]:
    """Return the pre-registered explanation method for each model family.

    ``n_features`` matters because exact enumeration is preferred whenever it
    is affordable. The caller should pass the model's actual width so the
    guidance reflects the method that would really be selected.
    """
    if n_features < 1:
        raise DecisionExplanationError("n_features must be positive")
    guidance: dict[str, dict[str, str]] = {}
    for family in ModelFamily:
        method, reason = recommend_method(
            family,
            n_features=n_features,
            differentiable=family
            in {ModelFamily.NEURAL_NETWORK, ModelFamily.SEQUENCE_TRANSFORMER},
        )
        guidance[family.value] = {
            "method": method.value,
            "reason": reason,
        }
    return guidance


def advisory_boundary() -> dict[str, Any]:
    """Machine-readable statement of what a decision explanation may be used for."""
    return {
        "association_only": True,
        "causal_claim": False,
        "advisory_only": True,
        "authorization_effect": ADVISORY_EFFECT,
        "allowed_uses": (
            "Reviewer triage",
            "Model debugging",
            "Dashboard explanation display",
            "Monitoring explanation stability",
        ),
        "prohibited_uses": (
            "Granting or denying permissions",
            "Claiming a feature caused an outcome",
            "Replacing the gateway authorization path",
            "Exposing raw inputs to an unauthorized reviewer",
        ),
        "basis": (
            "Attribution methods quantify model dependence on evidence under a "
            "stated background. They do not identify causal effects and do not "
            "account for unmeasured confounding."
        ),
    }


__all__ = [
    "DECISION_LIMITATIONS",
    "AssessmentExplanation",
    "BehavioralAnomalyInput",
    "BehavioralSignal",
    "ConfidenceTier",
    "DecisionCacheStats",
    "DecisionExplainer",
    "DecisionExplainerConfig",
    "DecisionExplanation",
    "DecisionExplanationCache",
    "DecisionExplanationError",
    "DecisionExplanationTimeout",
    "DetectorContributionInput",
    "DetectorExplanationInput",
    "EvidenceItem",
    "EvidenceKind",
    "ExplanationKind",
    "ExplanationVersionRecord",
    "ExplanationVersionStore",
    "GraphContributorInput",
    "GraphNeighborInput",
    "GraphNodeExplanationInput",
    "GraphRelationshipExplanationInput",
    "HumanSummary",
    "UncertaintySummary",
    "VisualizationPayload",
    "advisory_boundary",
    "explanation_method_guidance",
]
