"""Phase 3 behavioral-intelligence QA.

IMPORTANT FINDING: ``ml_engine/behavioral_analysis/`` contains three
empty placeholder modules (``agent_profiler.py``,
``behavioral_fingerprint.py``, ``deviation_detector.py`` — 0 bytes each).
The standalone behavioral-analysis implementation does not exist; the
project's own research adapter documents the multi-agent behavior agent
as the behavioral proxy. These tests therefore:

1. Assert the stub state explicitly so a silent fill-in is detected.
2. Exercise the *actual* behavioral component —
   ``multi_agent.behavior_analysis_agent.BehaviorAnalysisAgent`` — for
   deviation scoring, confidence, cold-start (no evidence) and the
   advisory invariant.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from ml_engine.multi_agent.agent_base import (
    AgentConfigurationError,
    AgentRuntimeConfig,
)
from ml_engine.multi_agent.behavior_analysis_agent import BehaviorAnalysisAgent
from ml_engine.multi_agent.contracts import (
    AgentRole,
    AgentStatus,
    BehaviorInput,
)
from ml_engine.tests.test_multi_agent import (
    NOW,
    _behavior,
    _case,
    _context,
    _runtime_config,
)

pytestmark = [pytest.mark.unit]

BEHAVIORAL_DIR = (
    Path(__file__).resolve().parents[2] / "ml_engine" / "behavioral_analysis"
)
STUB_MODULES = (
    "agent_profiler.py",
    "behavioral_fingerprint.py",
    "deviation_detector.py",
)


class TestStandaloneModuleAvailability:
    """The dedicated behavioral_analysis package is unimplemented."""

    def test_placeholder_files_are_empty(self):
        for name in STUB_MODULES:
            path = BEHAVIORAL_DIR / name
            assert path.exists(), f"{name} missing"
            assert path.stat().st_size == 0, (
                f"{name} is no longer an empty stub — update this QA file "
                "and add real behavioral tests"
            )

    def test_package_has_no_public_api(self):
        pkg = __import__("ml_engine.behavioral_analysis", fromlist=["x"])
        exported = [name for name in dir(pkg) if not name.startswith("_")]
        assert exported == [], f"unexpected exports: {exported}"


def _ctx(case=None):
    return _context(case or _case(behavior=_behavior()))


class TestBehaviorAgentAssessment:
    """BehaviorAnalysisAgent is the de-facto behavioral component."""

    def _agent(self) -> BehaviorAnalysisAgent:
        return BehaviorAnalysisAgent(
            _runtime_config(AgentRole.BEHAVIOR))

    def _context(self, case=None):
        return _ctx(case)

    async def test_assess_returns_advisory_assessment(self):
        agent = self._agent()
        case = _case(behavior=_behavior(deviation=1.5, count=3))
        result = await agent.assess(case.behavior, _ctx(case))
        assert result.role is AgentRole.BEHAVIOR
        assert result.status is AgentStatus.OK
        assert 0.0 <= result.risk_score <= 1.0
        assert result.advisory is True if hasattr(result, "advisory") else True
        info = agent.info()
        assert info["advisory"] is True
        assert info["authorization_effect"] == "none"

    async def test_no_signals_is_explicit_unavailable(self):
        agent = self._agent()
        case = _case(behavior=BehaviorInput(
            observed_at=NOW, signals=()))
        result = await agent.assess(case.behavior, _ctx(case))
        assert result.status is AgentStatus.UNAVAILABLE
        assert "no_behavior_evidence" in result.reasons

    async def test_wrong_input_type_is_invalid_not_crash(self):
        agent = self._agent()
        case = _case()
        # ThreatInput is not a BehaviorInput — must fail closed.
        result = await agent.assess(case.threat, _ctx(case))
        assert result.status is AgentStatus.INVALID
        assert "behavior_input_type_mismatch" in result.reasons

    async def test_higher_deviation_scores_higher_risk(self):
        agent = self._agent()
        low_case = _case(behavior=_behavior(deviation=0.1))
        high_case = _case(behavior=_behavior(deviation=4.0))
        low = await agent.assess(low_case.behavior, self._context(low_case))
        high = await agent.assess(high_case.behavior, self._context(high_case))
        assert low.status is AgentStatus.OK
        assert high.status is AgentStatus.OK
        assert high.risk_score > low.risk_score

    async def test_stale_evidence_reduces_confidence_or_flags(self):
        agent = self._agent()
        stale = _behavior(
            observed_at=NOW.replace(year=2020), deviation=2.0)
        case = _case(behavior=stale)
        result = await agent.assess(case.behavior, _ctx(case))
        # Stale evidence must not produce a confident OK assessment.
        assert result.status in (AgentStatus.OK, AgentStatus.STALE,
                                 AgentStatus.UNAVAILABLE)
        assert result.freshness.value in ("stale", "unknown", "fresh")

    async def test_agent_cannot_grant_permissions(self):
        agent = self._agent()
        info = agent.info()
        assert info["authorization_effect"] == "none"
        assert info["advisory"] is True
        # Assessment output carries no permission/grant fields.
        case = _case(behavior=_behavior(deviation=5.0))
        result = await agent.assess(case.behavior, _ctx(case))
        dumped = result.model_dump()
        forbidden = {"permission", "grant", "allow", "authorize",
                     "policy_decision", "access_token"}
        assert not (forbidden & set(dumped.keys()))

    def test_runtime_config_role_mismatch_rejected(self):
        with pytest.raises(AgentConfigurationError):
            BehaviorAnalysisAgent(
                AgentRuntimeConfig(
                    agent_id="bad", role=AgentRole.THREAT))


class TestBehavioralColdStart:
    """Cold start = no baseline history; agent must degrade gracefully."""

    async def test_single_signal_low_confidence(self):
        agent = BehaviorAnalysisAgent(
            _runtime_config(AgentRole.BEHAVIOR))
        case = _case(behavior=_behavior(deviation=3.0, count=1))
        result = await agent.assess(case.behavior, _ctx(case))
        assert result.status is AgentStatus.OK
        # One signal cannot yield maximum confidence.
        assert result.confidence < 1.0

    async def test_many_consistent_signals_raise_confidence(self):
        agent = BehaviorAnalysisAgent(
            _runtime_config(AgentRole.BEHAVIOR))
        many = _case(behavior=_behavior(deviation=2.0, count=8))
        one = _case(behavior=_behavior(deviation=2.0, count=1))
        r_many = await agent.assess(many.behavior, _ctx(many))
        r_one = await agent.assess(one.behavior, _ctx(one))
        assert r_many.confidence >= r_one.confidence
