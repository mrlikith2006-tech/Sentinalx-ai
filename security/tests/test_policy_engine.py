"""Zero Trust policy engine: schemas, RBAC/ABAC, deny precedence, priorities,
org isolation, risk-never-grants, versioning, approval lifecycle, explanations,
adapters, YAML loading, fail-closed behavior."""
from uuid import uuid4

import pytest
from pydantic import ValidationError

from security.tests.conftest import ORG, ORG_B, Actor
from security.zero_trust.policy import (
    Effect,
    PolicyBundle,
    PolicyRule,
    RoleBinding,
    RoleDefinition,
    action_matches,
    evaluate_condition,
)
from security.zero_trust.policy_engine import (
    AuthorizationRequest,
    GatewayAuthorizationAdapter,
    Outcome,
    PolicyConflict,
    PolicyError,
    PolicyEvaluator,
    PolicyManager,
    PolicyPermissionDenied,
    PolicyUnavailable,
    ResourceRef,
    RestAccessAdapter,
    RiskContext,
    bundle_from_yaml,
    validate_bundle,
)


def rule(rid, effect, actions=("inference.generate",), when=None, priority=0,
         rtypes=(), ridp=(), enabled=True):
    return PolicyRule(id=rid, effect=effect, actions=actions, when=when or {},
                      priority=priority, resource_types=rtypes,
                      resource_id_patterns=ridp, enabled=enabled)


def bundle(org=ORG, rules=(), roles=None, bindings=(), version="1.0.0"):
    return PolicyBundle(version=version, organization_id=org, status="active",
                        rules=tuple(rules), roles=roles or {},
                        role_bindings=tuple(bindings))


def areq(org=ORG, agent=None, action="inference.generate", rtype="model",
        rid="local", risk=None, session_valid=None, subject_attrs=None,
        req_attrs=None, resource_org=None):
    agent = agent or uuid4()
    return AuthorizationRequest(
        organization_id=org, subject_ref=agent, agent_ref=agent,
        principal_kind="agent", action=action,
        resource=ResourceRef(type=rtype, id=rid, owner_ref=agent,
                             organization_id=resource_org),
        risk=risk, session_valid=session_valid,
        subject_attributes=subject_attrs or {},
        request_attributes=req_attrs or {})


async def activated_manager(org=ORG, rules=(), roles=None, bindings=(),
                            version="1.0.0"):
    manager = PolicyManager()
    b = bundle(org, rules, roles, bindings, version)
    # Bypass lifecycle for evaluation tests: activate directly in store.
    active = b.model_copy(update={"status": "active"})
    await manager.store.activate(org, version, active)
    return manager


# -- condition primitives ------------------------------------------------------

def test_condition_operators():
    assert evaluate_condition("a", False, "a")
    assert evaluate_condition(["a", "b"], False, "b")
    assert not evaluate_condition("a", False, {"neq": "a"})
    assert evaluate_condition("abc", False, {"contains": "b"})
    assert evaluate_condition("abcdef", False, {"prefix": "abc"})
    assert evaluate_condition("model-x", False, {"matches": "model-*"})
    assert evaluate_condition(0.9, False, {"gte": 0.8})
    assert evaluate_condition(5, False, {"in": [1, 5, 9]})
    assert evaluate_condition(None, True, "anything") is False  # missing never matches
    assert evaluate_condition("x", False, {"eq": "x"})


def test_action_patterns():
    assert action_matches(("inference.*",), "inference.generate")
    assert action_matches(("*",), "anything.at.all")
    assert action_matches(("audit.read",), "audit.read")
    assert not action_matches(("audit.read",), "audit.write")
    assert not action_matches(("inference.generate",), "inference.generatex")


# -- evaluation ------------------------------------------------------------------

async def test_deny_by_default():
    manager = await activated_manager(rules=[])
    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.DENY
    assert "no_rules_evaluated" in decision.reason_codes


async def test_simple_allow():
    manager = await activated_manager(rules=[
        rule("allow-all-inference", Effect.ALLOW, when={"request.action": "inference.generate"})])
    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.ALLOW
    assert decision.policy_version == "1.0.0"
    assert decision.matched_rules[0].rule_id == "allow-all-inference"


async def test_deny_precedence_over_allow():
    manager = await activated_manager(rules=[
        rule("allow", Effect.ALLOW, priority=1),
        rule("deny", Effect.DENY, priority=0)])
    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.DENY
    assert "explicit_deny" in decision.reason_codes


async def test_deny_wins_regardless_of_priority():
    manager = await activated_manager(rules=[
        rule("allow", Effect.ALLOW, priority=1000),
        rule("deny", Effect.DENY, priority=-1000)])
    assert (await manager.evaluate(areq())).outcome is Outcome.DENY


async def test_priority_selects_among_allows():
    manager = await activated_manager(rules=[
        rule("low", Effect.ALLOW, priority=1, when={"request.action": "inference.generate"}),
        rule("high", Effect.ALLOW, priority=50, when={"request.action": "inference.generate"})])
    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.ALLOW
    assert any(m.rule_id == "high" for m in decision.matched_rules)


async def test_approval_beats_allow_at_equal_priority():
    manager = await activated_manager(rules=[
        rule("allow", Effect.ALLOW, priority=10),
        rule("approve", Effect.REQUIRE_APPROVAL, priority=10)])
    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.REQUIRE_APPROVAL


async def test_higher_priority_allow_beats_lower_approval():
    manager = await activated_manager(rules=[
        rule("allow", Effect.ALLOW, priority=100),
        rule("approve", Effect.REQUIRE_APPROVAL, priority=1)])
    assert (await manager.evaluate(areq())).outcome is Outcome.ALLOW


async def test_action_and_resource_matching():
    manager = await activated_manager(rules=[
        rule("model-only", Effect.ALLOW, actions=("inference.generate",),
             rtypes=("model",), ridp=("gpt-*",),
             when={"request.action": "inference.generate"})])
    # Wrong action
    assert (await manager.evaluate(areq(action="audit.read"))).outcome is Outcome.DENY
    # Wrong resource type
    assert (await manager.evaluate(areq(rtype="dataset"))).outcome is Outcome.DENY
    # Non-matching id pattern
    assert (await manager.evaluate(areq(rid="local"))).outcome is Outcome.DENY
    # Match
    assert (await manager.evaluate(areq(rid="gpt-4o"))).outcome is Outcome.ALLOW


async def test_org_isolation_hard_boundary():
    manager = await activated_manager(rules=[rule("a", Effect.ALLOW)])
    decision = await manager.evaluate(areq(resource_org=ORG_B))
    assert decision.outcome is Outcome.DENY
    assert "cross_tenant_resource" in decision.reason_codes


async def test_org_scoped_policy_isolation():
    """A bundle for org A must not authorize org B requests."""
    manager = await activated_manager(org=ORG, rules=[rule("a", Effect.ALLOW)])
    with pytest.raises(PolicyUnavailable):
        await manager.evaluate(areq(org=ORG_B))


async def test_rbac_roles_and_permissions():
    roles = {"op": RoleDefinition(permissions=("inference.generate",))}
    bindings = (RoleBinding(subject_ref=uuid4(), roles=("op",)),)
    # subject_ref must match request.agent_ref; build accordingly.
    agent = uuid4()
    bindings = (RoleBinding(subject_ref=agent, roles=("op",)),)
    manager = await activated_manager(
        rules=[rule("op-only", Effect.ALLOW,
                    when={"subject.roles": {"contains": "op"}})],
        roles=roles, bindings=bindings)
    assert (await manager.evaluate(areq(agent=agent))).outcome is Outcome.ALLOW
    assert (await manager.evaluate(areq())).outcome is Outcome.DENY


async def test_abac_subject_and_request_attributes():
    manager = await activated_manager(rules=[
        rule("dept-a", Effect.ALLOW,
             when={"subject.department": "eng", "request.tier": {"gte": 2}})])
    ok = areq(subject_attrs={"department": "eng"}, req_attrs={"tier": 3})
    bad_dept = areq(subject_attrs={"department": "sales"}, req_attrs={"tier": 3})
    bad_tier = areq(subject_attrs={"department": "eng"}, req_attrs={"tier": 1})
    assert (await manager.evaluate(ok)).outcome is Outcome.ALLOW
    assert (await manager.evaluate(bad_dept)).outcome is Outcome.DENY
    assert (await manager.evaluate(bad_tier)).outcome is Outcome.DENY


async def test_risk_never_grants_access():
    """A low risk score alone cannot produce allow; high risk escalates."""
    # Policy that only allows when combined with a non-risk condition.
    manager = await activated_manager(rules=[
        rule("needs-agent-kind", Effect.ALLOW,
             when={"subject.principal_kind": "agent",
                   "risk.score": {"lt": 0.5}}),
        rule("high-risk-review", Effect.REQUIRE_APPROVAL, priority=10,
             when={"risk.band": "HIGH"})])
    low = await manager.evaluate(areq(risk=RiskContext(score=0.1, band="LOW")))
    assert low.outcome is Outcome.ALLOW
    high = await manager.evaluate(areq(risk=RiskContext(score=0.9, band="HIGH")))
    assert high.outcome is Outcome.REQUIRE_APPROVAL
    # No policy at all + perfect score still denies.
    empty = await activated_manager(rules=[])
    assert (await empty.evaluate(areq(risk=RiskContext(score=0.0)))).outcome is Outcome.DENY


async def test_missing_attributes_deny_safely():
    manager = await activated_manager(rules=[
        rule("needs-session", Effect.ALLOW, when={"subject.session_valid": True})])
    # session_valid None -> condition can't match -> deny.
    assert (await manager.evaluate(areq(session_valid=None))).outcome is Outcome.DENY
    assert (await manager.evaluate(areq(session_valid=True))).outcome is Outcome.ALLOW
    assert (await manager.evaluate(areq(session_valid=False))).outcome is Outcome.DENY


async def test_require_session_mode():
    manager = PolicyManager(evaluator=PolicyEvaluator(require_session=True))
    await manager.store.activate(ORG, "1.0.0",
                                 bundle(rules=[rule("a", Effect.ALLOW)]))
    assert (await manager.evaluate(areq(session_valid=None))).outcome is Outcome.DENY
    assert (await manager.evaluate(areq(session_valid=False))).outcome is Outcome.DENY
    assert (await manager.evaluate(areq(session_valid=True))).outcome is Outcome.ALLOW


async def test_unavailable_when_no_policy():
    manager = PolicyManager()
    with pytest.raises(PolicyUnavailable):
        await manager.evaluate(areq())


async def test_disabled_rules_ignored():
    manager = await activated_manager(rules=[
        rule("off", Effect.ALLOW, enabled=False)])
    assert (await manager.evaluate(areq())).outcome is Outcome.DENY


async def test_explainable_decision_contents():
    manager = await activated_manager(rules=[
        rule("deny-x", Effect.DENY, when={"request.model": "bad"}),
        rule("allow-y", Effect.ALLOW, when={"request.model": "good"})])
    decision = await manager.evaluate(areq(req_attrs={"model": "bad"}))
    assert decision.outcome is Outcome.DENY
    assert decision.policy_version == "1.0.0"
    assert decision.policy_hash is not None
    assert decision.matched_rules
    assert decision.evaluated_at.tzinfo is not None


# -- validation --------------------------------------------------------------------

def test_validate_risk_only_allow_rejected():
    bad = bundle(rules=[rule("risky", Effect.ALLOW,
                             when={"risk.score": {"lt": 0.1}})])
    issues = validate_bundle(bad)
    assert any(i.code == "risk_only_allow" for i in issues)


def test_validate_allows_risk_plus_non_risk():
    ok = bundle(rules=[rule("ok", Effect.ALLOW,
                            when={"subject.principal_kind": "agent",
                                  "risk.score": {"lt": 0.5}})])
    assert validate_bundle(ok) == []


def test_validate_duplicate_ids_and_unknown_roles():
    b = bundle(rules=[rule("x", Effect.ALLOW), rule("x", Effect.DENY)],
               bindings=(RoleBinding(subject_ref=uuid4(), roles=("ghost",)),))
    codes = {i.code for i in validate_bundle(b)}
    assert "duplicate_id" in codes and "unknown_role" in codes


def test_validate_condition_paths_rejected():
    with pytest.raises(ValidationError):
        PolicyRule(id="bad", effect=Effect.ALLOW, actions=("a",),
                   when={"credentials.password": "x"})


# -- lifecycle ---------------------------------------------------------------------

def policy_actor(org=ORG, kind="human", scopes=frozenset(
        {"policy.propose", "policy.approve", "policy.activate"}), ref=None):
    return Actor(subject_ref=ref or uuid4(), organization_id=org,
                 principal_kind=kind, scopes=scopes)


async def test_propose_approve_activate_flow():
    manager = PolicyManager()
    proposer = policy_actor()
    approver = policy_actor()
    activator = policy_actor()
    draft = bundle(rules=[rule("a", Effect.ALLOW)])

    proposed = await manager.propose(proposer, draft)
    assert proposed.status == "proposed"

    approved = await manager.approve(approver, ORG, "1.0.0")
    assert approved.status == "approved"

    active = await manager.activate(activator, ORG, "1.0.0")
    assert active.status == "active"

    decision = await manager.evaluate(areq())
    assert decision.outcome is Outcome.ALLOW

    history = await manager.history(ORG)
    kinds = [c.kind.value for c in history]
    assert kinds == ["proposed", "approved", "activated"]


async def test_self_approval_forbidden():
    manager = PolicyManager()
    actor = policy_actor()
    await manager.propose(actor, bundle(rules=[rule("a", Effect.ALLOW)]))
    with pytest.raises(PolicyPermissionDenied):
        await manager.approve(actor, ORG, "1.0.0")


async def test_non_human_cannot_approve_or_activate():
    manager = PolicyManager()
    proposer = policy_actor()
    service = policy_actor(kind="service")
    await manager.propose(proposer, bundle(rules=[rule("a", Effect.ALLOW)]))
    with pytest.raises(PolicyPermissionDenied):
        await manager.approve(service, ORG, "1.0.0")
    # Approve properly, then service cannot activate.
    approver = policy_actor()
    await manager.approve(approver, ORG, "1.0.0")
    with pytest.raises(PolicyPermissionDenied):
        await manager.activate(service, ORG, "1.0.0")


async def test_missing_scopes_denied():
    manager = PolicyManager()
    with pytest.raises(PolicyPermissionDenied):
        await manager.propose(policy_actor(scopes=frozenset()),
                              bundle(rules=[rule("a", Effect.ALLOW)]))
    with pytest.raises(PolicyPermissionDenied):
        await manager.activate(policy_actor(scopes=frozenset({"policy.approve"})),
                               ORG, "1.0.0")


async def test_invalid_policy_rejected_at_propose():
    manager = PolicyManager()
    with pytest.raises(PolicyError):
        await manager.propose(policy_actor(), bundle(rules=[
            rule("risky", Effect.ALLOW, when={"risk.score": {"lt": 0.1}})]))


async def test_cross_org_policy_rejected():
    manager = PolicyManager()
    actor = policy_actor(org=ORG)
    foreign = bundle(org=ORG_B, rules=[rule("a", Effect.ALLOW)])
    with pytest.raises(PolicyPermissionDenied):
        await manager.propose(actor, foreign)


async def test_version_conflict_and_rollback():
    manager = PolicyManager()
    p, a = policy_actor(), policy_actor()
    act = policy_actor()
    await manager.propose(p, bundle(rules=[rule("v1", Effect.ALLOW)], version="1.0.0"))
    await manager.approve(a, ORG, "1.0.0")
    await manager.activate(act, ORG, "1.0.0")
    # Duplicate version cannot be re-proposed while active.
    with pytest.raises(PolicyConflict):
        await manager.propose(p, bundle(rules=[rule("v1b", Effect.ALLOW)], version="1.0.0"))
    # Activate v2, then rollback to v1.
    await manager.propose(p, bundle(rules=[rule("v2", Effect.DENY)], version="2.0.0"))
    await manager.approve(a, ORG, "2.0.0")
    await manager.activate(act, ORG, "2.0.0")
    assert (await manager.evaluate(areq())).outcome is Outcome.DENY
    await manager.rollback(act, ORG, "1.0.0")
    assert (await manager.evaluate(areq())).outcome is Outcome.ALLOW


# -- YAML -------------------------------------------------------------------------

def test_bundle_from_yaml_and_file(tmp_path):
    text = """
version: 2.1.0
rules:
  - id: allow-inference
    effect: allow
    actions: ["inference.generate"]
    when:
      subject.principal_kind: agent
"""
    b = bundle_from_yaml(text, organization_id=ORG)
    assert b.version == "2.1.0"
    assert b.organization_id == ORG
    assert b.rules[0].id == "allow-inference"
    issues = validate_bundle(b)
    assert issues == []

    path = tmp_path / "policy.yaml"
    path.write_text(text)
    from security.zero_trust.policy_engine import load_bundle_file
    b2 = load_bundle_file(path, organization_id=ORG, version="9.9.9")
    assert b2.version == "2.1.0"  # document version wins over loader default


# -- adapters -----------------------------------------------------------------------

class FakeCtx:
    def __init__(self, org=ORG, agent=None):
        self.organization_id = org
        self.agent_ref = agent or uuid4()
        self.request_id = uuid4()
        self.decision_id = uuid4()


class FakeRequest:
    def __init__(self, model="local", refs=()):
        self.model = model
        self.retrieval_refs = refs


class FakeRisk:
    score = 0.1
    category = "LOW"
    assessment_id = None


async def test_gateway_adapter_maps_outcomes():
    agent = uuid4()
    manager = await activated_manager(rules=[
        rule("allow", Effect.ALLOW, when={"request.model": "local"}),
        rule("deny-gpt", Effect.DENY, ridp=("gpt-*",))])
    adapter = GatewayAuthorizationAdapter(manager)
    ctx = FakeCtx(agent=agent)

    auth = await adapter.authorize(ctx, FakeRequest("local"), FakeRisk())
    assert auth.outcome == "allow"

    auth = await adapter.authorize(ctx, FakeRequest("gpt-4"), FakeRisk())
    assert auth.outcome == "deny"

    # Approval-required outcome.
    manager2 = await activated_manager(version="2.0.0", rules=[
        rule("appr", Effect.REQUIRE_APPROVAL)])
    auth = await GatewayAuthorizationAdapter(manager2).authorize(
        ctx, FakeRequest("x"), FakeRisk())
    assert auth.outcome == "approval_required"
    assert auth.policy_version == "2.0.0"


async def test_gateway_adapter_unavailable_raises():
    adapter = GatewayAuthorizationAdapter(PolicyManager())
    with pytest.raises(PolicyUnavailable):
        await adapter.authorize(FakeCtx(), FakeRequest("local"), FakeRisk())


async def test_gateway_adapter_attribute_resolver():
    agent = uuid4()

    async def resolver(org, agent_ref):
        return {"department": "eng"}

    manager = await activated_manager(rules=[
        rule("eng-only", Effect.ALLOW,
             when={"subject.department": "eng"})])
    adapter = GatewayAuthorizationAdapter(manager, attribute_resolver=resolver)
    auth = await adapter.authorize(FakeCtx(agent=agent), FakeRequest("m"), FakeRisk())
    assert auth.outcome == "allow"


async def test_rest_access_adapter_fail_closed():
    agent = uuid4()

    class Identity:
        organization_id = ORG
        agent_ref = agent

    identity = Identity()
    manager = await activated_manager(rules=[
        rule("mcp-only", Effect.ALLOW, actions=("mcp.submit",))])
    adapter = RestAccessAdapter(manager)
    assert await adapter.authorize(identity, "mcp.submit", uuid4()) is True
    assert await adapter.authorize(identity, "audit.read", uuid4()) is False
    # No policy at all -> False (fail closed).
    empty = RestAccessAdapter(PolicyManager())
    assert await empty.authorize(identity, "mcp.submit", uuid4()) is False
