"""Trust scoring: deterministic baseline, classifications, missing signals,
freshness, adjustments, history, events, explainability — evidence only."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from security.identity.agent_registry import AgentState
from security.identity.authentication import PrincipalKind
from security.identity.trust_score import (
    BehavioralSignals,
    TrustClass,
    TrustConfig,
    TrustScorer,
    TrustSignals,
)
from security.tests.conftest import ORG


def signals(**kw):
    base = {
        "agent_state": AgentState.ACTIVE,
        "principal_kind": PrincipalKind.AGENT,
        "identity_verified": True,
        "session_valid": True,
        "policy_compliance_rate": 0.9,
        "authorized_activity_count_30d": 50,
        "service_available": True,
        "signal_age_seconds": 10,
    }
    base.update(kw)
    return TrustSignals(**base)


async def test_baseline_verified_agent():
    scorer = TrustScorer()
    subject = uuid4()
    a = await scorer.score(ORG, subject, signals())
    assert 0.0 <= a.score <= 1.0
    assert a.classification in (TrustClass.VERIFIED, TrustClass.LIMITED)
    assert a.status.value == "available"
    assert a.config_version == scorer.config.config_version
    assert a.fresh_until > a.computed_at


async def test_unverified_identity_is_unknown():
    scorer = TrustScorer()
    a = await scorer.score(ORG, uuid4(), signals(identity_verified=False))
    assert a.classification is TrustClass.UNKNOWN
    assert a.status.value == "unavailable"


async def test_suspended_and_revoked_classification():
    scorer = TrustScorer()
    a = await scorer.score(ORG, uuid4(),
                           signals(agent_state=AgentState.SUSPENDED))
    assert a.classification is TrustClass.SUSPENDED
    b = await scorer.score(ORG, uuid4(),
                           signals(agent_state=AgentState.REVOKED))
    assert b.classification is TrustClass.SUSPENDED


async def test_missing_signals_recorded_not_assumed():
    scorer = TrustScorer()
    a = await scorer.score(ORG, uuid4(), signals(
        session_valid=None, policy_compliance_rate=None,
        authorized_activity_count_30d=None, service_available=None,
        signal_age_seconds=None))
    assert "session_validity" in a.missing_signals
    assert "policy_compliance" in a.missing_signals
    assert "authorized_activity" in a.missing_signals
    assert "service_availability" in a.missing_signals
    assert "signal_freshness" in a.missing_signals
    for f in a.factors:
        if f.name in a.missing_signals:
            assert f.missing and f.contribution == 0.0


async def test_open_incidents_reduce_score():
    scorer = TrustScorer()
    clean = await scorer.score(ORG, uuid4(), signals())
    flagged = await scorer.score(ORG, uuid4(),
                                 signals(open_incident_refs=("inc-1", "inc-2")))
    assert flagged.score < clean.score


async def test_auth_failures_reduce_score():
    scorer = TrustScorer()
    clean = await scorer.score(ORG, uuid4(), signals(recent_auth_failures=0))
    noisy = await scorer.score(ORG, uuid4(), signals(recent_auth_failures=8))
    assert noisy.score < clean.score


async def test_stale_signals_penalized():
    scorer = TrustScorer()
    fresh = await scorer.score(ORG, uuid4(), signals(signal_age_seconds=10))
    stale = await scorer.score(ORG, uuid4(), signals(signal_age_seconds=99999))
    assert stale.score < fresh.score


async def test_freshness_window():
    scorer = TrustScorer(TrustConfig(max_assessment_age_seconds=60))
    a = await scorer.score(ORG, uuid4(), signals())
    assert a.is_fresh()
    assert not a.is_fresh(datetime.now(UTC) + timedelta(seconds=120))


async def test_human_adjustment_bounded_and_expiring():
    scorer = TrustScorer()
    subject = uuid4()
    # Weakened profile so the score has headroom for a positive adjustment.
    weak = signals(recent_auth_failures=8,
                   open_incident_refs=("inc-1",), policy_compliance_rate=0.3)
    before = await scorer.score(ORG, subject, weak)
    adj = await scorer.adjust(uuid4(), ORG, subject, delta=10.0,
                              reason="post-incident review")
    assert adj.delta <= scorer.config.max_adjustment  # clamped
    after = await scorer.score(ORG, subject, weak)
    assert after.score > before.score
    assert adj.adjustment_id in after.adjustments_applied
    # Agent actors cannot adjust.
    with pytest.raises(ValueError):
        await scorer.adjust(uuid4(), ORG, subject, 0.1, reason="x",
                            actor_kind="agent")


async def test_adjustment_expires():
    scorer = TrustScorer(TrustConfig(adjustment_ttl_seconds=0.05))
    subject = uuid4()
    await scorer.score(ORG, subject, signals())
    await scorer.adjust(uuid4(), ORG, subject, 0.2, reason="temp")
    await __import__("asyncio").sleep(0.06)
    a = await scorer.score(ORG, subject, signals())
    assert a.adjustments_applied == ()


async def test_history_and_events():
    scorer = TrustScorer()
    subject = uuid4()
    await scorer.score(ORG, subject, signals())
    await scorer.score(ORG, subject, signals(recent_auth_failures=5))
    history = await scorer.history(ORG, subject)
    assert len(history) == 2
    assert history[0].score <= history[1].score  # newest first (failures lowered it)
    events = await scorer.events(ORG, subject)
    assert any(e.kind.value == "trust.assessed" for e in events)


async def test_determinism():
    scorer = TrustScorer()
    s = signals()
    a = await scorer.score(ORG, uuid4(), s)
    b = await scorer.score(ORG, uuid4(), s)
    assert a.score == b.score
    assert [f.contribution for f in a.factors] == [f.contribution for f in b.factors]


async def test_behavioral_signals_ignored_by_baseline():
    scorer = TrustScorer()
    a = await scorer.score(ORG, uuid4(), signals(
        behavioral=BehavioralSignals(anomaly_score=0.99, drift_detected=True)))
    b = await scorer.score(ORG, uuid4(), signals())
    assert a.score == b.score  # behavioral inputs are placeholders only


async def test_trust_is_evidence_not_authority():
    """A perfect trust score produces no authorization artifact — the
    assessment carries no permit/deny field by design."""
    scorer = TrustScorer()
    a = await scorer.score(ORG, uuid4(), signals())
    assert not hasattr(a, "permitted")
    assert a.classification is not TrustClass.SUSPENDED or a.score < 1.0
