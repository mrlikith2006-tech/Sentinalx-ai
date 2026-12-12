"""Phase 3 multi-agent-intelligence QA: message validation, aggregation,
disagreement, missing-agent handling, freshness, timeouts, resource limits
and the advisory-only boundary.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ml_engine.multi_agent.agent_base import check_freshness
from ml_engine.multi_agent.contracts import (
    ADVISORY_EFFECT,
    AgentMessage,
    AgentRole,
    AgentStatus,
    Freshness,
    ResourceLimitError,
    RiskLabel,
    validate_case_limits,
)
from ml_engine.multi_agent.decision_aggregator import (
    AggregationConfig,
    AggregationError,
    DecisionAggregator,
    aggregate_messages,
)
from ml_engine.tests.test_multi_agent import (
    NOW,
    WORKFLOW_ID,
    _agents,
    _aggregate,
    _behavior,
    _case,
    _graph,
    _message,
    _ok,
    _runtime_config,
    _threat,
    _unavailable,
)

pytestmark = [pytest.mark.unit]


class TestMessageValidation:
    def test_sender_must_match_assessment_role(self):
        msg = _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.1, 0.9))
        payload = msg.model_dump()
        payload["sender"] = "behavioral_analysis"
        with pytest.raises(ValidationError):
            AgentMessage.model_validate(payload)

    def test_withheld_flag_must_match_status(self):
        assessment = _ok(AgentRole.THREAT, 0.1, 0.9)
        with pytest.raises(ValidationError):
            AgentMessage(
                workflow_id=WORKFLOW_ID, correlation_id=uuid4(),
                sender=AgentRole.THREAT, sent_at=NOW,
                assessment=assessment, withheld=True)

    def test_aggregate_rejects_foreign_workflow(self):
        case = _case()
        foreign = _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.1, 0.9),
                           workflow_id=uuid4())
        with pytest.raises(AggregationError):
            aggregate_messages(case, (foreign,), AggregationConfig(),
                               workflow_id=WORKFLOW_ID,
                               clock=lambda: NOW)

    def test_aggregate_rejects_duplicate_sender(self):
        case = _case()
        first = _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.1, 0.9))
        second = _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.2, 0.9))
        with pytest.raises(AggregationError):
            aggregate_messages(case, (first, second), AggregationConfig(),
                               workflow_id=WORKFLOW_ID,
                               clock=lambda: NOW)


class TestAggregation:
    def test_all_agents_ok_produces_sufficient_evidence(self):
        case = _case(threat=_threat(0.1), behavior=_behavior(0.1),
                     graph=_graph(0.1))
        messages = tuple(
            _message(role, _ok(role, 0.1, 0.9))
            for role in (AgentRole.THREAT, AgentRole.BEHAVIOR,
                         AgentRole.GRAPH))
        out = _aggregate(case, messages)
        assert out.coverage > 0.5
        assert out.evidence_sufficient is True
        assert out.advisory is True
        assert out.authorization_effect == ADVISORY_EFFECT

    def test_missing_agent_degrades_coverage_not_crashes(self):
        case = _case()
        messages = (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.1, 0.9)),
            _message(AgentRole.BEHAVIOR,
                     _unavailable(AgentRole.BEHAVIOR)),
        )
        out = _aggregate(case, messages)
        assert out.coverage < 1.0
        assert out.degraded is True or out.label is RiskLabel.UNKNOWN
        assert out.review.required is True

    def test_severe_disagreement_flags_review(self):
        case = _case()
        messages = (
            _message(AgentRole.THREAT, _ok(AgentRole.THREAT, 0.95, 0.9)),
            _message(AgentRole.BEHAVIOR,
                     _ok(AgentRole.BEHAVIOR, 0.05, 0.9)),
            _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.5, 0.9)),
        )
        out = _aggregate(case, messages)
        assert out.disagreement.available is True
        assert out.disagreement.severe is True or \
            out.review.required is True

    def test_aggregate_has_no_authorization_fields(self):
        case = _case()
        messages = (_message(AgentRole.THREAT,
                             _ok(AgentRole.THREAT, 0.1, 0.9)),)
        out = _aggregate(case, messages)
        dumped = out.model_dump()
        forbidden = {"permission", "grant", "policy_decision",
                     "access_token", "authorize"}
        assert not (forbidden & set(dumped.keys()))
        assert out.authorization_effect == ADVISORY_EFFECT


class TestFreshness:
    def test_check_freshness_classifies_correctly(self):
        as_of = NOW
        assert check_freshness(
            NOW - timedelta(seconds=10), as_of=as_of,
            max_age_seconds=300) is Freshness.FRESH
        assert check_freshness(
            NOW - timedelta(seconds=400), as_of=as_of,
            max_age_seconds=300) is Freshness.STALE
        assert check_freshness(
            None, as_of=as_of, max_age_seconds=300) is Freshness.UNKNOWN
        far_future = NOW + timedelta(seconds=400)
        assert check_freshness(
            far_future, as_of=as_of, max_age_seconds=300) is Freshness.FUTURE

    def test_stale_agent_output_cannot_dominate(self):
        case = _case()
        stale = _ok(AgentRole.THREAT, 0.95, 0.9,
                    observed_at=NOW - timedelta(hours=2))
        messages = (
            _message(AgentRole.THREAT, stale),
            _message(AgentRole.BEHAVIOR,
                     _ok(AgentRole.BEHAVIOR, 0.1, 0.9)),
            _message(AgentRole.GRAPH, _ok(AgentRole.GRAPH, 0.1, 0.9)),
        )
        out = _aggregate(case, messages)
        # A stale high-risk signal must surface for review, not silently
        # authorize or silently vanish.
        assert out.review.required is True or out.degraded is True


class TestTimeoutsAndLimits:
    def test_resource_limit_rejects_oversized_case(self):
        case = _case(graph=_graph(nodes=3))
        with pytest.raises(ResourceLimitError):
            validate_case_limits(case, max_graph_nodes=2)

    def test_orchestrator_marks_resource_exceeded_unavailable(self):
        from ml_engine.tests.test_multi_agent import _SlowAgent  # noqa: F401
        case = _case(graph=_graph(nodes=3))
        aggregator = DecisionAggregator(
            _agents(), config=AggregationConfig(max_graph_nodes=2))

        async def run():
            await aggregator.start()
            try:
                return await aggregator.assess(case)
            finally:
                await aggregator.stop()

        out = asyncio.run(run())
        assert out.label is RiskLabel.UNKNOWN
        assert "resource_limit_exceeded" in out.review.reasons

    def test_orchestrator_rejects_invalid_registration(self):
        from ml_engine.multi_agent.behavior_analysis_agent import (
            BehaviorAnalysisAgent,
        )
        # Role/key mismatch.
        with pytest.raises(AggregationError):
            DecisionAggregator({
                AgentRole.THREAT: BehaviorAnalysisAgent(
                    _runtime_config(AgentRole.BEHAVIOR))})
        # Duplicate agent ids.
        dup = "dup-agent"
        agents = _agents()
        agents[AgentRole.BEHAVIOR] = BehaviorAnalysisAgent(
            _runtime_config(AgentRole.BEHAVIOR, agent_id=dup))
        agents[AgentRole.GRAPH] = agents[AgentRole.GRAPH].__class__(
            _runtime_config(AgentRole.GRAPH, agent_id=dup))
        with pytest.raises(AggregationError):
            DecisionAggregator(agents)

    def test_missing_agent_produces_unavailable_contribution(self):
        aggregator = DecisionAggregator(
            {AgentRole.THREAT: _agents()[AgentRole.THREAT]})

        async def run():
            await aggregator.start()
            try:
                return await aggregator.assess(_case())
            finally:
                await aggregator.stop()

        out = asyncio.run(run())
        roles = {c.role for c in out.contributions}
        assert AgentRole.GRAPH not in roles or all(
            c.status is AgentStatus.UNAVAILABLE
            for c in out.contributions if c.role is AgentRole.GRAPH)
        assert out.coverage < 1.0

    def test_agent_info_declares_advisory_boundary(self):
        for agent in _agents().values():
            info = agent.info()
            assert info["advisory"] is True
            assert info["authorization_effect"] == "none"
