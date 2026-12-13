"""Tests for the advisory collaborative runtime intelligence agents.

These tests exercise the standardized agent interface, typed inter-agent
messages, independent scoring, confidence-aware aggregation, disagreement and
missing-agent handling, freshness revalidation, timeout and resource isolation,
structured explanations, security-event publication and the documented Codex
Astra and Devin field-shape adapters.

Every case is synthetic. No test asserts that an agent grants, denies or changes
a permission, and no test treats an advisory risk score as proof of malicious
intent.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, ValidationError

from backend.contracts.runtime_agents import (
    Finding,
    Role,
    Signal,
    Task,
    WorkflowContext,
)
from backend.contracts.runtime_agents import (
    Message as CodexMessage,
)
from backend.contracts.security_events import Event as BackendEvent
from ml_engine.multi_agent.agent_base import (
    AgentRuntimeConfig,
    AssessmentAgent,
    BaseAssessmentAgent,
)
from ml_engine.multi_agent.behavior_analysis_agent import BehaviorAnalysisAgent
from ml_engine.multi_agent.contracts import (
    ADVISORY_EFFECT,
    ADVISORY_LIMITATIONS,
    AgentAssessment,
    AgentContext,
    AgentMessage,
    AgentRole,
    AgentStatus,
    AggregateAssessment,
    AssessmentCase,
    BehaviorInput,
    BehaviorSignal,
    EventKind,
    EventPublication,
    EvidenceDirection,
    Freshness,
    GraphNodeRisk,
    GraphRelationshipRisk,
    GraphRiskInput,
    InMemorySecurityEventPublisher,
    ResourceLimitError,
    ReviewPriority,
    RiskLabel,
    SecurityEvent,
    ThreatInput,
    ThreatSignal,
    content_hash,
    risk_label_for,
    sanitize_code,
    sanitize_text,
    validate_case_limits,
)
from ml_engine.multi_agent.decision_aggregator import (
    AggregationConfig,
    AggregationError,
    CodexAstraAgentAdapter,
    CodexAstraSignalAggregator,
    DecisionAggregator,
    DevinSecurityContract,
    InMemoryCaseStore,
    aggregate_messages,
)
from ml_engine.multi_agent.experiment import (
    ExperimentConfig,
    binary_metrics,
    generate_cases,
    render_readme,
    render_report,
    run_experiment,
)
from ml_engine.multi_agent.risk_analysis_agent import GraphRiskAnalysisAgent
from ml_engine.multi_agent.threat_detection_agent import ThreatDetectionAgent

NOW = datetime(2026, 1, 1, tzinfo=UTC)
WORKFLOW_ID = uuid4()


# ---------------------------------------------------------------------------
# Synthetic builders
# ---------------------------------------------------------------------------


def _threat(
    severity: float = 0.1,
    *,
    observed_at: datetime = NOW - timedelta(seconds=1),
    known: bool = False,
    confidence: float = 0.9,
    description: str = "Synthetic minimized threat signal.",
) -> ThreatInput:
    return ThreatInput(
        observed_at=observed_at,
        signals=(
            ThreatSignal(
                code="synthetic_signal",
                severity=severity,
                confidence=confidence,
                source="synthetic_source",
                description=description,
            ),
        ),
        known_indicator=known,
    )


def _behavior(
    deviation: float = 0.2,
    *,
    observed_at: datetime = NOW - timedelta(seconds=1),
    count: int = 1,
) -> BehaviorInput:
    return BehaviorInput(
        observed_at=observed_at,
        signals=tuple(
            BehaviorSignal(
                signal=f"behavior_{index}",
                deviation=deviation,
                confidence=0.8,
                weight=1.0,
                description="Synthetic behavioural deviation.",
            )
            for index in range(count)
        ),
    )


def _graph(
    risk: float = 0.1,
    *,
    observed_at: datetime = NOW - timedelta(seconds=1),
    anomaly: float = 0.05,
    nodes: int = 1,
) -> GraphRiskInput:
    return GraphRiskInput(
        observed_at=observed_at,
        snapshot_id="synthetic-snapshot",
        nodes=tuple(
            GraphNodeRisk(
                node_id=f"node_{index}",
                risk_score=risk,
                confidence=0.9,
                risk_label="SYNTHETIC",
                anomaly_score=0.1,
            )
            for index in range(nodes)
        ),
        relationships=(
            GraphRelationshipRisk(
                edge_id="edge_0",
                edge_type="synthetic_access",
                source_id="node_0",
                target_id="node_0",
                risk_score=risk,
                confidence=0.9,
            ),
        ),
        graph_anomaly_score=anomaly,
    )


def _case(
    *,
    as_of: datetime = NOW,
    threat: ThreatInput | None = None,
    behavior: BehaviorInput | None = None,
    graph: GraphRiskInput | None = None,
) -> AssessmentCase:
    return AssessmentCase(
        organization_id=uuid4(),
        request_id=uuid4(),
        subject_ref=uuid4(),
        as_of=as_of,
        threat=threat if threat is not None else _threat(),
        behavior=behavior if behavior is not None else _behavior(),
        graph=graph if graph is not None else _graph(),
    )


def _context(
    case: AssessmentCase,
    *,
    timeout: float = 0.5,
    max_age: float = 300.0,
) -> AgentContext:
    return AgentContext(
        workflow_id=WORKFLOW_ID,
        case_id=case.case_id,
        as_of=case.as_of,
        timeout_seconds=timeout,
        max_age_seconds=max_age,
        max_evidence=8,
    )


def _runtime_config(
    role: AgentRole,
    *,
    agent_id: str | None = None,
    max_age: float = 300.0,
) -> AgentRuntimeConfig:
    return AgentRuntimeConfig(
        agent_id=agent_id or f"{role.value}-agent",
        role=role,
        max_age_seconds=max_age,
    )


def _ok(
    role: AgentRole,
    risk: float,
    confidence: float,
    *,
    observed_at: datetime = NOW - timedelta(seconds=1),
    agent_id: str | None = None,
) -> AgentAssessment:
    return AgentAssessment(
        agent_id=agent_id or f"{role.value}-agent",
        role=role,
        status=AgentStatus.OK,
        risk_score=risk,
        confidence=confidence,
        label=risk_label_for(risk),
        freshness=Freshness.FRESH,
        observed_at=observed_at,
        assessed_at=NOW,
    )


def _unavailable(
    role: AgentRole,
    status: AgentStatus = AgentStatus.UNAVAILABLE,
    *,
    observed_at: datetime | None = None,
    agent_id: str | None = None,
) -> AgentAssessment:
    return AgentAssessment(
        agent_id=agent_id or f"{role.value}-agent",
        role=role,
        status=status,
        label=RiskLabel.UNKNOWN,
        freshness=Freshness.FRESH if observed_at else Freshness.UNKNOWN,
        observed_at=observed_at,
        assessed_at=NOW,
        reasons=("synthetic_unavailable",),
    )


def _message(
    role: AgentRole,
    assessment: AgentAssessment,
    *,
    workflow_id: UUID = WORKFLOW_ID,
) -> AgentMessage:
    return AgentMessage(
        workflow_id=workflow_id,
        correlation_id=uuid4(),
        sender=role,
        sent_at=NOW,
        assessment=assessment,
        withheld=assessment.status is not AgentStatus.OK,
    )


def _aggregate(
    case: AssessmentCase,
    messages: tuple[AgentMessage, ...],
    config: AggregationConfig | None = None,
) -> AggregateAssessment:
    return aggregate_messages(
        case,
        messages,
        config or AggregationConfig(),
        workflow_id=WORKFLOW_ID,
        clock=lambda: NOW + timedelta(seconds=1),
    )


def _agents() -> dict[AgentRole, BaseAssessmentAgent]:
    return {
        AgentRole.THREAT: ThreatDetectionAgent(_runtime_config(AgentRole.THREAT)),
        AgentRole.BEHAVIOR: BehaviorAnalysisAgent(
            _runtime_config(AgentRole.BEHAVIOR)
        ),
        AgentRole.GRAPH: GraphRiskAnalysisAgent(_runtime_config(AgentRole.GRAPH)),
    }


# ---------------------------------------------------------------------------
# Contracts and boundaries
# ---------------------------------------------------------------------------


def test_assessment_contract_enforces_advisory_and_status_invariants():
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="threat",
            role=AgentRole.THREAT,
            status=AgentStatus.UNAVAILABLE,
            assessed_at=NOW,
            risk_score=0.5,
        )
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="threat",
            role=AgentRole.THREAT,
            status=AgentStatus.UNAVAILABLE,
            assessed_at=NOW,
            label=RiskLabel.BENIGN,
        )
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="threat",
            role=AgentRole.THREAT,
            status=AgentStatus.OK,
            assessed_at=NOW,
            risk_score=0.5,
            confidence=0.8,
            freshness=Freshness.STALE,
        )
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="threat",
            role=AgentRole.THREAT,
            status=AgentStatus.OK,
            assessed_at=NOW,
            risk_score=0.5,
            confidence=0.8,
            freshness=Freshness.FRESH,
            advisory=False,  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="threat",
            role=AgentRole.THREAT,
            status=AgentStatus.OK,
            assessed_at=NOW,
            risk_score=0.5,
            confidence=0.8,
            freshness=Freshness.FRESH,
            authorization_effect="grant",
        )


def test_inter_agent_message_requires_withheld_to_match_status():
    usable = _ok(AgentRole.THREAT, 0.8, 0.9)
    withheld = _unavailable(AgentRole.BEHAVIOR)
    with pytest.raises(ValidationError):
        AgentMessage(
            workflow_id=WORKFLOW_ID,
            correlation_id=uuid4(),
            sender=AgentRole.THREAT,
            sent_at=NOW,
            assessment=usable,
            withheld=True,
        )
    with pytest.raises(ValidationError):
        AgentMessage(
            workflow_id=WORKFLOW_ID,
            correlation_id=uuid4(),
            sender=AgentRole.BEHAVIOR,
            sent_at=NOW,
            assessment=withheld,
            withheld=False,
        )
    with pytest.raises(ValidationError):
        AgentMessage(
            workflow_id=WORKFLOW_ID,
            correlation_id=uuid4(),
            sender=AgentRole.BEHAVIOR,
            sent_at=NOW,
            assessment=usable,
            withheld=False,
        )
    message = _message(AgentRole.THREAT, usable)
    assert message.withheld is False
    assert message.digest().startswith("sha256:")


def test_case_requires_evidence_and_resource_limits_are_enforced():
    with pytest.raises(ValidationError):
        AssessmentCase(
            organization_id=uuid4(),
            request_id=uuid4(),
            subject_ref=uuid4(),
            as_of=NOW,
        )
    case = _case(graph=_graph(nodes=3))
    with pytest.raises(ResourceLimitError):
        validate_case_limits(case, max_graph_nodes=2)
    validate_case_limits(case, max_graph_nodes=3)
    with pytest.raises(ResourceLimitError):
        validate_case_limits(_case(threat=_threat()), max_signals=0)


def test_aggregate_assessment_is_advisory_and_hash_bound():
    case = _case()
    aggregate = _aggregate(case, (_message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.2, 0.9)),))
    assert aggregate.advisory is True
    assert aggregate.authorization_effect == ADVISORY_EFFECT
    assert aggregate.authorization_evaluated is False
    assert aggregate.decision_authority == "external_security_gateway"
    assert aggregate.assessment_hash.startswith("sha256:")
    assert aggregate.to_codex_signal() in {"clear", "needs_review", "unavailable"}
    frontend = aggregate.to_frontend()
    assert json.loads(json.dumps(frontend))["decision_authority"] == (
        "external_security_gateway"
    )
    payload = aggregate.model_dump(mode="json")
    payload["confidence"] = 0.99
    with pytest.raises(ValidationError):
        AggregateAssessment.model_validate(payload)


def test_sanitizers_remove_secret_shaped_text():
    text = sanitize_text(
        "Authorization: Bearer abcdefghijklmnop token=supersecretvalue"
    )
    assert "abcdefghijklmnop" not in text
    assert "supersecretvalue" not in text
    assert "[redacted]" in text
    assert sanitize_code("bad code!*") == "bad_code"


def test_security_event_payload_matches_backend_v1_envelope():
    event = SecurityEvent(
        correlation_id=uuid4(),
        organization_id=uuid4(),
        subject_ref=uuid4(),
        occurred_at=NOW,
        kind=EventKind.SECURITY_ASSESSED,
        assessment_id=uuid4(),
        risk_band="SUSPICIOUS",
        reason_codes=("label_suspicious",),
    )
    payload = event.to_backend_payload()
    assert set(payload) == {
        "schema_version",
        "event_id",
        "correlation_id",
        "organization_id",
        "subject_ref",
        "occurred_at",
        "kind",
        "producer",
    }
    assert payload["producer"] == "ml"
    assert payload["kind"] == "security.assessed"
    validated = BackendEvent(**payload)
    assert validated.kind.value == "security.assessed"


# ---------------------------------------------------------------------------
# Independent agents
# ---------------------------------------------------------------------------


def test_threat_agent_scores_known_indicator_and_benign_signal():
    agent = ThreatDetectionAgent(_runtime_config(AgentRole.THREAT))
    benign_case = _case(threat=_threat(0.1))
    benign = asyncio.run(
        agent.assess(benign_case.threat, _context(benign_case))
    )
    assert benign.status is AgentStatus.OK
    assert benign.label is RiskLabel.BENIGN
    assert benign.risk_score is not None and benign.risk_score < 0.35
    assert benign.advisory is True
    assert benign.authorization_effect == ADVISORY_EFFECT

    high_case = _case(threat=_threat(0.95, known=True))
    high = asyncio.run(agent.assess(high_case.threat, _context(high_case)))
    assert high.status is AgentStatus.OK
    assert high.label is RiskLabel.HIGH_RISK
    assert high.risk_score is not None and high.risk_score >= 0.9
    assert "known_indicator" in high.reasons
    assert high.evidence and high.evidence[0].evidence_id.startswith("threat-")


def test_threat_agent_rejects_stale_future_and_wrong_inputs():
    agent = ThreatDetectionAgent(_runtime_config(AgentRole.THREAT))
    stale_case = _case(threat=_threat(0.9, observed_at=NOW - timedelta(seconds=600)))
    stale = asyncio.run(agent.assess(stale_case.threat, _context(stale_case)))
    assert stale.status is AgentStatus.STALE
    assert stale.freshness is Freshness.STALE
    assert stale.risk_score is None

    future_case = _case(
        as_of=NOW,
        threat=_threat(0.9, observed_at=NOW + timedelta(seconds=30)),
    )
    future = asyncio.run(agent.assess(future_case.threat, _context(future_case)))
    assert future.status is AgentStatus.STALE
    assert future.freshness is Freshness.FUTURE

    wrong_case = _case()
    wrong = asyncio.run(agent.assess(wrong_case.behavior, _context(wrong_case)))
    assert wrong.status is AgentStatus.INVALID

    empty_case = _case(threat=ThreatInput(observed_at=NOW))
    empty = asyncio.run(agent.assess(empty_case.threat, _context(empty_case)))
    assert empty.status is AgentStatus.UNAVAILABLE
    assert "no_threat_evidence" in empty.reasons


def test_behavior_agent_risk_increases_with_deviation():
    agent = BehaviorAnalysisAgent(_runtime_config(AgentRole.BEHAVIOR))
    low_case = _case(behavior=_behavior(0.1, count=2))
    low = asyncio.run(agent.assess(low_case.behavior, _context(low_case)))
    high_case = _case(behavior=_behavior(4.0, count=2))
    high = asyncio.run(agent.assess(high_case.behavior, _context(high_case)))
    assert low.status is AgentStatus.OK and high.status is AgentStatus.OK
    assert low.risk_score is not None and high.risk_score is not None
    assert high.risk_score > low.risk_score
    assert high.label is RiskLabel.HIGH_RISK
    assert high.advisory is True
    assert high.authorization_effect == ADVISORY_EFFECT


def test_behavior_agent_handles_missing_and_stale_evidence():
    agent = BehaviorAnalysisAgent(_runtime_config(AgentRole.BEHAVIOR))
    empty_case = _case(behavior=BehaviorInput(observed_at=NOW, signals=()))
    empty = asyncio.run(agent.assess(empty_case.behavior, _context(empty_case)))
    assert empty.status is AgentStatus.UNAVAILABLE
    stale_case = _case(
        behavior=_behavior(3.0, observed_at=NOW - timedelta(seconds=600))
    )
    stale = asyncio.run(agent.assess(stale_case.behavior, _context(stale_case)))
    assert stale.status is AgentStatus.STALE
    assert stale.risk_score is None


def test_graph_agent_scores_high_risk_nodes_and_handles_empty_graph():
    agent = GraphRiskAnalysisAgent(_runtime_config(AgentRole.GRAPH))
    high_case = _case(graph=_graph(0.95, anomaly=0.9, nodes=3))
    high = asyncio.run(agent.assess(high_case.graph, _context(high_case)))
    assert high.status is AgentStatus.OK
    assert high.label is RiskLabel.HIGH_RISK
    assert high.risk_score is not None and high.risk_score >= 0.75
    assert any(item.label.startswith("node_") for item in high.evidence)
    assert any(item.evidence_id == "graph-relationship" for item in high.evidence)

    empty_case = _case(
        graph=GraphRiskInput(
            observed_at=NOW,
            snapshot_id="empty",
            nodes=(),
            relationships=(),
            graph_anomaly_score=0.0,
        )
    )
    empty = asyncio.run(agent.assess(empty_case.graph, _context(empty_case)))
    assert empty.status is AgentStatus.UNAVAILABLE
    assert "no_graph_evidence" in empty.reasons


def test_graph_input_from_report_copies_only_minimized_fields():
    report = SimpleNamespace(
        cutoff=NOW,
        snapshot_id="snapshot-1",
        nodes=(
            SimpleNamespace(
                node_id="node-a",
                risk_score=0.8,
                confidence=0.9,
                risk_label="SUSPICIOUS",
                anomaly_score=0.4,
                raw_feature=123.456,
                contributors=(
                    SimpleNamespace(
                        name="degree",
                        contribution=0.3,
                        direction="increases",
                        description="token=supersecretvalue",
                    ),
                ),
            ),
        ),
        relationships=(
            SimpleNamespace(
                edge_id="edge-a",
                edge_type="access",
                source_id="node-a",
                target_id="node-b",
                risk_score=0.6,
                confidence=0.7,
            ),
        ),
        anomaly=SimpleNamespace(graph_score=0.5),
        model={"model_id": "graph-model", "model_version": "2.0.0"},
    )
    graph = GraphRiskInput.from_report(report)
    assert graph.model_id == "graph-model"
    assert graph.nodes[0].node_id == "node-a"
    assert graph.nodes[0].contributors[0].direction is EvidenceDirection.INCREASES
    assert "supersecretvalue" not in graph.nodes[0].contributors[0].description
    assert not hasattr(graph.nodes[0], "raw_feature")
    with pytest.raises(ValueError):
        GraphRiskInput.from_report(SimpleNamespace(nodes=()))


class _SlowAgent(BaseAssessmentAgent):
    role = AgentRole.THREAT

    def _evaluate(self, request: BaseModel, context: AgentContext) -> AgentAssessment:
        time.sleep(0.2)
        return self.ok(
            request,
            context,
            risk=0.5,
            confidence=0.8,
            evidence=(),
            reasons=("slow",),
        )


class _BrokenAgent(BaseAssessmentAgent):
    role = AgentRole.BEHAVIOR

    def _evaluate(self, request: BaseModel, context: AgentContext) -> AgentAssessment:
        raise RuntimeError("synthetic agent failure")


def test_agent_timeout_and_exception_are_isolated():
    case = _case()
    slow = _SlowAgent(_runtime_config(AgentRole.THREAT))
    timed_out = asyncio.run(
        slow.assess(case.threat, _context(case, timeout=0.01))
    )
    assert timed_out.status is AgentStatus.TIMEOUT
    assert "agent_execution_timeout" in timed_out.reasons
    assert timed_out.risk_score is None

    broken = _BrokenAgent(_runtime_config(AgentRole.BEHAVIOR))
    failed = asyncio.run(broken.assess(case.behavior, _context(case)))
    assert failed.status is AgentStatus.ERROR
    assert "agent_execution_error" in failed.reasons
    assert failed.risk_score is None


def test_agent_interface_is_standardized_and_advisory():
    agents = _agents()
    for role, agent in agents.items():
        assert isinstance(agent, AssessmentAgent)
        assert agent.role is role
        info = agent.info()
        assert info["advisory"] is True
        assert info["authorization_effect"] == ADVISORY_EFFECT
        assert info["can_block"] is False
        assert info["can_execute_tools"] is False
        assert info["can_modify_policy"] is False


# ---------------------------------------------------------------------------
# Aggregation, disagreement and review
# ---------------------------------------------------------------------------


def test_aggregator_confidence_weighting_and_coverage():
    case = _case()
    config = AggregationConfig(
        weights={AgentRole.THREAT: 0.5, AgentRole.GRAPH: 0.5},
    )
    messages = (
        _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.2, 0.9)),
        _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.8, 0.1)),
    )
    aggregate = _aggregate(case, messages, config)
    assert aggregate.coverage == pytest.approx(0.5)
    assert aggregate.risk_score == pytest.approx(0.26)
    assert aggregate.label is RiskLabel.BENIGN
    assert aggregate.evidence_sufficient is True
    assert aggregate.review.required is True
    assert "reduced_coverage" in aggregate.review.reasons
    shares = {item.role: item.share for item in aggregate.contributions}
    assert shares[AgentRole.THREAT] == pytest.approx(0.9)
    assert shares[AgentRole.GRAPH] == pytest.approx(0.1)

    low_coverage = _aggregate(
        case,
        (_message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.9, 0.9)),),
    )
    assert low_coverage.coverage == pytest.approx(0.4)
    assert low_coverage.evidence_sufficient is False
    assert low_coverage.label is RiskLabel.UNKNOWN
    assert low_coverage.review.required is True
    assert low_coverage.to_codex_signal() == "unavailable"


def test_aggregator_forces_unknown_for_missing_mandatory_agent():
    case = _case()
    config = AggregationConfig(mandatory_roles=(AgentRole.GRAPH,))
    aggregate = _aggregate(
        case,
        (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.9, 0.9)),
            _message(AgentRole.BEHAVIOR, _ok(AgentRole.BEHAVIOR, 0.9, 0.9)),
        ),
        config,
    )
    assert aggregate.label is RiskLabel.UNKNOWN
    assert aggregate.evidence_sufficient is False
    assert aggregate.review.required is True
    assert aggregate.review.priority is ReviewPriority.HIGH
    assert "mandatory_agent_missing" in aggregate.review.reasons
    assert aggregate.to_codex_signal() == "unavailable"


def test_aggregator_detects_severe_disagreement():
    case = _case()
    aggregate = _aggregate(
        case,
        (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.1, 0.9)),
            _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.9, 0.9)),
        ),
    )
    assert aggregate.disagreement.available is True
    assert aggregate.disagreement.severe is True
    assert aggregate.disagreement.conflicting_labels is True
    assert aggregate.disagreement.max_pairwise_delta == pytest.approx(0.8)
    assert aggregate.label is RiskLabel.UNKNOWN
    assert aggregate.evidence_sufficient is False
    assert "agent_disagreement" in aggregate.review.reasons
    assert aggregate.explanation.disagreement_summary
    assert any("disagreed" in caveat for caveat in aggregate.explanation.caveats)


def test_aggregator_revalidates_stale_messages():
    case = _case()
    stale = _ok(
        AgentRole.THREAT,
        0.9,
        0.9,
        observed_at=NOW - timedelta(seconds=600),
    )
    aggregate = _aggregate(case, (_message(AgentRole.THREAT, stale),))
    contribution = aggregate.contributions[0]
    assert contribution.status is AgentStatus.STALE
    assert contribution.risk_score is None
    assert contribution.effective_weight == 0.0
    assert contribution.freshness is Freshness.STALE
    assert "aggregator_freshness_revalidation_failed" in contribution.reasons
    assert aggregate.label is RiskLabel.UNKNOWN
    assert aggregate.review.required is True


def test_aggregator_handles_missing_agent_and_publishes_events():
    case = _case(
        threat=_threat(0.95, known=True),
        behavior=_behavior(5.0),
        graph=_graph(0.95, anomaly=0.9, nodes=3),
    )
    publisher = InMemorySecurityEventPublisher()

    async def run() -> tuple[AggregateAssessment, InMemorySecurityEventPublisher]:
        aggregator = DecisionAggregator(
            _agents(), config=AggregationConfig(), publisher=publisher
        )
        await aggregator.start()
        try:
            return await aggregator.assess(case), publisher
        finally:
            await aggregator.stop()

    aggregate, sink = asyncio.run(run())
    assert aggregate.label is RiskLabel.HIGH_RISK
    assert aggregate.evidence_sufficient is True
    assert aggregate.event_publication is EventPublication.PUBLISHED
    assert aggregate.review.required is True
    assert aggregate.review.priority is ReviewPriority.HIGH
    kinds = [event.kind for event in sink.events]
    assert EventKind.SECURITY_ASSESSED in kinds
    assert EventKind.RISK_UPDATED in kinds

    partial = DecisionAggregator(
        {
            AgentRole.THREAT: _agents()[AgentRole.THREAT],
            AgentRole.BEHAVIOR: _agents()[AgentRole.BEHAVIOR],
        },
        publisher=InMemorySecurityEventPublisher(),
    )

    async def run_partial() -> AggregateAssessment:
        await partial.start()
        try:
            return await partial.assess(case)
        finally:
            await partial.stop()

    degraded = asyncio.run(run_partial())
    assert degraded.degraded is True
    assert degraded.label is RiskLabel.UNKNOWN
    assert degraded.review.required is True
    assert EventKind.SERVICE_FAILED in [
        event.kind for event in partial.publisher.events
    ]


def test_aggregator_publication_failure_is_reviewed():
    class _FailingPublisher:
        async def publish(self, event: SecurityEvent) -> None:
            raise RuntimeError("synthetic publication failure")

    case = _case(threat=_threat(0.9, known=True))

    async def run() -> AggregateAssessment:
        aggregator = DecisionAggregator(
            {AgentRole.THREAT: _agents()[AgentRole.THREAT]},
            publisher=_FailingPublisher(),
        )
        await aggregator.start()
        try:
            return await aggregator.assess(case)
        finally:
            await aggregator.stop()

    aggregate = asyncio.run(run())
    assert aggregate.event_publication is EventPublication.FAILED
    assert aggregate.event_ids == ()
    assert "event_publication_failed" in aggregate.review.reasons
    assert aggregate.review.priority is ReviewPriority.HIGH


def test_aggregator_resource_limit_and_workflow_timeout():
    case = _case(graph=_graph(nodes=3))
    limited = DecisionAggregator(
        _agents(),
        config=AggregationConfig(max_graph_nodes=2),
    )

    async def run_limited() -> AggregateAssessment:
        await limited.start()
        try:
            return await limited.assess(case)
        finally:
            await limited.stop()

    aggregate = asyncio.run(run_limited())
    assert aggregate.label is RiskLabel.UNKNOWN
    assert all(
        contribution.status is AgentStatus.UNAVAILABLE
        for contribution in aggregate.contributions
    )
    assert "resource_limit_exceeded" in aggregate.review.reasons

    slow = _SlowAgent(_runtime_config(AgentRole.THREAT, agent_id="slow-threat"))
    timed = DecisionAggregator(
        {
            AgentRole.THREAT: slow,
            AgentRole.BEHAVIOR: _agents()[AgentRole.BEHAVIOR],
            AgentRole.GRAPH: _agents()[AgentRole.GRAPH],
        },
        config=AggregationConfig(
            agent_timeout_seconds=0.02,
            workflow_timeout_seconds=0.2,
        ),
    )

    async def run_timed() -> AggregateAssessment:
        await timed.start()
        try:
            return await timed.assess(_case())
        finally:
            await timed.stop()

    timed_aggregate = asyncio.run(run_timed())
    threat = next(
        item
        for item in timed_aggregate.contributions
        if item.role is AgentRole.THREAT
    )
    assert threat.status is AgentStatus.TIMEOUT
    assert "agent_execution_timeout" in threat.reasons
    assert timed_aggregate.review.required is True


def test_aggregator_rejects_invalid_registration():
    with pytest.raises(AggregationError):
        DecisionAggregator(
            {
                AgentRole.THREAT: BehaviorAnalysisAgent(
                    _runtime_config(AgentRole.BEHAVIOR)
                )
            }
        )
    duplicate_id = "duplicate-agent"
    with pytest.raises(AggregationError):
        DecisionAggregator(
            {
                AgentRole.THREAT: ThreatDetectionAgent(
                    _runtime_config(AgentRole.THREAT, agent_id=duplicate_id)
                ),
                AgentRole.BEHAVIOR: BehaviorAnalysisAgent(
                    _runtime_config(AgentRole.BEHAVIOR, agent_id=duplicate_id)
                ),
            }
        )


def test_aggregator_explanation_is_structured_and_advisory():
    case = _case(
        threat=_threat(0.9, known=True),
        behavior=_behavior(4.0),
        graph=_graph(0.9, anomaly=0.8, nodes=3),
    )
    aggregate = _aggregate(
        case,
        (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.9, 0.9)),
            _message(AgentRole.BEHAVIOR, _ok(AgentRole.BEHAVIOR, 0.8, 0.8)),
            _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.85, 0.85)),
        ),
    )
    explanation = aggregate.explanation
    assert explanation.headline.startswith("Collaborative assessment:")
    assert explanation.narrative
    assert explanation.limitations == ADVISORY_LIMITATIONS
    assert explanation.association_only is True
    assert explanation.causal_claim is False
    assert explanation.advisory is True
    assert explanation.authorization_effect == ADVISORY_EFFECT
    assert explanation.top_factors
    assert "agents usable" in explanation.coverage_summary
    assert explanation.review_summary


# ---------------------------------------------------------------------------
# Codex Astra and Devin adapters
# ---------------------------------------------------------------------------


def _codex_task(case: AssessmentCase, *, upstream: tuple[CodexMessage, ...] = ()) -> Task:
    return Task(
        workflow_id=WORKFLOW_ID,
        context=WorkflowContext(
            organization_id=case.organization_id,
            request_id=case.request_id,
            agent_ref=uuid4(),
            evidence_ref=case.case_id,
        ),
        capability=Role.THREAT,
        upstream=upstream,
        attempt=0,
    )


def test_codex_adapter_ignores_upstream_and_never_blocks():
    case = _case(threat=_threat(0.95, known=True))
    store = InMemoryCaseStore()
    store.put(case)
    aggregator = DecisionAggregator(_agents())
    adapter = CodexAstraAgentAdapter(AgentRole.THREAT, aggregator, store)
    upstream = (
        CodexMessage(
            sender=Role.GRAPH,
            finding=Finding(signal=Signal.BLOCK),
        ),
    )
    finding = asyncio.run(adapter.assess(_codex_task(case, upstream=upstream)))
    assert finding.signal is Signal.REVIEW
    assert finding.signal is not Signal.BLOCK

    benign_case = _case(threat=_threat(0.1))
    store.put(benign_case)
    benign = asyncio.run(adapter.assess(_codex_task(benign_case)))
    assert benign.signal is Signal.CLEAR

    missing = asyncio.run(
        adapter.assess(_codex_task(_case(), upstream=()))
    )
    # The missing case is looked up by evidence_ref, so the task's case must be
    # registered. An unregistered case is explicitly unavailable.
    assert missing.signal is Signal.UNAVAILABLE


def test_codex_signal_aggregator_is_conservative():
    combine = CodexAstraSignalAggregator()
    clear = CodexMessage(sender=Role.THREAT, finding=Finding(signal=Signal.CLEAR))
    review = CodexMessage(sender=Role.BEHAVIOR, finding=Finding(signal=Signal.REVIEW))
    unavailable = CodexMessage(
        sender=Role.GRAPH, finding=Finding(signal=Signal.UNAVAILABLE)
    )
    block = CodexMessage(sender=Role.AUTH, finding=Finding(signal=Signal.BLOCK))
    assert combine.combine((clear,)) is Signal.CLEAR
    assert combine.combine((clear, review)) is Signal.REVIEW
    assert combine.combine((clear, unavailable)) is Signal.UNAVAILABLE
    assert combine.combine((clear, block)) is Signal.BLOCK
    assert combine.combine(()) is Signal.CLEAR


def test_devin_contract_maps_documented_field_shapes():
    case = _case(
        threat=_threat(0.9, known=True),
        behavior=_behavior(4.0),
        graph=_graph(0.9, anomaly=0.8, nodes=3),
    )
    aggregate = _aggregate(
        case,
        (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.9, 0.9)),
            _message(AgentRole.BEHAVIOR, _ok(AgentRole.BEHAVIOR, 0.8, 0.8)),
            _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.85, 0.85)),
        ),
    )
    risk = DevinSecurityContract.risk_context(aggregate)
    assert set(risk) == {"score", "band", "category", "assessment_id", "available"}
    assert risk["available"] is True
    assert risk["score"] == pytest.approx(aggregate.risk_score)

    audit = DevinSecurityContract.audit_fields(aggregate)
    assert audit["category"] == "trust.assessment"
    assert audit["action"] == "ml.multi_agent.assess"
    assert audit["organization_id"] == aggregate.organization_id
    assert audit["subject_ref"] == aggregate.subject_ref
    assert audit["caller_supplied_fields"] == ["actor_kind", "actor_ref"]

    handoff = DevinSecurityContract.approval_handoff(aggregate)
    assert handoff["action"] == "security.review"
    assert handoff["resource_type"] == "security_case"
    assert handoff["resource_id"] == str(aggregate.case_id)
    assert handoff["requires_verified_actor"] is True
    assert handoff["advisory"] is True
    assert handoff["authorization_effect"] == ADVISORY_EFFECT

    info = DevinSecurityContract.contract_info()
    assert info["grants_permission"] is False
    assert info["denies_permission"] is False
    assert info["approves_request"] is False
    assert info["executes_tools"] is False
    assert info["modifies_policy"] is False


# ---------------------------------------------------------------------------
# Measured experiment
# ---------------------------------------------------------------------------


def test_binary_metrics_account_for_unknowns():
    metrics = binary_metrics(
        [1, 0, 1, 0, 1],
        [0.9, 0.1, None, None, None],
    )
    assert metrics["true_positive"] == 1
    assert metrics["true_negative"] == 1
    assert metrics["false_negative"] == 1
    assert metrics["false_positive"] == 0
    assert metrics["unknown_rate"] == pytest.approx(0.6)
    assert metrics["accuracy_scored"] == pytest.approx(1.0)
    assert metrics["fail_closed_accuracy"] == pytest.approx(0.8)
    assert metrics["fail_open_accuracy"] == pytest.approx(0.6)
    assert metrics["auroc"] == pytest.approx(1.0)
    tied = binary_metrics([1, 0], [0.5, 0.5])
    assert tied["auroc"] == pytest.approx(0.5)


def test_experiment_config_file_matches_defaults():
    path = Path(__file__).resolve().parents[1] / "configs" / "multi_agent_v1.json"
    committed = ExperimentConfig.from_file(path)
    assert committed.model_dump() == ExperimentConfig().model_dump()


def test_experiment_is_deterministic_and_reports_overhead():
    config = ExperimentConfig(n_cases=80)
    first = run_experiment(config, write=False)
    second = run_experiment(config, write=False)
    assert first["reproducibility_digest"] == second["reproducibility_digest"]
    assert first["dataset_hash"] == second["dataset_hash"]
    names = [item["scenario"] for item in first["scenarios"]]
    assert names == [
        "threat_only",
        "behavior_only",
        "graph_only",
        "multi_all",
        "multi_no_graph",
        "multi_no_behavior",
        "multi_no_threat",
        "multi_stale_graph",
    ]
    multi = next(item for item in first["scenarios"] if item["scenario"] == "multi_all")
    stale = next(
        item for item in first["scenarios"] if item["scenario"] == "multi_stale_graph"
    )
    assert multi["agent_invocations_per_case"] == 3
    assert multi["messages_per_case"] == 3
    assert 0.5 < multi["mean_coverage"] <= 1.0
    assert stale["mean_coverage"] < multi["mean_coverage"]
    assert multi["classification"]["auroc"] is not None
    assert multi["classification"]["scored_fraction"] > 0.5
    assert multi["latency_ms"]["mean"] is not None
    assert first["advisory_only"] is True
    assert first["authorization_effect"] == ADVISORY_EFFECT
    cases = generate_cases(config)
    assert first["dataset_hash"] == content_hash(
        [item.case.model_dump(mode="json") for item in cases]
    )


def test_report_renders_digest_and_limitations():
    record = run_experiment(ExperimentConfig(n_cases=80), write=False)
    report = render_report(record)
    readme = render_readme(record)
    assert record["reproducibility_digest"] in report
    assert "Collaboration delta" in report
    assert "Synthetic research evidence only" in report
    assert "authorization_effect" in report
    assert record["reproducibility_digest"] in readme
    assert "Reproduction" in readme
    assert all(item in report for item in record["limitations"])
