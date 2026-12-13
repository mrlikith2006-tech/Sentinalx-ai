"""Security Assessment Aggregator.

The aggregator combines independent agent assessments with confidence-aware
weights, detects disagreement, validates freshness, handles missing agents,
recommends human review and publishes minimized security events.

It never grants, denies or changes a permission. The final authorization
decision remains with Devin's independent security gateway. The Codex Astra
adapters in this module can clear or request review, but they cannot return
``block``.
"""
from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.multi_agent.agent_base import AssessmentAgent, check_freshness
from ml_engine.multi_agent.contracts import (
    ADVISORY_EFFECT,
    ADVISORY_LIMITATIONS,
    SCHEMA_VERSION,
    AgentAssessment,
    AgentContext,
    AgentContribution,
    AgentEvidence,
    AgentMessage,
    AgentRole,
    AgentStatus,
    AggregateAssessment,
    AssessmentCase,
    AssessmentExplanation,
    DisagreementReport,
    EventKind,
    EventPublication,
    EvidenceDirection,
    ExplanationContribution,
    Freshness,
    ResourceLimitError,
    ReviewPriority,
    ReviewRecommendation,
    RiskLabel,
    SecurityEvent,
    SecurityEventPublisher,
    content_hash,
    risk_label_for,
    sanitize_code,
    sanitize_text,
    utc_now,
    validate_case_limits,
)

logger = logging.getLogger("sentinel.ml.multi_agent")

_UNSET_HASH = "sha256:" + "0" * 64
_ROLE_ORDER = (AgentRole.THREAT, AgentRole.BEHAVIOR, AgentRole.GRAPH)


class AggregationError(RuntimeError):
    """The aggregator cannot produce a defensible assessment."""


class AggregationConfig(BaseModel):
    """Weights, thresholds and resource bounds for collaborative aggregation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    weights: dict[AgentRole, float] = Field(
        default_factory=lambda: {
            AgentRole.THREAT: 0.40,
            AgentRole.BEHAVIOR: 0.25,
            AgentRole.GRAPH: 0.35,
        }
    )
    mandatory_roles: tuple[AgentRole, ...] = ()
    min_coverage: float = Field(default=0.50, gt=0.0, le=1.0)
    review_coverage: float = Field(default=0.80, gt=0.0, le=1.0)
    low_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    high_threshold: float = Field(default=0.75, gt=0.0, lt=1.0)
    disagreement_threshold: float = Field(default=0.35, gt=0.0, le=1.0)
    conflict_threshold: float = Field(default=0.50, gt=0.0, le=1.0)
    review_confidence_floor: float = Field(default=0.50, ge=0.0, le=1.0)
    max_age_seconds: float = Field(default=300.0, gt=0.0, le=86_400.0)
    agent_timeout_seconds: float = Field(default=0.50, gt=0.0, le=30.0)
    workflow_timeout_seconds: float = Field(default=2.0, gt=0.0, le=120.0)
    max_agents: int = Field(default=8, ge=1, le=32)
    max_evidence: int = Field(default=16, ge=1, le=32)
    max_signals: int = Field(default=32, ge=1, le=32)
    max_graph_nodes: int = Field(default=256, ge=1, le=256)
    max_graph_relationships: int = Field(default=1024, ge=1, le=1024)
    event_timeout_seconds: float = Field(default=0.50, gt=0.0, le=10.0)

    @model_validator(mode="after")
    def _consistent(self) -> AggregationConfig:
        if not self.weights:
            raise ValueError("at least one agent weight is required")
        if any(weight <= 0.0 or not math.isfinite(weight) for weight in self.weights.values()):
            raise ValueError("agent weights must be positive and finite")
        if set(self.mandatory_roles) - set(self.weights):
            raise ValueError("mandatory roles must have configured weights")
        if not self.low_threshold < self.high_threshold:
            raise ValueError("low_threshold must be below high_threshold")
        if self.review_coverage < self.min_coverage:
            raise ValueError("review_coverage cannot be below min_coverage")
        if self.agent_timeout_seconds > self.workflow_timeout_seconds:
            raise ValueError("agent timeout cannot exceed the workflow timeout")
        if len(self.weights) > self.max_agents:
            raise ValueError("configured agents exceed max_agents")
        return self

    def fingerprint(self) -> str:
        return content_hash(self.model_dump(mode="json"))


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise AggregationError("timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _unavailable(
    role: AgentRole,
    *,
    status: AgentStatus,
    reason: str,
    assessed_at: datetime,
    observed_at: datetime | None = None,
    freshness: Freshness | None = None,
    source_hash: str = _UNSET_HASH,
    agent_id: str | None = None,
) -> AgentAssessment:
    return AgentAssessment(
        agent_id=agent_id or f"{role.value}-agent",
        role=role,
        status=status,
        label=RiskLabel.UNKNOWN,
        freshness=(
            freshness
            if freshness is not None
            else (Freshness.UNKNOWN if observed_at is None else Freshness.FRESH)
        ),
        observed_at=observed_at,
        assessed_at=assessed_at,
        reasons=(sanitize_code(reason),),
        source_hash=source_hash,
    )


def _freshness_for(
    request: Any, case: AssessmentCase, config: AggregationConfig
) -> Freshness:
    return check_freshness(
        getattr(request, "observed_at", None),
        as_of=case.as_of,
        max_age_seconds=config.max_age_seconds,
    )


def _contribution(
    *,
    role: AgentRole,
    assessment: AgentAssessment,
    configured_weight: float,
    effective_weight: float,
    total_effective: float,
    stale: bool,
) -> AgentContribution:
    usable = (
        assessment.status is AgentStatus.OK
        and not stale
        and assessment.risk_score is not None
        and assessment.confidence is not None
    )
    share = effective_weight / total_effective if total_effective > 0 else 0.0
    if not usable:
        share = 0.0
    risk = assessment.risk_score if usable else None
    direction = EvidenceDirection.NEUTRAL
    if risk is not None:
        direction = (
            EvidenceDirection.INCREASES
            if risk >= 0.5
            else EvidenceDirection.DECREASES
        )
    status = AgentStatus.STALE if stale else assessment.status
    reasons = tuple(assessment.reasons)
    if stale and "aggregator_freshness_revalidation_failed" not in reasons:
        reasons = (*reasons, "aggregator_freshness_revalidation_failed")
    return AgentContribution(
        agent_id=assessment.agent_id,
        role=role,
        status=status,
        risk_score=risk,
        confidence=assessment.confidence if usable else None,
        configured_weight=configured_weight,
        effective_weight=effective_weight if usable else 0.0,
        share=min(1.0, max(0.0, share)),
        freshness=assessment.freshness if not stale else Freshness.STALE,
        direction=direction,
        latency_ms=assessment.elapsed_ms,
        reasons=reasons,
    )


def detect_disagreement(
    contributions: Sequence[AgentContribution],
    config: AggregationConfig,
) -> DisagreementReport:
    """Measure pairwise and weighted disagreement among usable agents.

    Only agents whose confidence meets ``review_confidence_floor`` can
    substantiate disagreement. A low-confidence assessment still contributes
    its weighted risk, but its dissent is too unreliable to withhold the
    aggregate label.
    """
    usable = [
        item
        for item in contributions
        if item.status is AgentStatus.OK
        and item.risk_score is not None
        and item.confidence is not None
        and item.confidence >= config.review_confidence_floor
        and item.effective_weight > 0.0
    ]
    if len(usable) < 2:
        return DisagreementReport(
            available=False,
            agent_count=len(usable),
            threshold=config.disagreement_threshold,
            reasons=("fewer_than_two_usable_agents",) if usable else (),
        )
    deltas: list[float] = []
    for index, first in enumerate(usable):
        for second in usable[index + 1 :]:
            deltas.append(
                abs((first.risk_score or 0.0) - (second.risk_score or 0.0))
            )
    max_delta = max(deltas) if deltas else 0.0
    total_weight = sum(item.effective_weight for item in usable)
    mean = (
        sum(
            (item.risk_score or 0.0) * item.effective_weight
            for item in usable
        )
        / total_weight
        if total_weight > 0
        else 0.0
    )
    variance = (
        sum(
            ((item.risk_score or 0.0) - mean) ** 2 * item.effective_weight
            for item in usable
        )
        / total_weight
        if total_weight > 0
        else 0.0
    )
    weighted_std = min(1.0, math.sqrt(max(0.0, variance)))
    label_groups: dict[str, list[str]] = {}
    for item in usable:
        label = item.risk_score is not None and risk_label_for(
            item.risk_score,
            low=config.low_threshold,
            high=config.high_threshold,
        )
        key = label.value if label else RiskLabel.UNKNOWN.value
        label_groups.setdefault(key, []).append(item.agent_id)
    labels = set(label_groups)
    conflicting = len(labels) > 1 and (
        {RiskLabel.BENIGN.value, RiskLabel.HIGH_RISK.value} <= labels
        or max_delta >= config.conflict_threshold
    )
    severe = max_delta >= config.disagreement_threshold or conflicting
    reasons: list[str] = []
    if max_delta >= config.disagreement_threshold:
        reasons.append("pairwise_delta_threshold")
    if conflicting:
        reasons.append("conflicting_labels")
    if weighted_std >= config.disagreement_threshold / 2.0:
        reasons.append("weighted_dispersion")
    return DisagreementReport(
        available=True,
        agent_count=len(usable),
        max_pairwise_delta=max_delta,
        weighted_std=weighted_std,
        threshold=config.disagreement_threshold,
        severe=severe,
        conflicting_labels=conflicting,
        label_groups={
            key: tuple(sorted(value)) for key, value in sorted(label_groups.items())
        },
        reasons=tuple(reasons),
    )


def recommend_review(
    *,
    label: RiskLabel,
    confidence: float,
    coverage: float,
    evidence_sufficient: bool,
    degraded: bool,
    disagreement: DisagreementReport,
    contributions: Sequence[AgentContribution],
    config: AggregationConfig,
    extra_reasons: Sequence[str] = (),
) -> ReviewRecommendation:
    """Derive a human review recommendation from the aggregate evidence."""
    reasons: list[str] = []
    mandatory_missing = [
        item.role.value
        for item in contributions
        if item.role in config.mandatory_roles
        and item.status is not AgentStatus.OK
    ]
    if mandatory_missing:
        reasons.append("mandatory_agent_missing")
    if not evidence_sufficient:
        reasons.append("insufficient_evidence")
    if label in {RiskLabel.SUSPICIOUS, RiskLabel.HIGH_RISK, RiskLabel.UNKNOWN}:
        reasons.append(f"label_{label.value.lower()}")
    if confidence < config.review_confidence_floor:
        reasons.append("low_confidence")
    if coverage < config.review_coverage:
        reasons.append("reduced_coverage")
    if disagreement.severe:
        reasons.append("agent_disagreement")
    if degraded:
        reasons.append("degraded_agent")
    reasons.extend(sanitize_code(item) for item in extra_reasons)
    reasons = list(dict.fromkeys(reasons))
    if not reasons:
        return ReviewRecommendation()
    if (
        label is RiskLabel.HIGH_RISK
        or bool(mandatory_missing)
        or "event_publication_failed" in reasons
        or any(
            item.status in {AgentStatus.TIMEOUT, AgentStatus.ERROR}
            for item in contributions
        )
    ):
        priority = ReviewPriority.HIGH
    elif label in {RiskLabel.SUSPICIOUS, RiskLabel.UNKNOWN}:
        priority = ReviewPriority.NORMAL
    else:
        priority = ReviewPriority.LOW
    return ReviewRecommendation(
        required=True,
        priority=priority,
        reasons=tuple(reasons[:16]),
    )


def _build_explanation(
    *,
    label: RiskLabel,
    risk: float | None,
    confidence: float,
    coverage: float,
    contributions: Sequence[AgentContribution],
    disagreement: DisagreementReport,
    review: ReviewRecommendation,
    degraded: bool,
    evidence_by_role: Mapping[AgentRole, tuple[AgentEvidence, ...]],
) -> AssessmentExplanation:
    usable = [
        item
        for item in contributions
        if item.status is AgentStatus.OK and item.risk_score is not None
    ]
    headline = f"Collaborative assessment: {label.value}"
    narrative = (
        f"The collaborative assessment is {label.value}"
        + (f" with advisory risk {risk:.2f}" if risk is not None else " with no usable risk score")
        + f" at confidence {confidence:.2f} and effective coverage {coverage:.2f}. "
        f"{len(usable)} of {len(contributions)} configured agents supplied usable, "
        "fresh evidence. "
        + (
            "The agents disagree beyond the configured threshold, so the label is "
            "withheld as UNKNOWN for human review. "
            if disagreement.severe
            else "No severe disagreement was measured. "
        )
        + (
            "One or more agents were unavailable, stale or failed, so the aggregate "
            "is degraded. "
            if degraded
            else ""
        )
        + (
            "Human review is recommended."
            if review.required
            else "No human review is recommended by the configured policy."
        )
    )
    explanation_items: list[ExplanationContribution] = []
    for item in usable:
        explanation_items.append(
            ExplanationContribution(
                agent_id=item.agent_id,
                label=f"{item.role.value} risk",
                contribution=(item.risk_score or 0.0) * item.share,
                direction=item.direction,
                description=(
                    f"Advisory risk {item.risk_score:.2f} at confidence "
                    f"{item.confidence:.2f}; effective weight {item.effective_weight:.3f}."
                ),
            )
        )
        for evidence in evidence_by_role.get(item.role, ())[:2]:
            explanation_items.append(
                ExplanationContribution(
                    agent_id=item.agent_id,
                    label=f"{item.role.value}:{evidence.label}",
                    contribution=evidence.contribution * item.share,
                    direction=evidence.direction,
                    description=sanitize_text(evidence.description, max_length=320),
                )
            )
    explanation_items = explanation_items[:8]
    top_factors = tuple(
        f"{item.label} ({item.direction.value})"
        for item in sorted(
            explanation_items, key=lambda entry: -abs(entry.contribution)
        )[:5]
    )
    disagreement_summary = (
        f"Max pairwise delta {disagreement.max_pairwise_delta:.2f}; "
        f"weighted std {disagreement.weighted_std:.2f}; "
        f"severe={disagreement.severe}."
        if disagreement.available
        else "Fewer than two usable agents; disagreement is not estimable."
    )
    coverage_summary = (
        f"{len(usable)}/{len(contributions)} agents usable; "
        f"effective coverage {coverage:.2f}."
    )
    review_summary = (
        f"Human review recommended ({review.priority.value}): "
        + ", ".join(review.reasons)
        if review.required
        else "No human review recommended by the configured policy."
    )
    caveats: list[str] = []
    if disagreement.severe:
        caveats.append(
            "Agents disagreed beyond the configured threshold; the aggregate label is UNKNOWN."
        )
    if degraded:
        caveats.append(
            "A missing, stale, timed-out or failed agent is not evidence of benign activity."
        )
    if coverage < 1.0:
        caveats.append("Coverage is below one; the aggregate excludes unusable evidence.")
    if label is RiskLabel.UNKNOWN:
        caveats.append("UNKNOWN must not be interpreted as benign or as an authorization.")
    return AssessmentExplanation(
        headline=headline,
        narrative=narrative,
        contributions=tuple(explanation_items),
        top_factors=top_factors,
        disagreement_summary=disagreement_summary,
        coverage_summary=coverage_summary,
        review_summary=review_summary,
        caveats=tuple(caveats),
        limitations=ADVISORY_LIMITATIONS,
    )


def aggregate_messages(
    case: AssessmentCase,
    messages: Sequence[AgentMessage],
    config: AggregationConfig,
    *,
    workflow_id: UUID,
    clock: Callable[[], datetime] = utc_now,
    extra_review_reasons: Sequence[str] = (),
    event_publication: EventPublication = EventPublication.NOT_CONFIGURED,
    event_ids: Sequence[UUID] = (),
    assessment_id: UUID | None = None,
) -> AggregateAssessment:
    """Aggregate already-collected independent messages without running agents."""
    by_role: dict[AgentRole, AgentMessage] = {}
    for message in messages:
        if message.workflow_id != workflow_id:
            raise AggregationError("message workflow does not match the aggregate")
        if message.sender in by_role:
            raise AggregationError(f"duplicate assessment for {message.sender.value}")
        by_role[message.sender] = message
    if set(by_role) - set(config.weights):
        raise AggregationError("message role has no configured weight")
    assessed_at = _aware(clock())
    contributions: list[AgentContribution] = []
    evidence_by_role: dict[AgentRole, tuple[AgentEvidence, ...]] = {}
    for role in _ROLE_ORDER:
        if role not in config.weights:
            continue
        weight = float(config.weights[role])
        message = by_role.get(role)
        if message is None:
            assessment = _unavailable(
                role,
                status=AgentStatus.UNAVAILABLE,
                reason="agent_not_reported",
                assessed_at=assessed_at,
            )
            stale = False
        else:
            assessment = message.assessment
            revalidated = check_freshness(
                assessment.observed_at,
                as_of=case.as_of,
                max_age_seconds=config.max_age_seconds,
            )
            stale = (
                assessment.status is AgentStatus.OK
                and revalidated is not Freshness.FRESH
            )
            if stale:
                assessment = _unavailable(
                    role,
                    status=AgentStatus.STALE,
                    reason="aggregator_freshness_revalidation_failed",
                    assessed_at=assessed_at,
                    observed_at=assessment.observed_at,
                    freshness=revalidated,
                    source_hash=assessment.source_hash,
                    agent_id=assessment.agent_id,
                )
            evidence_by_role[role] = assessment.evidence
        usable = (
            assessment.status is AgentStatus.OK
            and not stale
            and assessment.risk_score is not None
            and assessment.confidence is not None
        )
        effective = (
            weight * (assessment.confidence or 0.0) if usable else 0.0
        )
        contributions.append(
            _contribution(
                role=role,
                assessment=assessment,
                configured_weight=weight,
                effective_weight=effective,
                total_effective=1.0,
                stale=stale,
            )
        )
    total_effective = sum(item.effective_weight for item in contributions)
    total_configured = sum(float(config.weights[role]) for role in config.weights)
    # Coverage measures the fraction of configured agent weight backed by
    # confident, usable evidence. Confidence already discounts the risk
    # contribution through effective_weight; counting it again here would
    # penalize a single confident agent twice.
    confident_weight = sum(
        item.configured_weight
        for item in contributions
        if item.status is AgentStatus.OK
        and item.risk_score is not None
        and item.confidence is not None
        and item.confidence >= config.review_confidence_floor
        and item.effective_weight > 0.0
    )
    coverage = confident_weight / total_configured if total_configured else 0.0
    # Recompute shares now that the denominator is known.
    contributions = [
        item.model_copy(
            update={
                "share": (
                    item.effective_weight / total_effective
                    if total_effective > 0
                    else 0.0
                )
            }
        )
        for item in contributions
    ]
    usable = [
        item
        for item in contributions
        if item.status is AgentStatus.OK and item.risk_score is not None
    ]
    mandatory_missing = any(
        item.role in config.mandatory_roles
        and item.status is not AgentStatus.OK
        for item in contributions
    )
    degraded = any(
        item.status is not AgentStatus.OK for item in contributions
    )
    disagreement = detect_disagreement(contributions, config)
    if not usable:
        risk: float | None = None
        confidence = 0.0
        label = RiskLabel.UNKNOWN
        sufficient = False
    else:
        risk = sum(
            (item.risk_score or 0.0) * item.effective_weight
            for item in usable
        ) / total_effective
        mean_confidence = sum(
            (item.confidence or 0.0) * item.effective_weight
            for item in usable
        ) / total_effective
        confidence = max(
            0.0,
            min(
                1.0,
                mean_confidence * (0.55 + 0.45 * coverage)
                * (0.60 if disagreement.severe else 1.0),
            ),
        )
        # Evidence is sufficient only when every configured agent produced a
        # usable assessment; a missing, stale, timed-out or failed agent means
        # the ensemble did not fully weigh in, regardless of coverage.
        sufficient = (
            coverage >= config.min_coverage
            and not mandatory_missing
            and not degraded
        )
        if sufficient and not disagreement.severe:
            label = risk_label_for(
                risk,
                low=config.low_threshold,
                high=config.high_threshold,
            )
        else:
            label = RiskLabel.UNKNOWN
            sufficient = False
    review = recommend_review(
        label=label,
        confidence=confidence,
        coverage=coverage,
        evidence_sufficient=sufficient,
        degraded=degraded,
        disagreement=disagreement,
        contributions=contributions,
        config=config,
        extra_reasons=extra_review_reasons,
    )
    explanation = _build_explanation(
        label=label,
        risk=risk,
        confidence=confidence,
        coverage=coverage,
        contributions=contributions,
        disagreement=disagreement,
        review=review,
        degraded=degraded,
        evidence_by_role=evidence_by_role,
    )
    return AggregateAssessment(
        assessment_id=assessment_id or uuid4(),
        workflow_id=workflow_id,
        case_id=case.case_id,
        organization_id=case.organization_id,
        request_id=case.request_id,
        subject_ref=case.subject_ref,
        assessed_at=assessed_at,
        as_of=case.as_of,
        label=label,
        risk_score=risk,
        confidence=confidence,
        coverage=coverage,
        evidence_sufficient=sufficient,
        degraded=degraded,
        contributions=tuple(contributions),
        disagreement=disagreement,
        review=review,
        explanation=explanation,
        event_publication=event_publication,
        event_ids=tuple(event_ids),
    )


class DecisionAggregator:
    """Runs independent agents and produces one advisory collaborative assessment."""

    def __init__(
        self,
        agents: Mapping[AgentRole, AssessmentAgent],
        *,
        config: AggregationConfig | None = None,
        publisher: SecurityEventPublisher | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.config = config or AggregationConfig()
        if len(agents) > self.config.max_agents:
            raise AggregationError("too many registered agents")
        seen_ids: set[str] = set()
        for role, agent in agents.items():
            if role not in self.config.weights:
                raise AggregationError(f"agent role {role.value} has no configured weight")
            if agent.role is not role:
                raise AggregationError("registered agent role does not match its key")
            if agent.agent_id in seen_ids:
                raise AggregationError("agent ids must be unique")
            seen_ids.add(agent.agent_id)
        self.agents = dict(agents)
        self.publisher = publisher
        self._clock = clock
        self._started = False
        self._startup_failures: set[AgentRole] = set()

    def info(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "config_fingerprint": self.config.fingerprint(),
            "agents": {
                role.value: agent.agent_id for role, agent in self.agents.items()
            },
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
            "authorization_evaluated": False,
            "decision_authority": "external_security_gateway",
        }

    async def start(self) -> None:
        self._startup_failures.clear()
        for role, agent in self.agents.items():
            try:
                await asyncio.wait_for(
                    agent.start(), timeout=self.config.agent_timeout_seconds
                )
            except Exception:  # noqa: BLE001 - unavailable agent is explicit evidence
                self._startup_failures.add(role)
                logger.warning(
                    '{"event":"multi_agent.agent_start_failed","role":"%s"}',
                    role.value,
                )
        self._started = True

    async def stop(self) -> None:
        for agent in self.agents.values():
            try:
                await asyncio.wait_for(
                    agent.stop(), timeout=self.config.agent_timeout_seconds
                )
            except Exception:  # noqa: BLE001 - shutdown isolation
                logger.warning('{"event":"multi_agent.agent_stop_failed"}')
        self._started = False

    async def assess(
        self, case: AssessmentCase, *, workflow_id: UUID | None = None
    ) -> AggregateAssessment:
        """Run every configured agent independently and aggregate the messages."""
        if not isinstance(case, AssessmentCase):
            raise AggregationError("assess requires an AssessmentCase")
        run_id = workflow_id or case.case_id
        extra_reasons: list[str] = []
        try:
            validate_case_limits(
                case,
                max_signals=self.config.max_signals,
                max_graph_nodes=self.config.max_graph_nodes,
                max_graph_relationships=self.config.max_graph_relationships,
            )
        except ResourceLimitError:
            extra_reasons.append("resource_limit_exceeded")
        context = AgentContext(
            workflow_id=run_id,
            case_id=case.case_id,
            as_of=case.as_of,
            timeout_seconds=self.config.agent_timeout_seconds,
            max_age_seconds=self.config.max_age_seconds,
            max_evidence=self.config.max_evidence,
        )
        tasks: dict[asyncio.Task[AgentAssessment], AgentRole] = {}
        for role in _ROLE_ORDER:
            if role not in self.config.weights:
                continue
            agent = self.agents.get(role)
            request = case.input_for(role)
            if agent is None or role in self._startup_failures:
                assessment = _unavailable(
                    role,
                    status=AgentStatus.UNAVAILABLE,
                    reason="agent_not_registered",
                    assessed_at=self._clock(),
                    observed_at=getattr(request, "observed_at", None),
                    freshness=_freshness_for(request, case, self.config),
                )
                tasks[asyncio.create_task(_immediate(assessment))] = role
            elif request is None:
                assessment = _unavailable(
                    role,
                    status=AgentStatus.UNAVAILABLE,
                    reason="evidence_not_supplied",
                    assessed_at=self._clock(),
                )
                tasks[asyncio.create_task(_immediate(assessment))] = role
            elif extra_reasons:
                assessment = _unavailable(
                    role,
                    status=AgentStatus.UNAVAILABLE,
                    reason="resource_limit_exceeded",
                    assessed_at=self._clock(),
                    observed_at=getattr(request, "observed_at", None),
                    freshness=_freshness_for(request, case, self.config),
                )
                tasks[asyncio.create_task(_immediate(assessment))] = role
            else:
                tasks[
                    asyncio.create_task(
                        self._run_agent(agent, request, context, role)
                    )
                ] = role
        done, pending = await asyncio.wait(
            tasks, timeout=self.config.workflow_timeout_seconds
        )
        for task in pending:
            task.cancel()
        if pending:
            extra_reasons.append("workflow_timeout")
        assessments: dict[AgentRole, AgentAssessment] = {}
        for task in done:
            role = tasks[task]
            try:
                assessments[role] = task.result()
            except Exception:  # noqa: BLE001 - isolate a failed agent
                assessments[role] = _unavailable(
                    role,
                    status=AgentStatus.ERROR,
                    reason="agent_task_failed",
                    assessed_at=self._clock(),
                )
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
            for task in pending:
                role = tasks[task]
                assessments[role] = _unavailable(
                    role,
                    status=AgentStatus.TIMEOUT,
                    reason="workflow_timeout",
                    assessed_at=self._clock(),
                )
        messages: list[AgentMessage] = []
        for role in _ROLE_ORDER:
            if role not in self.config.weights:
                continue
            assessment = assessments.get(role) or _unavailable(
                role,
                status=AgentStatus.UNAVAILABLE,
                reason="agent_not_reported",
                assessed_at=self._clock(),
            )
            messages.append(
                AgentMessage(
                    workflow_id=run_id,
                    correlation_id=case.request_id,
                    sender=role,
                    sent_at=self._clock(),
                    assessment=assessment,
                    withheld=assessment.status is not AgentStatus.OK,
                )
            )
        base = aggregate_messages(
            case,
            messages,
            self.config,
            workflow_id=run_id,
            clock=self._clock,
            extra_review_reasons=extra_reasons,
        )
        publication, event_ids, publish_reason = await self._publish(base)
        if publish_reason:
            extra_reasons.append(publish_reason)
        return aggregate_messages(
            case,
            messages,
            self.config,
            workflow_id=run_id,
            clock=self._clock,
            extra_review_reasons=extra_reasons,
            event_publication=publication,
            event_ids=event_ids,
            assessment_id=base.assessment_id,
        )

    async def assess_role(
        self, role: AgentRole, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        """Run one agent without seeing any other agent's output."""
        agent = self.agents.get(role)
        if agent is None:
            return _unavailable(
                role,
                status=AgentStatus.UNAVAILABLE,
                reason="agent_not_registered",
                assessed_at=self._clock(),
                observed_at=getattr(request, "observed_at", None),
                freshness=check_freshness(
                    getattr(request, "observed_at", None),
                    as_of=context.as_of,
                    max_age_seconds=context.max_age_seconds,
                ),
            )
        return await self._run_agent(agent, request, context, role)

    async def _run_agent(
        self,
        agent: AssessmentAgent,
        request: BaseModel,
        context: AgentContext,
        role: AgentRole,
    ) -> AgentAssessment:
        try:
            return await asyncio.wait_for(
                agent.assess(request, context),
                timeout=self.config.agent_timeout_seconds,
            )
        except TimeoutError:
            return _unavailable(
                role,
                status=AgentStatus.TIMEOUT,
                reason="agent_execution_timeout",
                assessed_at=self._clock(),
                observed_at=getattr(request, "observed_at", None),
                freshness=check_freshness(
                    getattr(request, "observed_at", None),
                    as_of=context.as_of,
                    max_age_seconds=context.max_age_seconds,
                ),
            )
        except Exception:  # noqa: BLE001 - isolate an untrusted agent failure
            return _unavailable(
                role,
                status=AgentStatus.ERROR,
                reason="agent_execution_error",
                assessed_at=self._clock(),
                observed_at=getattr(request, "observed_at", None),
                freshness=check_freshness(
                    getattr(request, "observed_at", None),
                    as_of=context.as_of,
                    max_age_seconds=context.max_age_seconds,
                ),
            )

    async def _publish(
        self, aggregate: AggregateAssessment
    ) -> tuple[EventPublication, tuple[UUID, ...], str | None]:
        if self.publisher is None:
            return EventPublication.NOT_CONFIGURED, (), None
        events: list[SecurityEvent] = [
            SecurityEvent(
                correlation_id=aggregate.request_id,
                organization_id=aggregate.organization_id,
                subject_ref=aggregate.subject_ref,
                occurred_at=aggregate.assessed_at,
                kind=EventKind.SECURITY_ASSESSED,
                assessment_id=aggregate.assessment_id,
                risk_band=aggregate.label.value,
                reason_codes=aggregate.review.reasons or ("assessment_completed",),
            )
        ]
        if aggregate.degraded:
            failed = tuple(
                f"{item.role.value}:{item.status.value}"
                for item in aggregate.contributions
                if item.status is not AgentStatus.OK
            )
            events.append(
                SecurityEvent(
                    correlation_id=aggregate.request_id,
                    organization_id=aggregate.organization_id,
                    subject_ref=aggregate.subject_ref,
                    occurred_at=aggregate.assessed_at,
                    kind=EventKind.SERVICE_FAILED,
                    assessment_id=aggregate.assessment_id,
                    risk_band=aggregate.label.value,
                    reason_codes=failed,
                )
            )
        if aggregate.label is RiskLabel.HIGH_RISK:
            events.append(
                SecurityEvent(
                    correlation_id=aggregate.request_id,
                    organization_id=aggregate.organization_id,
                    subject_ref=aggregate.subject_ref,
                    occurred_at=aggregate.assessed_at,
                    kind=EventKind.RISK_UPDATED,
                    assessment_id=aggregate.assessment_id,
                    risk_band=aggregate.label.value,
                    reason_codes=("high_risk_assessment",),
                )
            )
        published: list[UUID] = []
        failed = False
        for event in events:
            try:
                await asyncio.wait_for(
                    self.publisher.publish(event),
                    timeout=self.config.event_timeout_seconds,
                )
            except Exception:  # noqa: BLE001 - publication failure is explicit evidence
                failed = True
                logger.warning(
                    '{"event":"multi_agent.event_publish_failed","kind":"%s"}',
                    event.kind.value,
                )
            else:
                published.append(event.event_id)
        return (
            EventPublication.FAILED if failed else EventPublication.PUBLISHED,
            tuple(published),
            "event_publication_failed" if failed else None,
        )


async def _immediate(assessment: AgentAssessment) -> AgentAssessment:
    return assessment


class InMemoryCaseStore:
    """Bounded case store used by the Codex adapter in tests and local wiring."""

    def __init__(self, max_entries: int = 256) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self.max_entries = max_entries
        self._cases: dict[UUID, AssessmentCase] = {}

    def put(self, case: AssessmentCase) -> None:
        if len(self._cases) >= self.max_entries and case.case_id not in self._cases:
            oldest = next(iter(self._cases))
            del self._cases[oldest]
        self._cases[case.case_id] = case

    def get(self, case_id: UUID) -> AssessmentCase | None:
        return self._cases.get(case_id)


class CodexAstraAgentAdapter:
    """Expose one independent ML agent through Codex Astra's ``RuntimeAgent``.

    The adapter ignores ``task.upstream`` by design. A runtime agent must produce
    its own assessment, not echo a peer's conclusion. It never returns the
    ``block`` signal; it can clear or request review, and the independent gateway
    retains authorization authority.
    """

    def __init__(
        self,
        role: AgentRole,
        aggregator: DecisionAggregator,
        cases: InMemoryCaseStore | Callable[[UUID], AssessmentCase | None],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.role = role
        self.aggregator = aggregator
        self._cases = cases
        self._clock = clock
        self.agent_id = f"codex-{role.value}"

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def _lookup(self, case_id: UUID) -> AssessmentCase | None:
        if callable(self._cases):
            return self._cases(case_id)
        return self._cases.get(case_id)

    async def assess(self, task: Any) -> Any:
        from backend.contracts.runtime_agents import Finding, Signal

        case = self._lookup(task.context.evidence_ref) or self._lookup(
            task.workflow_id
        )
        if case is None:
            return Finding(signal=Signal.UNAVAILABLE)
        request = case.input_for(self.role)
        if request is None:
            return Finding(signal=Signal.UNAVAILABLE)
        context = AgentContext(
            workflow_id=task.workflow_id,
            case_id=case.case_id,
            as_of=case.as_of,
            timeout_seconds=self.aggregator.config.agent_timeout_seconds,
            max_age_seconds=self.aggregator.config.max_age_seconds,
            max_evidence=self.aggregator.config.max_evidence,
        )
        assessment = await self.aggregator.assess_role(
            self.role, request, context
        )
        signal = Signal(assessment.to_signal())
        return Finding(signal=signal, evidence_ref=case.case_id)


class CodexAstraSignalAggregator:
    """Conservative adapter for Codex Astra's ``Aggregator`` protocol."""

    def combine(self, findings: Sequence[Any]) -> Any:
        from backend.contracts.runtime_agents import Signal

        signals = [message.finding.signal for message in findings]
        if Signal.BLOCK in signals:
            return Signal.BLOCK
        if Signal.UNAVAILABLE in signals:
            return Signal.UNAVAILABLE
        if Signal.REVIEW in signals:
            return Signal.REVIEW
        return Signal.CLEAR


class DevinSecurityContract:
    """Documented, read-only handoff to Devin's security interfaces.

    This class imports no security module and calls no policy or approval API.
    It maps the advisory aggregate onto the field shapes documented by
    ``security.zero_trust.policy_engine.RiskContext``,
    ``security.audit.audit_logger.AuditLogger`` and
    ``security.human_approval.approval_engine.ApprovalEngine``.
    """

    @staticmethod
    def risk_context(aggregate: AggregateAssessment) -> dict[str, Any]:
        return aggregate.to_devin_risk_context()

    @staticmethod
    def audit_fields(aggregate: AggregateAssessment) -> dict[str, Any]:
        return aggregate.to_devin_audit_fields()

    @staticmethod
    def approval_handoff(aggregate: AggregateAssessment) -> dict[str, Any]:
        return aggregate.to_approval_handoff()

    @staticmethod
    def contract_info() -> dict[str, Any]:
        return {
            "consumer": "Devin security interfaces",
            "risk_context_fields": [
                "score",
                "band",
                "category",
                "assessment_id",
                "available",
            ],
            "audit_category": "trust.assessment",
            "approval_action": "security.review",
            "advisory": True,
            "authorization_effect": ADVISORY_EFFECT,
            "grants_permission": False,
            "denies_permission": False,
            "approves_request": False,
            "executes_tools": False,
            "modifies_policy": False,
        }
