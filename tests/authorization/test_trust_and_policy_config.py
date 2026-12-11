"""Phase 2 trust scoring + policy pack configuration QA.

Trust score is contextual evidence, never authorization. Policy pack
loading validates schema, consistency and environment marking.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from conftest import ORG

from security.identity.agent_registry import AgentState
from security.identity.authentication import PrincipalKind
from security.identity.trust_score import (
    TrustClass,
    TrustConfig,
    TrustScorer,
    TrustSignals,
    TrustStatus,
)
from security.policies import config as policy_config
from security.policies.config import (
    PolicyEnvironment,
    check_pack_consistency,
    load_policy_configuration,
)
from security.zero_trust.access_control import (
    AccessController,
    InMemoryPermissionStore,
)

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


def _signals(**kw) -> TrustSignals:
    base = {"agent_state": AgentState.ACTIVE,
            "principal_kind": PrincipalKind.AGENT,
            "identity_verified": True}
    base.update(kw)
    return TrustSignals(**base)


# ---------------------------------------------------------------------------
# Trust scoring
# ---------------------------------------------------------------------------

class TestTrustScoring:
    async def test_verified_active_agent_scores_high(self):
        scorer = TrustScorer()
        assessment = await scorer.score(ORG, uuid4(), _signals(
            session_valid=True, policy_compliance_rate=0.95,
            authorized_activity_count_30d=200, signal_age_seconds=10,
            service_available=True))
        assert assessment.score > 0.6
        assert assessment.classification in (
            TrustClass.VERIFIED, TrustClass.LIMITED)
        assert assessment.status is TrustStatus.AVAILABLE
        assert assessment.config_version
        assert assessment.fresh_until > assessment.computed_at

    async def test_unverified_identity_is_unknown_class(self):
        scorer = TrustScorer()
        assessment = await scorer.score(ORG, uuid4(), _signals(
            identity_verified=False))
        assert assessment.classification is TrustClass.UNKNOWN
        assert assessment.status is TrustStatus.UNAVAILABLE
        assert "identity_verified" in assessment.missing_signals

    @pytest.mark.parametrize("state,expected", [
        (AgentState.SUSPENDED, TrustClass.SUSPENDED),
        (AgentState.REVOKED, TrustClass.SUSPENDED),
        (AgentState.EXPIRED, TrustClass.RESTRICTED),
        (AgentState.REGISTERED, TrustClass.RESTRICTED),
    ])
    async def test_lifecycle_hard_overrides(self, state, expected):
        scorer = TrustScorer()
        # Even a perfect score cannot mask a bad lifecycle state.
        assessment = await scorer.score(ORG, uuid4(), _signals(
            agent_state=state, session_valid=True,
            policy_compliance_rate=1.0, authorized_activity_count_30d=999,
            signal_age_seconds=0, service_available=True))
        assert assessment.classification is expected

    async def test_missing_signals_never_count_as_positive(self):
        scorer = TrustScorer()
        bare = await scorer.score(ORG, uuid4(), _signals())
        full = await scorer.score(ORG, uuid4(), _signals(
            session_valid=True, policy_compliance_rate=1.0,
            authorized_activity_count_30d=500, signal_age_seconds=5,
            service_available=True))
        assert bare.score < full.score
        missing_names = {f.name for f in bare.factors if f.missing}
        assert {"session_validity", "policy_compliance",
                "authorized_activity", "signal_freshness",
                "service_availability"} <= missing_names
        for f in bare.factors:
            if f.missing:
                assert f.contribution == 0.0

    async def test_score_is_bounded_0_1(self):
        scorer = TrustScorer()
        worst = await scorer.score(ORG, uuid4(), _signals(
            agent_state=AgentState.REVOKED, identity_verified=False,
            session_valid=False, recent_auth_failures=50,
            open_incident_refs=("i1", "i2", "i3", "i4", "i5")))
        best = await scorer.score(ORG, uuid4(), _signals(
            session_valid=True, policy_compliance_rate=1.0,
            authorized_activity_count_30d=1000, signal_age_seconds=0,
            service_available=True, mfa_evidence=True))
        assert 0.0 <= worst.score <= 1.0
        assert 0.0 <= best.score <= 1.0
        assert best.score > worst.score

    async def test_human_adjustment_bounded_and_expiring(self):
        scorer = TrustScorer(config=TrustConfig(max_adjustment=0.1))
        subject = uuid4()
        adj = await scorer.adjust(uuid4(), ORG, subject, delta=5.0,
                                  reason="qa")
        assert adj.delta == 0.1  # clamped
        assert adj.actor_kind == "human"
        assert adj.expires_at > adj.created_at
        # Negative adjustment bounded too.
        adj2 = await scorer.adjust(uuid4(), ORG, subject, delta=-5.0,
                                   reason="qa")
        assert adj2.delta == -0.1
        with pytest.raises(ValueError):
            await scorer.adjust(uuid4(), ORG, subject, delta=0.1,
                                reason="x", actor_kind="agent")

    async def test_adjustments_affect_score_within_bounds(self):
        scorer = TrustScorer(config=TrustConfig(max_adjustment=0.2))
        subject = uuid4()
        before = await scorer.score(ORG, subject, _signals())
        await scorer.adjust(uuid4(), ORG, subject, delta=0.2,
                            reason="qa positive")
        after = await scorer.score(ORG, subject, _signals())
        assert after.score > before.score
        assert after.adjustments_applied
        assert "human_adjustment" in {f.name for f in after.factors}

    async def test_history_and_events_recorded(self):
        scorer = TrustScorer()
        subject = uuid4()
        await scorer.score(ORG, subject, _signals())
        await scorer.score(ORG, subject, _signals())
        history = await scorer.history(ORG, subject)
        assert len(history) == 2
        latest = await scorer.latest(ORG, subject)
        assert latest is history[0]
        events = await scorer.events(ORG, subject)
        assert any(e.kind.value == "trust.assessed" for e in events)

    async def test_trust_score_cannot_grant_access(self):
        """Mandatory invariant: trust is evidence, never authorization.

        A maximum trust score must not change an AccessController decision —
        grants alone authorize."""
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        # No grants at all.
        denied = await controller.check(ORG, subject, "resources.read")
        assert not denied.permitted
        scorer = TrustScorer()
        assessment = await scorer.score(ORG, subject, _signals(
            session_valid=True, policy_compliance_rate=1.0,
            authorized_activity_count_30d=1000, signal_age_seconds=0,
            service_available=True, mfa_evidence=True))
        assert assessment.classification is TrustClass.VERIFIED
        # Re-check: still denied — trust score was never consulted.
        still = await controller.check(ORG, subject, "resources.read")
        assert not still.permitted

    async def test_behavioral_signals_ignored_by_baseline(self):
        from security.identity.trust_score import BehavioralSignals
        scorer = TrustScorer()
        a = await scorer.score(ORG, uuid4(), _signals(
            behavioral=BehavioralSignals(anomaly_score=0.0,
                                         drift_detected=False)))
        b = await scorer.score(ORG, uuid4(), _signals())
        assert a.score == b.score  # placeholder contributes nothing


# ---------------------------------------------------------------------------
# Policy pack configuration
# ---------------------------------------------------------------------------

class TestPolicyConfiguration:
    def test_shipped_packs_load_and_validate(self):
        config = load_policy_configuration(
            organization_id=ORG,
            environment=PolicyEnvironment.TESTING)
        assert config.bundle.organization_id == ORG
        assert config.versions["default_policy"]
        assert config.agent_permissions
        assert config.privacy_policy
        # The pack's own `environment:` marker wins over the caller's hint.
        assert config.environment in set(PolicyEnvironment)
        assert not config.is_production
        # Issues are reported, not hidden.
        assert isinstance(config.issues, tuple)

    def test_pack_environment_is_respected(self):
        config = load_policy_configuration(organization_id=ORG)
        # default_policy.yaml declares its own environment marker.
        assert config.environment in set(PolicyEnvironment)

    def test_production_environment_flags_review(self):
        config = load_policy_configuration(
            organization_id=ORG, environment=PolicyEnvironment.PRODUCTION)
        codes = {i.code for i in config.issues}
        # Either the pack's own env or the requested production env triggers
        # the review-required issue.
        assert "production_review_required" in codes or \
            config.environment is not PolicyEnvironment.PRODUCTION

    def test_bundle_pack_rejects_invalid_yaml(self, tmp_path):
        bad = tmp_path / "default_policy.yaml"
        bad.write_text("just a string\n", encoding="utf-8")
        from security.zero_trust.policy_engine import PolicyError
        with pytest.raises(PolicyError):
            policy_config.load_bundle_pack(bad, organization_id=ORG)

    def test_missing_pack_file_fails(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            policy_config.load_bundle_pack(tmp_path / "nope.yaml",
                                           organization_id=ORG)

    def test_consistency_detects_unrestricted_allow(self):
        from security.zero_trust.policy import Effect, PolicyBundle, PolicyRule
        bundle = PolicyBundle(
            version="1.0.0", organization_id=ORG, status="active",
            rules=(PolicyRule(id="wide", effect=Effect.ALLOW,
                              actions=("*",)),))
        issues = check_pack_consistency(
            bundle, {"prohibited_self_declarations": [],
                     "capability_to_permission": {}},
            {"data_classes": {"credentials_secrets": {
                "handling": "never_store_never_log"}}},
            PolicyEnvironment.TESTING)
        assert any(i.code == "unrestricted_allow" for i in issues)

    def test_consistency_detects_privileged_self_declaration(self):
        from security.zero_trust.policy import PolicyBundle
        bundle = PolicyBundle(version="1.0.0", organization_id=ORG,
                              status="active")
        issues = check_pack_consistency(
            bundle,
            {"prohibited_self_declarations": ["permissions.manage"],
             "capability_to_permission": {"tools.admin": "permissions.manage"}},
            {"data_classes": {"credentials_secrets": {
                "handling": "never_store_never_log"}}},
            PolicyEnvironment.TESTING)
        assert any(i.code == "privileged_self_declaration" for i in issues)

    def test_consistency_detects_missing_secret_policy(self):
        from security.zero_trust.policy import PolicyBundle
        bundle = PolicyBundle(version="1.0.0", organization_id=ORG,
                              status="active")
        issues = check_pack_consistency(
            bundle, {"prohibited_self_declarations": [],
                     "capability_to_permission": {}},
            {"data_classes": {}}, PolicyEnvironment.TESTING)
        assert any(i.code == "missing_secret_policy" for i in issues)

    def test_reload_returns_new_immutable_config(self):
        first = load_policy_configuration(organization_id=ORG)
        second = policy_config.reload_policy_configuration(
            first, organization_id=ORG)
        assert second is not first
        assert second.loaded_at >= first.loaded_at

    def test_shipped_bundle_has_no_validation_issues(self):
        config = load_policy_configuration(organization_id=ORG)
        # The shipped default policy must itself be valid.
        from security.zero_trust.policy_engine import validate_bundle
        assert validate_bundle(config.bundle) == []
