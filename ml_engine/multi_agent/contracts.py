"""Shared typed contracts for the collaborative runtime intelligence agents.

Everything in this module is advisory. An assessment can recommend review, but
it cannot grant or deny a permission, approve an approval request, execute a
tool or modify a security policy. The final authorization decision belongs to
the independent security gateway owned by Devin.

The schemas deliberately contain no field for a raw prompt, credential, token,
private record or unrestricted tool output. Agents receive only minimized,
label-free evidence, and the aggregator copies identifiers, scores, codes and
screened descriptions.
"""
from __future__ import annotations

import math
import re
import time
from datetime import UTC, datetime
from enum import Enum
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

SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"
HASH_PATTERN = r"^sha256:[0-9a-f]{64}$"
_UNSET_HASH = "sha256:" + "0" * 64

ADVISORY_LIMITATIONS = (
    (
        "Every assessment is an advisory signal derived from synthetic or "
        "minimized evidence. It is not proof of malicious intent."
    ),
    (
        "A collaborative assessment cannot grant, deny or change a permission. "
        "The independent security gateway makes the authorization decision."
    ),
    (
        "An unavailable, stale or timed-out agent is not evidence of benign "
        "activity; it reduces coverage and recommends review."
    ),
    (
        "Disagreement is a reason for human review, not a vote that silently "
        "overrides an individual agent."
    ),
)

_SECRET_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|token|password|passwd|secret)\s*[:=]\s*\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """Clamp a finite float into a closed interval."""
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    return max(low, min(high, float(value)))


def sanitize_text(value: Any, *, fallback: str = "", max_length: int = 320) -> str:
    """Strip control characters and secret-shaped substrings from free text."""
    text = str(value or "").strip()
    if not text:
        return fallback
    text = "".join(ch for ch in text if ch.isprintable() or ch in " \t")
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    text = " ".join(text.split())
    return text[:max_length] or fallback


def sanitize_code(value: Any, *, fallback: str = "unknown", max_length: int = 96) -> str:
    """Normalize a short identifier or reason code."""
    text = sanitize_text(value, fallback=fallback, max_length=max_length)
    text = re.sub(r"[^A-Za-z0-9_.:-]+", "_", text).strip("_")
    return text[:max_length] or fallback


def risk_label_for(risk: float, *, low: float = 0.35, high: float = 0.75) -> RiskLabel:
    """Map an advisory risk score to a coarse label."""
    if risk < low:
        return RiskLabel.BENIGN
    if risk < high:
        return RiskLabel.SUSPICIOUS
    return RiskLabel.HIGH_RISK


def content_hash(value: Any) -> str:
    """Content-address a JSON-serializable value."""
    return sha256_bytes(canonical_json(value))


class AgentRole(str, Enum):
    """The runtime capability an agent provides."""

    THREAT = "threat_detection"
    BEHAVIOR = "behavioral_analysis"
    GRAPH = "graph_risk_analysis"


class AgentStatus(str, Enum):
    """Whether an agent produced usable evidence for one assessment."""

    OK = "ok"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    ERROR = "error"
    STALE = "stale"
    INVALID = "invalid"


class RiskLabel(str, Enum):
    """Coarse advisory risk label. It is never an authorization outcome."""

    BENIGN = "BENIGN"
    SUSPICIOUS = "SUSPICIOUS"
    HIGH_RISK = "HIGH_RISK"
    UNKNOWN = "UNKNOWN"


class Freshness(str, Enum):
    """Whether evidence is inside the configured observation window."""

    FRESH = "fresh"
    STALE = "stale"
    FUTURE = "future"
    UNKNOWN = "unknown"


class EvidenceDirection(str, Enum):
    """Direction of an evidence contribution."""

    INCREASES = "increases"
    DECREASES = "decreases"
    NEUTRAL = "neutral"


class ValueBucket(str, Enum):
    """Coarse value bucket; raw feature values are never exposed."""

    LOW = "low"
    TYPICAL = "typical"
    HIGH = "high"
    UNKNOWN = "unknown"


class ReviewPriority(str, Enum):
    """Human review urgency, not an authorization outcome."""

    NONE = "none"
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class EventKind(str, Enum):
    """Event kinds compatible with the frozen backend v1 event contract."""

    SECURITY_ASSESSED = "security.assessed"
    RISK_UPDATED = "risk.updated"
    SERVICE_FAILED = "service.failed"
    AGENT_STARTED = "agent.started"
    AGENT_STOPPED = "agent.stopped"


class EventPublication(str, Enum):
    """Outcome of publishing one assessment event."""

    PUBLISHED = "published"
    FAILED = "failed"
    NOT_CONFIGURED = "not_configured"


class ResourceLimitError(ValueError):
    """A case exceeds a configured resource limit."""


class EventPublicationError(RuntimeError):
    """A security event could not be published."""


class AgentEvidence(BaseModel):
    """One minimized, explainable factor behind an agent assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=96)
    label: str = Field(min_length=1, max_length=128)
    contribution: float
    direction: EvidenceDirection = EvidenceDirection.INCREASES
    bucket: ValueBucket = ValueBucket.UNKNOWN
    description: str = Field(default="", max_length=320)
    available: bool = True

    @field_validator("contribution")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("contribution must be finite")
        return float(value)


class AgentAssessment(BaseModel):
    """Standardized advisory output from one independent agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    assessment_id: UUID = Field(default_factory=uuid4)
    schema_version: str = SCHEMA_VERSION
    agent_id: str = Field(min_length=1, max_length=96)
    role: AgentRole
    status: AgentStatus
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    label: RiskLabel = RiskLabel.UNKNOWN
    freshness: Freshness = Freshness.UNKNOWN
    observed_at: AwareDatetime | None = None
    assessed_at: AwareDatetime
    elapsed_ms: float = Field(default=0.0, ge=0.0)
    evidence: tuple[AgentEvidence, ...] = ()
    reasons: tuple[str, ...] = ()
    source_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)
    model_id: str | None = Field(default=None, max_length=128)
    model_version: str | None = Field(default=None, max_length=64)
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _consistent(self) -> AgentAssessment:
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("agent assessments are advisory only")
        if len(self.evidence) > 32:
            raise ValueError("too many evidence rows")
        if len(self.reasons) > 16:
            raise ValueError("too many reason codes")
        if self.status is AgentStatus.OK:
            if self.risk_score is None or self.confidence is None:
                raise ValueError("usable assessments require risk and confidence")
            if self.freshness is not Freshness.FRESH:
                raise ValueError("usable assessments require fresh evidence")
        else:
            if self.risk_score is not None or self.confidence is not None:
                raise ValueError("non-usable assessments cannot carry a score")
            if self.label is not RiskLabel.UNKNOWN:
                raise ValueError("non-usable assessments must be UNKNOWN")
        if self.status is AgentStatus.STALE and self.freshness is Freshness.FRESH:
            raise ValueError("stale assessments cannot claim fresh evidence")
        return self

    def to_signal(self) -> str:
        """Map to the Codex runtime signal vocabulary without ever blocking.

        The ML layer can clear or request review. It cannot return ``block``;
        withholding a protected action remains the independent gateway's job.
        """
        if self.status is not AgentStatus.OK:
            return "unavailable"
        if self.label is RiskLabel.BENIGN and (self.confidence or 0.0) >= 0.5:
            return "clear"
        return "needs_review"

    def digest(self) -> str:
        return content_hash(
            {
                "schema_version": self.schema_version,
                "agent_id": self.agent_id,
                "role": self.role.value,
                "status": self.status.value,
                "risk_score": None if self.risk_score is None else round(self.risk_score, 10),
                "confidence": None if self.confidence is None else round(self.confidence, 10),
                "label": self.label.value,
                "freshness": self.freshness.value,
                "observed_at": self.observed_at.isoformat() if self.observed_at else None,
                "assessed_at": self.assessed_at.isoformat(),
                "evidence": [item.model_dump(mode="json") for item in self.evidence],
                "reasons": list(self.reasons),
                "source_hash": self.source_hash,
                "model_id": self.model_id,
                "model_version": self.model_version,
                "advisory": self.advisory,
                "authorization_effect": self.authorization_effect,
            }
        )


class AgentMessage(BaseModel):
    """Typed inter-agent message carrying exactly one assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    message_id: UUID = Field(default_factory=uuid4)
    schema_version: str = SCHEMA_VERSION
    workflow_id: UUID
    correlation_id: UUID
    sender: AgentRole
    recipient: Literal["decision_aggregator"] = "decision_aggregator"
    sent_at: AwareDatetime
    assessment: AgentAssessment
    withheld: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> AgentMessage:
        if self.sender is not self.assessment.role:
            raise ValueError("message sender must match the assessment role")
        if self.withheld != (self.assessment.status is not AgentStatus.OK):
            raise ValueError("withheld must be true exactly when evidence is unusable")
        return self

    def digest(self) -> str:
        return content_hash(
            {
                "schema_version": self.schema_version,
                "workflow_id": str(self.workflow_id),
                "correlation_id": str(self.correlation_id),
                "sender": self.sender.value,
                "recipient": self.recipient,
                "sent_at": self.sent_at.isoformat(),
                "assessment_hash": self.assessment.digest(),
                "withheld": self.withheld,
            }
        )


class ThreatSignal(BaseModel):
    """One minimized threat signal. Free-form payloads are not accepted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=64)
    severity: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    source: str = Field(default="unknown", min_length=1, max_length=64)
    description: str = Field(default="", max_length=160)

    @field_validator("severity", "confidence")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("signal values must be finite")
        return float(value)


class ThreatInput(BaseModel):
    """Threat evidence for one case. It contains no ground-truth label."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    observed_at: AwareDatetime
    signals: tuple[ThreatSignal, ...] = Field(default=(), max_length=32)
    known_indicator: bool = False
    prompt_injection_score: float | None = Field(default=None, ge=0.0, le=1.0)
    malware_score: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("prompt_injection_score", "malware_score")
    @classmethod
    def _finite_optional(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("scores must be finite")
        return float(value)

    def source_count(self) -> int:
        return len({signal.source for signal in self.signals})


class BehaviorSignal(BaseModel):
    """One label-free behavioural deviation signal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    signal: str = Field(min_length=1, max_length=96)
    deviation: float
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    description: str = Field(default="", max_length=160)

    @field_validator("deviation")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("deviation must be finite")
        return float(value)


class BehaviorInput(BaseModel):
    """Behavioural evidence for one case. It contains no ground-truth label."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    observed_at: AwareDatetime
    signals: tuple[BehaviorSignal, ...] = Field(default=(), max_length=32)
    baseline_id: str = Field(default="synthetic-baseline", min_length=1, max_length=96)
    window_size: int = Field(default=1, ge=1, le=10_000)


class GraphContributor(BaseModel):
    """One graph contributor without its raw feature value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=96)
    contribution: float
    direction: EvidenceDirection = EvidenceDirection.INCREASES
    description: str = Field(default="", max_length=160)

    @field_validator("contribution")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("contribution must be finite")
        return float(value)


class GraphNodeRisk(BaseModel):
    """One node risk row copied from a graph risk report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1, max_length=160)
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    risk_label: str = Field(default="UNKNOWN", max_length=32)
    anomaly_score: float = Field(default=0.0, ge=0.0, le=1.0)
    contributors: tuple[GraphContributor, ...] = Field(default=(), max_length=8)

    @field_validator("risk_score", "confidence", "anomaly_score")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("node risk values must be finite")
        return float(value)


class GraphRelationshipRisk(BaseModel):
    """One relationship risk row copied from a graph risk report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str = Field(min_length=1, max_length=160)
    edge_type: str = Field(default="unknown", max_length=64)
    source_id: str = Field(min_length=1, max_length=160)
    target_id: str = Field(min_length=1, max_length=160)
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("risk_score", "confidence")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("relationship risk values must be finite")
        return float(value)


class GraphRiskInput(BaseModel):
    """Graph evidence for one case. It contains no ground-truth label."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    observed_at: AwareDatetime
    snapshot_id: str = Field(min_length=1, max_length=160)
    nodes: tuple[GraphNodeRisk, ...] = Field(default=(), max_length=256)
    relationships: tuple[GraphRelationshipRisk, ...] = Field(
        default=(), max_length=1024
    )
    graph_anomaly_score: float = Field(default=0.0, ge=0.0, le=1.0)
    model_id: str = Field(default="graph-risk", max_length=128)
    model_version: str = Field(default="1.0.0", max_length=64)

    @field_validator("graph_anomaly_score")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("graph anomaly score must be finite")
        return float(value)

    @classmethod
    def from_report(cls, report: Any) -> GraphRiskInput:
        """Build from a ``GraphRiskReport``-shaped object without importing it.

        Only node identifiers, scores, labels and screened contributor metadata
        are copied. Raw graph features and free-form report fields are ignored.
        """
        observed_at = getattr(report, "cutoff", None) or getattr(
            report, "observed_at", None
        )
        if observed_at is None:
            raise ValueError("graph report has no observation time")
        nodes: list[GraphNodeRisk] = []
        for item in (getattr(report, "nodes", ()) or ())[:256]:
            contributors = []
            for contributor in (getattr(item, "contributors", ()) or ())[:8]:
                contributors.append(
                    GraphContributor(
                        name=sanitize_code(
                            getattr(contributor, "name", "contributor"),
                            fallback="contributor",
                        ),
                        contribution=float(
                            getattr(contributor, "contribution", 0.0)
                        ),
                        direction=EvidenceDirection(
                            str(
                                getattr(
                                    getattr(contributor, "direction", "neutral"),
                                    "value",
                                    getattr(contributor, "direction", "neutral"),
                                )
                            )
                        )
                        if str(
                            getattr(
                                getattr(contributor, "direction", "neutral"),
                                "value",
                                getattr(contributor, "direction", "neutral"),
                            )
                        )
                        in {item.value for item in EvidenceDirection}
                        else EvidenceDirection.NEUTRAL,
                        description=sanitize_text(
                            getattr(contributor, "description", ""),
                            max_length=160,
                        ),
                    )
                )
            nodes.append(
                GraphNodeRisk(
                    node_id=sanitize_code(
                        getattr(item, "node_id", "node"), fallback="node"
                    ),
                    risk_score=float(getattr(item, "risk_score", 0.0)),
                    confidence=float(getattr(item, "confidence", 0.0)),
                    risk_label=sanitize_code(
                        getattr(item, "risk_label", "UNKNOWN"),
                        fallback="UNKNOWN",
                        max_length=32,
                    ),
                    anomaly_score=float(getattr(item, "anomaly_score", 0.0)),
                    contributors=tuple(contributors),
                )
            )
        relationships: list[GraphRelationshipRisk] = []
        for item in (getattr(report, "relationships", ()) or ())[:1024]:
            relationships.append(
                GraphRelationshipRisk(
                    edge_id=sanitize_code(
                        getattr(item, "edge_id", "edge"), fallback="edge"
                    ),
                    edge_type=sanitize_code(
                        getattr(item, "edge_type", "unknown"),
                        fallback="unknown",
                        max_length=64,
                    ),
                    source_id=sanitize_code(
                        getattr(item, "source_id", "source"), fallback="source"
                    ),
                    target_id=sanitize_code(
                        getattr(item, "target_id", "target"), fallback="target"
                    ),
                    risk_score=float(getattr(item, "risk_score", 0.0)),
                    confidence=float(getattr(item, "confidence", 0.0)),
                )
            )
        anomaly = getattr(report, "anomaly", None)
        anomaly_score = float(
            getattr(anomaly, "graph_score", 0.0) if anomaly is not None else 0.0
        )
        model = getattr(report, "model", {}) or {}
        return cls(
            observed_at=observed_at,
            snapshot_id=sanitize_code(
                getattr(report, "snapshot_id", "snapshot"), fallback="snapshot"
            ),
            nodes=tuple(nodes),
            relationships=tuple(relationships),
            graph_anomaly_score=anomaly_score,
            model_id=sanitize_code(
                model.get("model_id", "graph-risk")
                if isinstance(model, dict)
                else "graph-risk",
                fallback="graph-risk",
                max_length=128,
            ),
            model_version=sanitize_code(
                model.get("model_version", "1.0.0")
                if isinstance(model, dict)
                else "1.0.0",
                fallback="1.0.0",
                max_length=64,
            ),
        )


class AssessmentCase(BaseModel):
    """One independent case presented to the collaborative assessor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    request_id: UUID
    subject_ref: UUID
    as_of: AwareDatetime = Field(default_factory=utc_now)
    threat: ThreatInput | None = None
    behavior: BehaviorInput | None = None
    graph: GraphRiskInput | None = None

    @model_validator(mode="after")
    def _has_evidence(self) -> AssessmentCase:
        if self.threat is None and self.behavior is None and self.graph is None:
            raise ValueError("a case needs at least one evidence family")
        return self

    def input_for(self, role: AgentRole) -> BaseModel | None:
        if role is AgentRole.THREAT:
            return self.threat
        if role is AgentRole.BEHAVIOR:
            return self.behavior
        if role is AgentRole.GRAPH:
            return self.graph
        return None


class AgentContext(BaseModel):
    """Execution context and limits for one agent call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workflow_id: UUID
    case_id: UUID
    as_of: AwareDatetime
    timeout_seconds: float = Field(default=0.5, gt=0.0, le=30.0)
    max_age_seconds: float = Field(default=300.0, gt=0.0, le=86_400.0)
    max_evidence: int = Field(default=16, ge=1, le=32)
    started_monotonic: float = Field(default_factory=time.monotonic)

    def remaining_seconds(self) -> float:
        return self.timeout_seconds - (time.monotonic() - self.started_monotonic)

    def expired(self) -> bool:
        return self.remaining_seconds() <= 0.0


class DisagreementReport(BaseModel):
    """Pairwise and weighted disagreement among usable agents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    available: bool
    agent_count: int = Field(ge=0, le=8)
    max_pairwise_delta: float | None = Field(default=None, ge=0.0, le=1.0)
    weighted_std: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold: float = Field(gt=0.0, le=1.0)
    severe: bool = False
    conflicting_labels: bool = False
    label_groups: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    reasons: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> DisagreementReport:
        if not self.available and (self.max_pairwise_delta is not None):
            raise ValueError("unavailable disagreement cannot carry a delta")
        if self.severe and not (
            (self.max_pairwise_delta or 0.0) >= self.threshold
            or self.conflicting_labels
        ):
            raise ValueError("severe disagreement needs a measured reason")
        return self


class ReviewRecommendation(BaseModel):
    """Human review advice. It is not an approval or authorization record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    required: bool = False
    priority: ReviewPriority = ReviewPriority.NONE
    reasons: tuple[str, ...] = ()
    queue: str = Field(default="security_review", min_length=1, max_length=64)
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _consistent(self) -> ReviewRecommendation:
        if self.required and self.priority is ReviewPriority.NONE:
            raise ValueError("required review needs a priority")
        if not self.required and self.priority is not ReviewPriority.NONE:
            raise ValueError("optional review cannot carry a priority")
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("review recommendations are advisory only")
        return self


class AgentContribution(BaseModel):
    """One agent's contribution to the aggregate explanation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str = Field(min_length=1, max_length=96)
    role: AgentRole
    status: AgentStatus
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    configured_weight: float = Field(gt=0.0)
    effective_weight: float = Field(ge=0.0)
    share: float = Field(ge=0.0, le=1.0)
    freshness: Freshness
    direction: EvidenceDirection = EvidenceDirection.NEUTRAL
    latency_ms: float = Field(default=0.0, ge=0.0)
    reasons: tuple[str, ...] = ()


class ExplanationContribution(BaseModel):
    """One sanitized factor in the aggregate explanation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str = Field(min_length=1, max_length=96)
    label: str = Field(min_length=1, max_length=128)
    contribution: float
    direction: EvidenceDirection
    description: str = Field(default="", max_length=320)


class AssessmentExplanation(BaseModel):
    """Structured, human-readable explanation of an aggregate assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    headline: str = Field(min_length=1, max_length=160)
    narrative: str = Field(min_length=1, max_length=1_200)
    contributions: tuple[ExplanationContribution, ...] = ()
    top_factors: tuple[str, ...] = ()
    disagreement_summary: str = Field(default="", max_length=320)
    coverage_summary: str = Field(default="", max_length=240)
    review_summary: str = Field(default="", max_length=240)
    caveats: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ADVISORY_LIMITATIONS
    association_only: Literal[True] = True
    causal_claim: Literal[False] = False
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory(self) -> AssessmentExplanation:
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("assessment explanations are advisory only")
        if self.causal_claim is not False or self.association_only is not True:
            raise ValueError("assessment explanations are associations, not causes")
        if len(self.contributions) > 8:
            raise ValueError("too many explanation contributions")
        return self


class SecurityEvent(BaseModel):
    """Minimized event compatible with the frozen backend v1 envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    event_id: UUID = Field(default_factory=uuid4)
    correlation_id: UUID
    organization_id: UUID
    subject_ref: UUID
    occurred_at: AwareDatetime = Field(default_factory=utc_now)
    kind: EventKind
    producer: Literal["ml"] = "ml"
    assessment_id: UUID | None = None
    risk_band: str | None = Field(default=None, max_length=32)
    reason_codes: tuple[str, ...] = ()

    @field_validator("reason_codes")
    @classmethod
    def _safe_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sanitize_code(item) for item in value[:16])

    def to_backend_payload(self) -> dict[str, Any]:
        """Return exactly the fields accepted by the frozen backend event."""
        return {
            "schema_version": self.schema_version,
            "event_id": str(self.event_id),
            "correlation_id": str(self.correlation_id),
            "organization_id": str(self.organization_id),
            "subject_ref": str(self.subject_ref),
            "occurred_at": self.occurred_at.isoformat(),
            "kind": self.kind.value,
            "producer": self.producer,
        }


@runtime_checkable
class SecurityEventPublisher(Protocol):
    """Async sink for minimized security events."""

    async def publish(self, event: SecurityEvent) -> None: ...


class InMemorySecurityEventPublisher:
    """Deterministic test/development sink. Not a durable audit ledger."""

    def __init__(self) -> None:
        self._events: list[SecurityEvent] = []

    async def publish(self, event: SecurityEvent) -> None:
        self._events.append(SecurityEvent.model_validate(event))

    @property
    def events(self) -> tuple[SecurityEvent, ...]:
        return tuple(self._events)

    def by_kind(self, kind: EventKind) -> tuple[SecurityEvent, ...]:
        return tuple(event for event in self._events if event.kind is kind)

    def clear(self) -> None:
        self._events.clear()


class NullSecurityEventPublisher:
    """No-op publisher for offline experiments."""

    async def publish(self, event: SecurityEvent) -> None:
        return None


class AggregateAssessment(BaseModel):
    """One advisory collaborative assessment. It is never an authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    assessment_id: UUID = Field(default_factory=uuid4)
    schema_version: str = SCHEMA_VERSION
    workflow_id: UUID
    case_id: UUID
    organization_id: UUID
    request_id: UUID
    subject_ref: UUID
    assessed_at: AwareDatetime
    as_of: AwareDatetime
    label: RiskLabel
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_sufficient: bool = False
    degraded: bool = False
    contributions: tuple[AgentContribution, ...] = ()
    disagreement: DisagreementReport
    review: ReviewRecommendation
    explanation: AssessmentExplanation
    event_publication: EventPublication = EventPublication.NOT_CONFIGURED
    event_ids: tuple[UUID, ...] = ()
    assessment_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)
    advisory: Literal[True] = True
    authorization_effect: str = ADVISORY_EFFECT
    authorization_evaluated: Literal[False] = False
    decision_authority: Literal["external_security_gateway"] = (
        "external_security_gateway"
    )

    @model_validator(mode="after")
    def _consistent(self) -> AggregateAssessment:
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("aggregate assessments are advisory only")
        if self.authorization_evaluated is not False:
            raise ValueError("collaborative assessments cannot evaluate authorization")
        if self.label is RiskLabel.UNKNOWN and self.risk_score is not None:
            # An UNKNOWN label may retain a descriptive score, but it cannot be
            # presented as usable evidence.
            pass
        computed = self.digest()
        if self.assessment_hash == _UNSET_HASH:
            object.__setattr__(self, "assessment_hash", computed)
        elif self.assessment_hash != computed:
            raise ValueError("assessment_hash does not match the content")
        return self

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "workflow_id": str(self.workflow_id),
            "case_id": str(self.case_id),
            "organization_id": str(self.organization_id),
            "request_id": str(self.request_id),
            "subject_ref": str(self.subject_ref),
            "assessed_at": self.assessed_at.isoformat(),
            "as_of": self.as_of.isoformat(),
            "label": self.label.value,
            "risk_score": None if self.risk_score is None else round(self.risk_score, 10),
            "confidence": round(self.confidence, 10),
            "coverage": round(self.coverage, 10),
            "evidence_sufficient": self.evidence_sufficient,
            "degraded": self.degraded,
            "contributions": [
                {
                    "agent_id": item.agent_id,
                    "role": item.role.value,
                    "status": item.status.value,
                    "risk_score": (
                        None if item.risk_score is None else round(item.risk_score, 10)
                    ),
                    "confidence": (
                        None if item.confidence is None else round(item.confidence, 10)
                    ),
                    "configured_weight": round(item.configured_weight, 10),
                    "effective_weight": round(item.effective_weight, 10),
                    "share": round(item.share, 10),
                    "freshness": item.freshness.value,
                    "direction": item.direction.value,
                    "latency_ms": round(item.latency_ms, 6),
                    "reasons": list(item.reasons),
                }
                for item in self.contributions
            ],
            "disagreement": {
                "available": self.disagreement.available,
                "agent_count": self.disagreement.agent_count,
                "max_pairwise_delta": self.disagreement.max_pairwise_delta,
                "weighted_std": self.disagreement.weighted_std,
                "threshold": self.disagreement.threshold,
                "severe": self.disagreement.severe,
                "conflicting_labels": self.disagreement.conflicting_labels,
                "label_groups": self.disagreement.label_groups,
                "reasons": list(self.disagreement.reasons),
            },
            "review": {
                "required": self.review.required,
                "priority": self.review.priority.value,
                "reasons": list(self.review.reasons),
                "queue": self.review.queue,
            },
            "explanation": {
                "headline": self.explanation.headline,
                "narrative": self.explanation.narrative,
                "contributions": [
                    item.model_dump(mode="json")
                    for item in self.explanation.contributions
                ],
                "top_factors": list(self.explanation.top_factors),
                "disagreement_summary": self.explanation.disagreement_summary,
                "coverage_summary": self.explanation.coverage_summary,
                "review_summary": self.explanation.review_summary,
                "caveats": list(self.explanation.caveats),
                "limitations": list(self.explanation.limitations),
            },
            "event_publication": self.event_publication.value,
            "event_ids": [str(item) for item in self.event_ids],
            "advisory": self.advisory,
            "authorization_effect": self.authorization_effect,
            "authorization_evaluated": self.authorization_evaluated,
            "decision_authority": self.decision_authority,
        }

    def digest(self) -> str:
        return content_hash(self._payload())

    def with_hash(self) -> AggregateAssessment:
        return self.model_copy(update={"assessment_hash": self.digest()})

    def to_frontend(self) -> dict[str, Any]:
        """Return a JSON-safe dashboard payload with no raw evidence."""
        payload = self._payload()
        payload["assessment_id"] = str(self.assessment_id)
        payload["assessment_hash"] = self.assessment_hash
        payload["disagreement"]["reasons"] = list(self.disagreement.reasons)
        payload["review"]["reasons"] = list(self.review.reasons)
        return payload

    def to_codex_signal(self) -> str:
        """Map to the Codex vocabulary without ever returning ``block``."""
        if not self.evidence_sufficient or self.label is RiskLabel.UNKNOWN:
            return "unavailable"
        if self.label is RiskLabel.BENIGN and self.confidence >= 0.5:
            return "clear"
        return "needs_review"

    def to_devin_risk_context(self) -> dict[str, Any]:
        """Return fields matching Devin's documented ``RiskContext`` contract.

        The security gateway remains the sole authorization authority. This
        mapping only supplies a risk observation for its independent decision.
        """
        available = (
            self.evidence_sufficient
            and self.risk_score is not None
            and self.label is not RiskLabel.UNKNOWN
        )
        return {
            "score": self.risk_score if available else None,
            "band": self.label.value,
            "category": self.label.value,
            "assessment_id": self.assessment_id,
            "available": available,
        }

    def to_devin_audit_fields(self) -> dict[str, Any]:
        """Return minimized fields for Devin's ``AuditLogger`` call.

        ``AuditLogger.log`` supplies the organization, actor and sequence. This
        mapping supplies only the trust-assessment category, action and reasons.
        """
        return {
            "organization_id": self.organization_id,
            "category": "trust.assessment",
            "action": "ml.multi_agent.assess",
            "resource_type": "security_case",
            "resource_id": str(self.case_id),
            "subject_ref": self.subject_ref,
            "request_id": self.request_id,
            "correlation_id": self.case_id,
            "decision": {
                "outcome": "advisory",
                "reason_codes": list(self.review.reasons),
            },
            "detail": (
                f"label={self.label.value}; coverage={self.coverage:.2f}; "
                f"review={self.review.required}"
            ),
            "caller_supplied_fields": ["actor_kind", "actor_ref"],
        }

    def to_approval_handoff(self) -> dict[str, Any]:
        """Return a review handoff for Devin's ``ApprovalEngine``.

        The ML layer never creates, approves or consumes an approval. This is a
        request-shaped description for the independent approval owner.
        """
        return {
            "action": "security.review",
            "resource_type": "security_case",
            "resource_id": str(self.case_id),
            "reason": "; ".join(self.review.reasons)[:512],
            "risk_ref": str(self.assessment_id),
            "risk_category": self.label.value,
            "context_summary": {
                "coverage": round(self.coverage, 4),
                "confidence": round(self.confidence, 4),
                "review_priority": self.review.priority.value,
            },
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
            "requires_verified_actor": True,
            "caller_supplied_fields": ["actor", "request_hash", "ttl"],
        }


def validate_case_limits(
    case: AssessmentCase,
    *,
    max_signals: int = 32,
    max_graph_nodes: int = 256,
    max_graph_relationships: int = 1024,
) -> None:
    """Reject a case that exceeds the configured resource envelope."""
    if case.threat is not None and len(case.threat.signals) > max_signals:
        raise ResourceLimitError("threat signal count exceeds the configured limit")
    if case.behavior is not None and len(case.behavior.signals) > max_signals:
        raise ResourceLimitError("behavior signal count exceeds the configured limit")
    if case.graph is not None:
        if len(case.graph.nodes) > max_graph_nodes:
            raise ResourceLimitError("graph node count exceeds the configured limit")
        if len(case.graph.relationships) > max_graph_relationships:
            raise ResourceLimitError(
                "graph relationship count exceeds the configured limit"
            )
