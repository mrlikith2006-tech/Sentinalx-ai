"""Typed contracts for the advisory hybrid security detector.

The hybrid detector combines independent defensive evidence sources. Every
contract in this module is advisory: no field, method or configuration can
grant, deny or change a permission. The central risk engine remains the only
consumer that may turn these observations into an aggregate research score,
and Devin's authorization path remains independent.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ml_engine.training.schema import canonical_json

HYBRID_SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"

HybridLabel = Literal["BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN"]
UncertaintyTier = Literal["low", "moderate", "high"]

HYBRID_LABELS: tuple[str, ...] = ("BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN")
TAXONOMY_LABELS: tuple[str, ...] = (
    "BEHAVIORAL_ANOMALY",
    "BENIGN",
    "POLICY_VIOLATION",
    "PRIVACY_RISK",
    "SUSPICIOUS_INPUT",
    "UNKNOWN",
)

# Ground-truth collapse used only by the comparative evaluator. It is not an
# inference input and must never be attached to a production request.
GROUND_TRUTH_TO_HYBRID: dict[str, str] = {
    "BEHAVIORAL_ANOMALY": "SUSPICIOUS",
    "BENIGN": "BENIGN",
    "POLICY_VIOLATION": "HIGH_RISK",
    "PRIVACY_RISK": "HIGH_RISK",
    "SUSPICIOUS_INPUT": "SUSPICIOUS",
    "UNKNOWN": "UNKNOWN",
}

DEFAULT_TAXONOMY_RISK: dict[str, float] = {
    "BEHAVIORAL_ANOMALY": 0.45,
    "BENIGN": 0.05,
    "POLICY_VIOLATION": 0.90,
    "PRIVACY_RISK": 0.80,
    "SUSPICIOUS_INPUT": 0.65,
    "UNKNOWN": 0.50,
}


class HybridContractError(ValueError):
    """A hybrid contract or configuration is internally inconsistent."""


class DetectorKind(str, Enum):
    """The evidence family a detector represents."""

    RULE_BASED = "rule_based"
    TRADITIONAL_ML = "traditional_ml"
    TRANSFORMER = "transformer"
    STATISTICAL_ANOMALY = "statistical_anomaly"
    VERIFIED_CONTEXT = "verified_context"


class DetectorStatus(str, Enum):
    """Whether a detector supplied usable evidence for one assessment."""

    OK = "ok"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    ERROR = "error"


class ExecutionMode(str, Enum):
    """How the evidence was produced.

    ``replayed`` means predictions were loaded from a saved experiment and were
    not produced by live inference in this process.
    """

    LIVE = "live"
    REPLAYED = "replayed"
    NONE = "none"


class VerifiedContext(BaseModel):
    """Explicitly verified contextual security metadata.

    The detector accepts this object only when an upstream trusted component
    has verified its signature and freshness. Free-form record metadata is not
    accepted, because the bundled synthetic corpus encodes labels in fields
    such as ``event_family`` and ``severity``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    context_id: str = Field(min_length=1, max_length=128)
    issuer: str = Field(min_length=1, max_length=256)
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    signature_verified: bool
    data_classification: Literal[
        "public", "internal", "confidential", "restricted"
    ] | None = None
    access_scope: Literal["routine", "elevated", "unusual"] | None = None
    agent_trust_tier: Literal["high", "standard", "low", "untrusted"] | None = None
    known_threat_indicator: bool | None = None
    evidence_refs: tuple[str, ...] = ()

    @model_validator(mode="after")
    def ordered_window(self) -> VerifiedContext:
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be later than issued_at")
        return self


class HybridInput(BaseModel):
    """One minimized defensive event submitted to the hybrid detector.

    The input deliberately has no ground-truth label and no arbitrary metadata
    mapping. Detectors must not reach for inference-time metadata that can
    encode the evaluation label.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=20_000)
    verified_context: VerifiedContext | None = None
    occurred_at: AwareDatetime | None = None


class DetectorSignal(BaseModel):
    """Standardized advisory output from one detector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str = Field(min_length=1, max_length=64)
    kind: DetectorKind
    status: DetectorStatus
    execution_mode: ExecutionMode = ExecutionMode.NONE
    risk: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    label: HybridLabel | None = None
    native_label: str | None = None
    taxonomy_probabilities: dict[str, float] | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    latency_ms: float | None = Field(default=None, ge=0.0)
    model_id: str | None = None
    model_version: str | None = None
    artifact_hash: str | None = None
    source_detector_id: str | None = None
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @field_validator("taxonomy_probabilities")
    @classmethod
    def complete_probabilities(
        cls, value: dict[str, float] | None
    ) -> dict[str, float] | None:
        if value is None:
            return None
        if set(value) != set(TAXONOMY_LABELS):
            raise ValueError("taxonomy probabilities must cover the six labels")
        if any(not 0.0 <= float(item) <= 1.0 for item in value.values()):
            raise ValueError("taxonomy probabilities must be in [0, 1]")
        if abs(sum(float(item) for item in value.values()) - 1.0) > 1e-6:
            raise ValueError("taxonomy probabilities must sum to one")
        return {label: float(value[label]) for label in TAXONOMY_LABELS}

    @model_validator(mode="after")
    def consistent(self) -> DetectorSignal:
        if self.advisory is not True:
            raise ValueError("hybrid signals are advisory only")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("hybrid signals cannot affect authorization")
        if self.status is DetectorStatus.OK:
            if self.risk is None or self.confidence is None or self.label is None:
                raise ValueError("usable signals require risk, confidence and label")
            if self.execution_mode is ExecutionMode.NONE:
                raise ValueError("usable signals require an execution mode")
        else:
            if any(
                value is not None
                for value in (
                    self.risk,
                    self.confidence,
                    self.label,
                    self.taxonomy_probabilities,
                )
            ):
                raise ValueError(
                    "unavailable, timed-out and failed detectors cannot produce "
                    "a risk, confidence, label or probability distribution"
                )
            if self.execution_mode is not ExecutionMode.NONE:
                raise ValueError("non-usable signals cannot claim an execution mode")
        return self


class DetectorHealth(BaseModel):
    """Rolling availability state for one configured detector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str
    kind: DetectorKind
    state: Literal["closed", "open"] = "closed"
    total_calls: int = Field(default=0, ge=0)
    successes: int = Field(default=0, ge=0)
    failures: int = Field(default=0, ge=0)
    timeouts: int = Field(default=0, ge=0)
    unavailable_calls: int = Field(default=0, ge=0)
    consecutive_failures: int = Field(default=0, ge=0)
    circuit_open_until: datetime | None = None
    last_status: DetectorStatus | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_latency_ms: float | None = Field(default=None, ge=0.0)
    last_error: str | None = None


class Contribution(BaseModel):
    """Explainable contribution of one configured detector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str
    kind: DetectorKind
    status: DetectorStatus
    execution_mode: ExecutionMode
    configured_weight: float = Field(gt=0.0, le=1.0)
    effective_weight: float = Field(ge=0.0, le=1.0)
    normalized_share: float = Field(ge=0.0, le=1.0)
    risk: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    label: HybridLabel | None = None
    native_label: str | None = None
    contribution: float | None = Field(default=None, ge=0.0, le=1.0)
    source_detector_id: str | None = None
    reasons: tuple[str, ...] = ()
    latency_ms: float | None = Field(default=None, ge=0.0)


class DisagreementReport(BaseModel):
    """Pairwise and weighted disagreement among usable detectors."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    available: bool
    detector_count: int = Field(ge=0)
    max_pairwise_delta: float | None = Field(default=None, ge=0.0, le=1.0)
    weighted_std: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold: float = Field(gt=0.0, le=1.0)
    severe: bool = False
    conflicting_labels: bool = False
    labels: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()


class UncertaintyReport(BaseModel):
    """Composite uncertainty description for one hybrid assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tier: UncertaintyTier
    score: float = Field(ge=0.0, le=1.0)
    coverage: float = Field(ge=0.0, le=1.0)
    mean_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    unknown_mass: float = Field(ge=0.0, le=1.0)
    risk_ambiguity: float = Field(ge=0.0, le=1.0)
    disagreement_component: float = Field(ge=0.0, le=1.0)
    moderate_threshold: float = Field(gt=0.0, lt=1.0)
    high_threshold: float = Field(gt=0.0, lt=1.0)
    forces_unknown: bool = False
    reasons: tuple[str, ...] = ()


class HybridAssessment(BaseModel):
    """One complete advisory hybrid assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    assessment_id: str
    record_id: str
    assessed_at: datetime
    label: HybridLabel
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    coverage: float = Field(ge=0.0, le=1.0)
    evidence_sufficient: bool
    config_version: str
    config_fingerprint: str
    contributions: tuple[Contribution, ...]
    signals: tuple[DetectorSignal, ...]
    disagreement: DisagreementReport
    uncertainty: UncertaintyReport
    health: tuple[DetectorHealth, ...]
    reasons: tuple[str, ...]
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def advisory_only(self) -> HybridAssessment:
        if self.advisory is not True:
            raise ValueError("hybrid assessments are advisory only")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("hybrid assessments cannot affect authorization")
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_central_risk_observations(self) -> dict[str, dict[str, Any]]:
        """Return factor observations for Codex Astra's central risk engine.

        Only a usable ``threat`` observation is exported. A hybrid result of
        ``UNKNOWN``, insufficient evidence coverage or zero confidence produces
        no observation at all, so an unavailable detector can never become a
        manufactured benign or zero score. The central engine applies its own
        weights, freshness checks and coverage floor.
        """
        if (
            self.label == "UNKNOWN"
            or not self.evidence_sufficient
            or self.risk_score is None
            or self.confidence <= 0.0
        ):
            return {}
        return {
            "threat": {
                "available": True,
                "value": round(self.risk_score, 6),
                "scale": "unit",
                "confidence": round(self.confidence, 6),
                "observed_at": self.assessed_at,
            }
        }

    @staticmethod
    def advisory_boundary() -> dict[str, Any]:
        return {
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
            "allowed_uses": (
                "Review triage",
                "Evidence aggregation research",
                "Detector disagreement diagnostics",
            ),
            "prohibited_uses": (
                "Granting or denying permissions",
                "Replacing gateway or authorization policy",
                "Treating an advisory risk score as proof of an attack",
            ),
        }


class DetectorConfig(BaseModel):
    """One configured detector slot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    kind: DetectorKind
    weight: float = Field(gt=0.0, le=1.0)
    timeout_seconds: float = Field(default=2.0, gt=0.0, le=60.0)
    fallback_detector_id: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$"
    )
    fallback_confidence_penalty: float = Field(default=0.5, gt=0.0, le=1.0)
    description: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def no_self_fallback(self) -> DetectorConfig:
        if self.fallback_detector_id == self.detector_id:
            raise ValueError("a detector cannot fall back to itself")
        return self


class AvailabilityConfig(BaseModel):
    """Circuit-breaker policy for detector availability monitoring."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    failure_threshold: int = Field(default=2, ge=1, le=10)
    cooldown_seconds: float = Field(default=30.0, gt=0.0, le=3600.0)


class ThresholdConfig(BaseModel):
    """Configurable decision thresholds over the aggregated risk score."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    benign_max: float = Field(default=0.35, gt=0.0, lt=1.0)
    suspicious_min: float = Field(default=0.35, ge=0.0, lt=1.0)
    high_risk_min: float = Field(default=0.75, gt=0.0, lt=1.0)

    @model_validator(mode="after")
    def ordered(self) -> ThresholdConfig:
        if self.benign_max > self.suspicious_min:
            raise ValueError("benign_max must not exceed suspicious_min")
        if self.suspicious_min >= self.high_risk_min:
            raise ValueError("suspicious_min must be below high_risk_min")
        return self


class DisagreementConfig(BaseModel):
    """Severe-disagreement policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    severe_threshold: float = Field(default=0.55, gt=0.0, le=1.0)
    unknown_on_severe: bool = True
    unknown_on_extreme_labels: bool = True


class UncertaintyConfig(BaseModel):
    """Composite uncertainty weights and decision policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    moderate_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    high_threshold: float = Field(default=0.60, gt=0.0, lt=1.0)
    coverage_weight: float = Field(default=0.40, ge=0.0, le=1.0)
    disagreement_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    ambiguity_weight: float = Field(default=0.20, ge=0.0, le=1.0)
    unknown_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    unknown_on_high: bool = True

    @model_validator(mode="after")
    def consistent(self) -> UncertaintyConfig:
        if self.moderate_threshold >= self.high_threshold:
            raise ValueError("moderate_threshold must be below high_threshold")
        total = (
            self.coverage_weight
            + self.disagreement_weight
            + self.ambiguity_weight
            + self.unknown_weight
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError("uncertainty component weights must sum to one")
        return self


class VerifiedContextRiskConfig(BaseModel):
    """Deterministic risk mapping for verified contextual metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    data_classification: dict[str, float] = Field(
        default_factory=lambda: {
            "public": 0.05,
            "internal": 0.25,
            "confidential": 0.60,
            "restricted": 0.85,
        }
    )
    access_scope: dict[str, float] = Field(
        default_factory=lambda: {
            "routine": 0.05,
            "elevated": 0.45,
            "unusual": 0.80,
        }
    )
    agent_trust_tier: dict[str, float] = Field(
        default_factory=lambda: {
            "high": 0.05,
            "standard": 0.30,
            "low": 0.65,
            "untrusted": 0.90,
        }
    )
    known_threat_indicator: dict[str, float] = Field(
        default_factory=lambda: {"false": 0.05, "true": 0.95}
    )
    reliability: float = Field(default=0.85, gt=0.0, le=1.0)

    @field_validator(
        "data_classification",
        "access_scope",
        "agent_trust_tier",
        "known_threat_indicator",
    )
    @classmethod
    def valid_mapping(cls, value: dict[str, float]) -> dict[str, float]:
        if not value:
            raise ValueError("context risk mappings cannot be empty")
        for key, risk in value.items():
            if not key:
                raise ValueError("context risk keys cannot be empty")
            if not 0.0 <= float(risk) <= 1.0:
                raise ValueError("context risk values must be in [0, 1]")
        return {key: float(risk) for key, risk in value.items()}

    @model_validator(mode="after")
    def required_keys(self) -> VerifiedContextRiskConfig:
        expected = {
            "data_classification": {
                "public",
                "internal",
                "confidential",
                "restricted",
            },
            "access_scope": {"routine", "elevated", "unusual"},
            "agent_trust_tier": {"high", "standard", "low", "untrusted"},
            "known_threat_indicator": {"false", "true"},
        }
        for name, keys in expected.items():
            if set(getattr(self, name)) != keys:
                raise ValueError(f"{name} must define exactly {sorted(keys)}")
        return self


class EnsembleConfig(BaseModel):
    """Versioned, fingerprintable hybrid ensemble configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = HYBRID_SCHEMA_VERSION
    ensemble_id: str = Field(
        default="hybrid-security-v1", pattern=r"^[a-z][a-z0-9_.-]{2,95}$"
    )
    config_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    description: str = Field(default="", max_length=2048)
    detectors: tuple[DetectorConfig, ...] = ()
    min_coverage: float = Field(default=0.65, gt=0.0, le=1.0)
    thresholds: ThresholdConfig = Field(default_factory=ThresholdConfig)
    availability: AvailabilityConfig = Field(default_factory=AvailabilityConfig)
    disagreement: DisagreementConfig = Field(default_factory=DisagreementConfig)
    uncertainty: UncertaintyConfig = Field(default_factory=UncertaintyConfig)
    taxonomy_risk: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_TAXONOMY_RISK)
    )
    context_risk: VerifiedContextRiskConfig = Field(
        default_factory=VerifiedContextRiskConfig
    )
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @field_validator("taxonomy_risk")
    @classmethod
    def valid_taxonomy_risk(cls, value: dict[str, float]) -> dict[str, float]:
        if set(value) != set(TAXONOMY_LABELS):
            raise ValueError("taxonomy_risk must define exactly the six labels")
        for label, risk in value.items():
            if not 0.0 <= float(risk) <= 1.0:
                raise ValueError(f"risk for {label!r} must be in [0, 1]")
        return {label: float(value[label]) for label in TAXONOMY_LABELS}

    @model_validator(mode="after")
    def consistent(self) -> EnsembleConfig:
        if self.schema_version != HYBRID_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported schema version {self.schema_version!r}; "
                f"expected {HYBRID_SCHEMA_VERSION!r}"
            )
        if self.advisory_only is not True:
            raise ValueError("the hybrid ensemble is advisory only")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("the hybrid ensemble cannot affect authorization")
        if not self.detectors:
            raise ValueError("an ensemble requires at least one detector")
        identifiers = [detector.detector_id for detector in self.detectors]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("detector identifiers must be unique")
        total = sum(detector.weight for detector in self.detectors)
        if total <= 1e-9 or total > 1.0 + 1e-9:
            raise ValueError("configured detector weights must sum to at most one")
        return self

    def fingerprint(self) -> str:
        payload = canonical_json(self.model_dump(mode="json"))
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    def detector(self, detector_id: str) -> DetectorConfig:
        for detector in self.detectors:
            if detector.detector_id == detector_id:
                return detector
        raise KeyError(f"unknown detector {detector_id!r}")

    def with_detectors(self, detectors: tuple[DetectorConfig, ...]) -> EnsembleConfig:
        payload = self.model_dump(mode="json")
        payload["detectors"] = [
            detector.model_dump(mode="json") for detector in detectors
        ]
        return EnsembleConfig.model_validate(payload)

    def with_excluded(self, *detector_ids: str) -> EnsembleConfig:
        excluded = set(detector_ids)
        remaining = tuple(
            detector
            for detector in self.detectors
            if detector.detector_id not in excluded
        )
        if not remaining:
            raise HybridContractError("cannot exclude every detector")
        return self.with_detectors(remaining)

    def with_only(self, detector_id: str) -> EnsembleConfig:
        return self.with_detectors((self.detector(detector_id),))


def load_ensemble_config(path: str | Path) -> EnsembleConfig:
    """Load and validate one versioned ensemble configuration."""
    target = Path(path)
    payload = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise HybridContractError("ensemble configuration must be a JSON object")
    return EnsembleConfig.model_validate(payload)


def save_ensemble_config(config: EnsembleConfig, path: str | Path) -> None:
    """Write a canonical, human-readable configuration snapshot."""
    target = Path(path)
    target.write_text(
        json.dumps(
            config.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def ground_truth_to_hybrid(label: str) -> str:
    try:
        return GROUND_TRUTH_TO_HYBRID[label]
    except KeyError as exc:
        raise HybridContractError(f"unknown ground-truth label {label!r}") from exc


def risk_to_label(risk: float, thresholds: ThresholdConfig) -> HybridLabel:
    """Map a bounded risk score to a hybrid label.

    A deliberate gap between ``benign_max`` and ``suspicious_min`` produces
    ``UNKNOWN`` rather than guessing. The default configuration uses a
    zero-width gap.
    """
    if not 0.0 <= risk <= 1.0:
        raise HybridContractError("risk must be in [0, 1]")
    if risk < thresholds.benign_max:
        return "BENIGN"
    if risk < thresholds.suspicious_min:
        return "UNKNOWN"
    if risk < thresholds.high_risk_min:
        return "SUSPICIOUS"
    return "HIGH_RISK"


def default_taxonomy_to_hybrid() -> dict[str, str]:
    """Collapse taxonomy labels for display and evaluation only."""
    return dict(GROUND_TRUTH_TO_HYBRID)


def utc_now() -> datetime:
    return datetime.now(UTC)
