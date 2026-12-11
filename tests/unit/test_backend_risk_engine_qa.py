"""QA tests for deterministic risk scoring and its explicit failure modes.

The risk engine is advisory-only: its gateway port must raise on
insufficient evidence rather than silently allowing or denying.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.contracts.gateway import Context
from backend.contracts.interfaces import InferenceRequest
from backend.core.risk_engine import (
    Assessment,
    MockRiskHistory,
    Observation,
    RiskEngine,
    ScoringConfig,
    Signals,
    Weights,
    score,
)

pytestmark = [pytest.mark.unit]

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def obs(value: float = 50.0, scale: str = "percent", confidence: float = 0.9,
        age_seconds: float = 10.0) -> Observation:
    return Observation(available=True, value=value, scale=scale,  # type: ignore[arg-type]
                       confidence=confidence,
                       observed_at=NOW - timedelta(seconds=age_seconds))


def all_signals(**overrides: Observation | None) -> Signals:
    base = {name: obs() for name in
            ("threat", "behavior", "graph", "privacy", "rag_integrity", "agent_trust")}
    base.update(overrides)
    return Signals(**base)  # type: ignore[arg-type]


def context() -> Context:
    return Context(organization_id=uuid4(), agent_ref=uuid4(),
                   request_id=uuid4(), decision_id=uuid4())


class TestScoringBoundaries:
    def test_full_coverage_medium_score(self) -> None:
        result = score(all_signals(), ScoringConfig(), NOW)
        assert result.score is not None and result.category == "MEDIUM"
        assert result.coverage == pytest.approx(0.9)  # mean confidence
        assert all(f.status == "used" for f in result.factors)

    def test_missing_signals_yield_unknown_below_coverage(self) -> None:
        result = score(Signals(threat=obs()), ScoringConfig(), NOW)
        assert result.score is None and result.category == "UNKNOWN"
        statuses = {f.factor: f.status for f in result.factors}
        assert statuses["threat"] == "used"
        assert statuses["behavior"] == "missing"

    def test_unavailable_observation_is_not_missing(self) -> None:
        result = score(Signals(threat=Observation(available=False),
                               behavior=obs(), graph=obs(), privacy=obs(),
                               rag_integrity=obs(), agent_trust=obs()),
                       ScoringConfig(), NOW)
        statuses = {f.factor: f.status for f in result.factors}
        assert statuses["threat"] == "unavailable"

    def test_stale_future_and_zero_confidence(self) -> None:
        config = ScoringConfig(max_age_seconds=60)
        signals = all_signals(
            threat=obs(age_seconds=120),
            behavior=Observation(available=True, value=50.0, scale="percent",
                                 confidence=0.9,
                                 observed_at=NOW + timedelta(seconds=5)),
            graph=obs(confidence=0.0),
        )
        result = score(signals, config, NOW)
        statuses = {f.factor: f.status for f in result.factors}
        assert statuses["threat"] == "stale"
        assert statuses["behavior"] == "future"
        assert statuses["graph"] == "zero_confidence"

    def test_percent_and_unit_scales(self) -> None:
        unit = score(all_signals(threat=obs(0.5, scale="unit")), ScoringConfig(), NOW)
        percent = score(all_signals(threat=obs(50, scale="percent")), ScoringConfig(), NOW)
        assert unit.score == pytest.approx(percent.score)

    def test_integrity_factors_invert_risk(self) -> None:
        # High rag_integrity / agent_trust values mean LOW risk.
        good = score(all_signals(rag_integrity=obs(95), agent_trust=obs(95)),
                     ScoringConfig(), NOW)
        bad = score(all_signals(rag_integrity=obs(5), agent_trust=obs(5)),
                    ScoringConfig(), NOW)
        assert good.score is not None and bad.score is not None
        assert good.score < bad.score

    def test_threshold_boundaries(self) -> None:
        # Drive the weighted mean via threat weight dominance.
        config = ScoringConfig(weights=Weights(threat=100, behavior=1, graph=1,
                                               privacy=1, rag_integrity=1, agent_trust=1))
        low = score(all_signals(threat=obs(10)), config, NOW)
        medium = score(all_signals(threat=obs(40)), config, NOW)
        high = score(all_signals(threat=obs(70)), config, NOW)
        critical = score(all_signals(threat=obs(95)), config, NOW)
        assert low.category == "LOW" and medium.category == "MEDIUM"
        assert high.category == "HIGH" and critical.category == "CRITICAL"

    def test_naive_datetime_rejected(self) -> None:
        with pytest.raises(ValueError, match="UTC offset"):
            score(all_signals(), ScoringConfig(), datetime(2026, 1, 1))

    def test_invalid_threshold_ordering_rejected(self) -> None:
        with pytest.raises(ValueError):
            ScoringConfig(medium=0.7, high=0.6, critical=0.85)
        with pytest.raises(ValueError):
            ScoringConfig(min_coverage=0)


class TestRiskEngineLifecycle:
    async def test_assess_persists_and_retrieves_scoped(self) -> None:
        history = MockRiskHistory()
        engine = RiskEngine(history)
        ctx = context()
        report = await engine.assess(ctx, Signals())
        assert isinstance(report, Assessment)
        assert report.explanation.category == "UNKNOWN"
        assert await history.get(ctx.organization_id, report.assessment_id) == report
        assert await history.get(uuid4(), report.assessment_id) is None

    async def test_activate_requires_next_version_and_review(self) -> None:
        engine = RiskEngine(MockRiskHistory())
        proposed = ScoringConfig(version=2)
        with pytest.raises(PermissionError):
            await engine.activate(proposed, uuid4())

        class Approve:
            async def approved(self, *args: object) -> bool:
                return True

        engine = RiskEngine(MockRiskHistory(), reviewer=Approve())
        await engine.activate(ScoringConfig(version=2), uuid4())
        with pytest.raises(ValueError):
            await engine.activate(ScoringConfig(version=2), uuid4())
        with pytest.raises(ValueError):
            await engine.activate(ScoringConfig(version=4), uuid4())

    async def test_reviewer_denial_blocks_activation(self) -> None:
        class Deny:
            async def approved(self, *args: object) -> bool:
                return False

        engine = RiskEngine(MockRiskHistory(), reviewer=Deny())
        with pytest.raises(PermissionError):
            await engine.activate(ScoringConfig(version=2), uuid4())


class TestGatewayPortFailureModes:
    """Unavailable/insufficient risk evidence must surface as an explicit
    dependency failure — never as allow or deny."""

    async def test_unknown_assessment_raises_connection_error(self) -> None:
        engine = RiskEngine(MockRiskHistory())

        async def collect(ctx: Context, request: InferenceRequest) -> Signals:
            return Signals()

        port = engine.gateway_port(collect)
        request = InferenceRequest.model_validate(
            {"model": "synthetic", "input": [{"content": "synthetic"}]})
        with pytest.raises(ConnectionError):
            await port(context(), request)

    async def test_usable_signals_return_advisory_risk(self) -> None:
        engine = RiskEngine(MockRiskHistory())
        fresh = datetime.now(UTC) - timedelta(seconds=1)

        async def collect(ctx: Context, request: InferenceRequest) -> Signals:
            return Signals(**{
                name: Observation(available=True, value=50.0, scale="percent",
                                  confidence=0.9, observed_at=fresh)
                for name in ("threat", "behavior", "graph", "privacy",
                             "rag_integrity", "agent_trust")})

        port = engine.gateway_port(collect)
        request = InferenceRequest.model_validate(
            {"model": "synthetic", "input": [{"content": "synthetic"}]})
        risk = await port(context(), request)
        assert 0 <= risk.score <= 1
        assert risk.assessment_id is not None
        assert risk.config_version == 1

    async def test_assessment_carries_no_permission_grant(self) -> None:
        # Structural invariant: Assessment has no authorization outcome field.
        engine = RiskEngine(MockRiskHistory())
        report = await engine.assess(context(), Signals())
        dumped = report.model_dump()
        assert "outcome" not in dumped and "permitted" not in dumped
        assert "authorization" not in dumped
