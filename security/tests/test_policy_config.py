"""Policy configuration packs: loading, validation, consistency, dev/prod
distinction, privacy interface compatibility, synthetic evaluation."""
from pathlib import Path
from uuid import uuid4

import pytest

from security.policies.config import (
    PolicyEnvironment,
    check_pack_consistency,
    load_agent_permissions,
    load_bundle_pack,
    load_policy_configuration,
    load_privacy_policy,
    reload_policy_configuration,
)
from security.tests.conftest import ORG
from security.zero_trust.policy_engine import (
    AuthorizationRequest,
    PolicyError,
    PolicyEvaluator,
    PolicyManager,
    ResourceRef,
    RiskContext,
)

POLICIES = Path(__file__).resolve().parents[2] / "security" / "policies"


# -- loading & validation ---------------------------------------------------------

def test_default_policy_loads_and_validates():
    bundle = load_bundle_pack(POLICIES / "default_policy.yaml",
                              organization_id=ORG)
    assert bundle.version == "1.1.0"
    assert len(bundle.rules) > 10
    assert "inference.operator" in bundle.roles


def test_privacy_and_permissions_packs_load():
    privacy = load_privacy_policy(POLICIES / "privacy_policy.yaml")
    assert privacy["data_classes"]["credentials_secrets"]["handling"] == \
        "never_store_never_log"
    perms = load_agent_permissions(POLICIES / "agent_permissions.yaml")
    assert "permissions.manage" in perms["prohibited_self_declarations"]


def test_full_configuration_load():
    config = load_policy_configuration(POLICIES, organization_id=ORG)
    assert config.environment is PolicyEnvironment.DEVELOPMENT
    assert config.versions["default_policy"] == "1.1.0"
    assert config.is_production is False
    # Consistency issues are reported, not raised.
    assert all(i.pack for i in config.issues)


def test_invalid_policy_rejected(tmp_path):
    bad = tmp_path / "default_policy.yaml"
    bad.write_text("""
version: not-a-version
rules:
  - id: Bad Rule!
    effect: allow
    actions: ["*"]
""")
    with pytest.raises(PolicyError):
        load_bundle_pack(bad, organization_id=ORG)


def test_unrestricted_allow_flagged():
    from security.zero_trust.policy import Effect, PolicyBundle, PolicyRule
    bundle = PolicyBundle(
        version="9.9.9", organization_id=ORG,
        rules=(PolicyRule(id="wide-open", effect=Effect.ALLOW,
                          actions=("*",)),))
    issues = check_pack_consistency(bundle, {},
                                    {"data_classes": {"credentials_secrets":
                                                      {"handling": "never_store_never_log"}}},
                                    PolicyEnvironment.DEVELOPMENT)
    assert any(i.code == "unrestricted_allow" for i in issues)


def test_privileged_self_declaration_flagged():
    from security.zero_trust.policy import PolicyBundle
    bundle = PolicyBundle(version="1.0.0", organization_id=ORG, rules=())
    perms = {"capability_to_permission": {"x": "permissions.manage"},
             "prohibited_self_declarations": ["permissions.manage"]}
    privacy = {"data_classes": {"credentials_secrets":
                                {"handling": "never_store_never_log"}}}
    issues = check_pack_consistency(bundle, perms, privacy,
                                    PolicyEnvironment.DEVELOPMENT)
    assert any(i.code == "privileged_self_declaration" for i in issues)


def test_production_environment_requires_review():
    from security.zero_trust.policy import PolicyBundle
    bundle = PolicyBundle(version="1.0.0", organization_id=ORG, rules=())
    issues = check_pack_consistency(bundle, {},
                                    {"data_classes": {"credentials_secrets":
                                                      {"handling": "never_store_never_log"}}},
                                    PolicyEnvironment.PRODUCTION)
    assert any(i.code == "production_review_required" for i in issues)


def test_reload_returns_new_immutable_config():
    first = load_policy_configuration(POLICIES, organization_id=ORG)
    second = reload_policy_configuration(first, policies_dir=POLICIES,
                                         organization_id=ORG)
    assert second is not first
    assert second.versions == first.versions
    assert first.loaded_at <= second.loaded_at


# -- synthetic evaluation through the loaded bundle --------------------------------

def areq(agent, org=ORG, action="inference.generate", rid="local",
         risk=None, roles=None):
    return AuthorizationRequest(
        organization_id=org, subject_ref=agent, agent_ref=agent,
        principal_kind="agent", action=action,
        resource=ResourceRef(type="model", id=rid, owner_ref=agent,
                             organization_id=org),
        risk=risk,
        subject_attributes={"roles": roles or []})


async def test_loaded_bundle_denies_by_default_and_allows_bounded():
    config = load_policy_configuration(POLICIES, organization_id=ORG)
    # Activate the loaded bundle directly in a manager's store.
    manager = PolicyManager()
    active = config.bundle.model_copy(update={"status": "active"})
    await manager.store.activate(ORG, config.bundle.version, active)
    evaluator = PolicyEvaluator()

    # Unknown action -> deny.
    d = evaluator.evaluate(areq(uuid4(), action="admin.delete"), active)
    assert d.outcome.value == "deny"

    # Standard model, low risk, no roles -> allow via allow-agent-standard-model.
    low = RiskContext(score=0.1, band="LOW", available=True)
    d = evaluator.evaluate(areq(uuid4(), risk=low), active)
    assert d.outcome.value == "allow"

    # High risk -> approval required, never allow.
    high = RiskContext(score=0.9, band="HIGH", available=True)
    d = evaluator.evaluate(areq(uuid4(), risk=high), active)
    assert d.outcome.value == "require_approval"

    # External model alias -> explicit deny beats everything.
    d = evaluator.evaluate(areq(uuid4(), rid="gpt-4o", risk=low), active)
    assert d.outcome.value == "deny"

    # Suspended agent state -> deny via lifecycle rule.
    req = areq(uuid4(), risk=low).model_copy(update={
        "subject_attributes": {"agent_state": "suspended"}})
    d = evaluator.evaluate(req, active)
    assert d.outcome.value == "deny"


async def test_operator_role_enables_bounded_inference():
    config = load_policy_configuration(POLICIES, organization_id=ORG)
    active = config.bundle.model_copy(update={"status": "active"})
    evaluator = PolicyEvaluator()
    medium = RiskContext(score=0.4, band="MEDIUM", available=True)
    agent = uuid4()
    # With operator role -> allow on any model id at MEDIUM risk.
    d = evaluator.evaluate(
        areq(agent, rid="local-large", risk=medium,
             roles=["inference.operator"]), active)
    assert d.outcome.value == "allow"
    # Without role, non-local model at MEDIUM -> deny.
    d = evaluator.evaluate(areq(agent, rid="local-large", risk=medium), active)
    assert d.outcome.value == "deny"
