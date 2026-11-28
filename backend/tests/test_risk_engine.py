import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.config import Settings
from backend.contracts.gateway import Context, Identity
from backend.contracts.interfaces import InferenceRequest
from backend.core.risk_engine import (
    MockRiskHistory,
    Observation,
    RiskEngine,
    ScoringConfig,
    Signals,
    Weights,
    score,
)
from backend.main import create_app

NOW = datetime(2026, 1, 1, tzinfo=UTC)
DEFAULT = ScoringConfig()


def obs(value, **changes):
    return Observation.model_validate({"available": True, "value": value, "confidence": 1, "observed_at": NOW} | changes)


def uniform(percent):
    return Signals(**{name: obs(100 - percent if name in ("agent_trust", "rag_integrity") else percent,
                                scale="percent") for name in Weights.model_fields})


def ctx():
    return Context(organization_id=uuid4(), agent_ref=uuid4(), request_id=uuid4(), decision_id=uuid4())


@pytest.mark.parametrize(("percent", "category"), [(0, "LOW"), (29, "LOW"), (30, "MEDIUM"),
                        (59, "MEDIUM"), (60, "HIGH"), (85, "CRITICAL"), (100, "CRITICAL")])
def test_normalization_boundaries_and_replay(percent, category):
    signals = uniform(percent)
    result = score(signals, DEFAULT, NOW)
    assert result.category == category and result.score == percent / 100
    assert score(Signals.model_validate_json(signals.model_dump_json()), DEFAULT, NOW) == result
    assert all(f.contribution is not None for f in result.factors)
    assert sum(f.contribution for f in result.factors if f.contribution is not None) == pytest.approx(result.score)


def test_conflict_confidence_and_weights():
    signals = uniform(0).model_copy(update={"threat": obs(1, confidence=0.5)})
    result = score(signals, DEFAULT, NOW)
    assert result.coverage == 0.875
    assert result.score == pytest.approx(12.5 / 87.5)
    assert result.factors[0].contribution == result.score
    changed = ScoringConfig(weights=Weights(threat=100), medium=0.2)
    assert score(signals, changed, NOW).category == "MEDIUM"


def test_missing_stale_future_zero_and_unavailable():
    signals = Signals(threat=Observation(available=False), behavior=obs(0, confidence=0),
                      graph=obs(0, observed_at=NOW + timedelta(seconds=1)),
                      privacy=obs(0, observed_at=NOW - timedelta(seconds=301)),
                      agent_trust=obs(1, observed_at=NOW - timedelta(seconds=300)))
    result = score(signals, DEFAULT, NOW)
    assert result.score is None and result.category == "UNKNOWN" and result.coverage == 0.1
    assert [f.status for f in result.factors] == ["unavailable", "zero_confidence", "future",
                                                  "stale", "missing", "used"]
    assert score(Signals(), DEFAULT, NOW).category == "UNKNOWN"


def test_partial_coverage_boundary():
    signals = uniform(100).model_copy(update={"privacy": None, "graph": None})
    result = score(signals, DEFAULT, NOW)
    assert result.coverage == 0.65 and result.category == "CRITICAL"
    assert score(signals, ScoringConfig(min_coverage=0.66), NOW).category == "UNKNOWN"


@pytest.mark.parametrize("changes", [{"value": -1}, {"value": 1.1}, {"value": float("nan")},
    {"value": float("inf")}, {"value": True}, {"confidence": -0.01}, {"confidence": 2},
    {"available": False}, {"confidence": None}, {"observed_at": datetime(2026, 1, 1)},
    {"scale": "unknown"}, {"extra_field": 1}])
def test_invalid_observations(changes):
    with pytest.raises(ValidationError):
        Observation.model_validate(obs(0).model_dump() | changes)


@pytest.mark.parametrize("changes", [{"weights": {"threat": 0}}, {"medium": 0.7},
                                     {"critical": 0.6}, {"min_coverage": 0}, {"version": 0}])
def test_invalid_configuration(changes):
    with pytest.raises(ValidationError):
        ScoringConfig(**changes)


def test_review_activation_and_history():
    async def scenario():
        verifier = Mock(approved=AsyncMock(return_value=False))
        engine = RiskEngine(MockRiskHistory(), verifier)
        context = ctx()
        old = await engine.assess(context, Signals())
        proposal, review = ScoringConfig(version=2, high=0.75), uuid4()
        with pytest.raises(PermissionError):
            await engine.activate(proposal, review)
        verifier.approved.return_value = True
        await engine.activate(proposal, review)
        verifier.approved.assert_awaited_with(review, DEFAULT, proposal)
        with pytest.raises(ValueError):
            await engine.activate(proposal, review)
        new = await engine.assess(context, Signals())
        assert new.config == proposal and new.review_ref == review
        assert old.config == DEFAULT and old.review_ref is None
        assert await engine.history.get(context.organization_id, old.assessment_id) == old
        assert await engine.history.get(uuid4(), old.assessment_id) is None
        port = engine.gateway_port(AsyncMock(return_value=Signals(threat=Observation(available=False))))
        with pytest.raises(ConnectionError):
            await port(context, InferenceRequest.model_validate({"model":"local","input":[{"content":"fixture"}]}))
    asyncio.run(scenario())


def test_api_requires_independent_access():
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    access = AsyncMock(return_value=identity)
    headers = {"Authorization": "Bearer synthetic"}
    with TestClient(create_app(Settings(environment="testing"), risk_access=access)) as client:
        path = "/v1/risk-assessments"
        assert client.post(path, json={}).status_code == 401
        result = client.post(path, json={}, headers=headers)
        assert result.status_code == 201
        access.assert_awaited_with("synthetic", "risk.submit", None)
        report = result.json()["data"]
        assert report["explanation"]["category"] == "UNKNOWN"
        resource = f"{path}/{report['assessment_id']}"
        assert client.get(resource, headers=headers).json()["data"] == report
        access.return_value = Identity(organization_id=uuid4(), agent_ref=uuid4())
        assert client.get(resource, headers=headers).status_code == 404


def test_concurrent_activation_rejects_stale_review():
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()

        async def verify(ref, previous, proposal):
            if proposal.high == 0.70:
                entered.set()
                await release.wait()
            return True

        engine = RiskEngine(MockRiskHistory(), Mock(approved=verify))
        stale = asyncio.create_task(engine.activate(ScoringConfig(version=2, high=0.70), uuid4()))
        await entered.wait()
        current = ScoringConfig(version=2, high=0.72)
        await engine.activate(current, uuid4())
        release.set()
        with pytest.raises(ValueError):
            await stale
        assert (await engine.assess(ctx(), Signals())).config == current

    asyncio.run(scenario())


def test_gateway_result_links_to_recorded_assessment():
    async def scenario():
        engine = RiskEngine(MockRiskHistory())
        context = ctx()
        fresh = obs(0.5, observed_at=datetime.now(UTC))
        signals = Signals(**{name: fresh for name in Weights.model_fields})
        port = engine.gateway_port(AsyncMock(return_value=signals))
        result = await port(context, InferenceRequest.model_validate({"model":"local","input":[{"content":"fixture"}]}))
        assert result.assessment_id is not None
        report = await engine.history.get(context.organization_id, result.assessment_id)
        assert report is not None
        assert result.score == report.explanation.score == 0.5
        assert result.category == report.explanation.category == "MEDIUM"
        assert result.config_version == report.config.version

    asyncio.run(scenario())
