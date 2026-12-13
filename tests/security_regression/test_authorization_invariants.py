"""Mandatory Zero Trust authorization invariants — release gate.

Each test maps to one of the ten invariants that must pass before release
readiness is approved. They exercise the real Phase 2 components end to
end (registry -> session -> permissions -> policy -> approvals -> audit)
using only synthetic identities and harmless resources.
"""

# ruff: noqa: E402 - sys.path bootstrap for repo-root imports must precede them
from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Shared synthetic identity helpers live in the root tests/conftest.py.
from conftest import (
    ORG,
    ORG_B,
    Actor,
    mint_token,
    register_active_agent,
)

from security.human_approval.approval_engine import (
    ApprovalEngine,
)
from security.identity.agent_registry import (
    AgentNotFound,
    InvalidDeclaration,
    PermissionDenied,
)
from security.identity.agent_registry import AgentState as _AS
from security.identity.authentication import (
    AgentStateRejected,
    CredentialRevoked,
    PrincipalKind,
)
from security.identity.session_manager import (
    SessionExpired,
    SessionManager,
)
from security.identity.trust_score import (
    TrustClass,
    TrustScorer,
    TrustSignals,
)
from security.zero_trust.access_control import (
    AccessController,
    GrantDraft,
    GrantStatus,
    InMemoryPermissionStore,
)
from security.zero_trust.continuous_verification import (
    ContinuousVerifier,
    SessionManagerVerifier,
)
from security.zero_trust.permission_manager import (
    PermissionDenied as PermDenied,
)
from security.zero_trust.permission_manager import (
    PermissionManager,
)
from security.zero_trust.policy import Effect, PolicyBundle, PolicyRule
from security.zero_trust.policy_engine import (
    AuthorizationRequest,
    Outcome,
    PolicyEngine,
    PolicyUnavailable,
    ResourceRef,
)

pytestmark = [pytest.mark.security, pytest.mark.authorization]


def PERM_ADMIN() -> Actor:
    return Actor(
        subject_ref=uuid4(),
        organization_id=ORG,
        principal_kind="human",
        scopes=frozenset({"permissions.manage", "permissions.approve"}),
    )


def _grant_draft(subject, permission="resources.read", **kw):
    return GrantDraft(subject_ref=subject, permission=permission, **kw)


def _authz_request(org=ORG, subject=None, action="inference.generate"):
    subject = subject or uuid4()
    return AuthorizationRequest(
        organization_id=org,
        subject_ref=subject,
        agent_ref=subject,
        principal_kind="agent",
        action=action,
        resource=ResourceRef(type="model", id="m-1", owner_ref=subject, organization_id=org),
    )


async def _active_policy(engine, org=ORG, rules=None):
    rules = (
        rules
        if rules is not None
        else [PolicyRule(id="allow", effect=Effect.ALLOW, actions=("*",))]
    )
    bundle = PolicyBundle(version="1.0.0", organization_id=org, status="active", rules=tuple(rules))
    await engine.store.put_candidate(bundle)
    await engine.store.activate(org, "1.0.0", bundle)
    return bundle


# ---------------------------------------------------------------------------
# INV-1: Unknown identities cannot access protected resources.
# ---------------------------------------------------------------------------


class TestUnknownIdentityDenied:
    async def test_unregistered_agent_cannot_authenticate(self, verifier, rsa_private):
        ghost = uuid4()
        token = mint_token(rsa_private, typ="agent", sub=ghost, org=ORG, agent_ref=ghost)
        with pytest.raises(AgentStateRejected):
            await verifier.verify(token)

    async def test_unknown_subject_has_no_permission_grants(self):
        pm = PermissionManager()
        decision = await pm.check(ORG, uuid4(), "resources.read")
        assert not decision.permitted

    async def test_unknown_agent_ref_fails_registry_lookup(self, registry):
        assert await registry.get(ORG, uuid4()) is None
        with pytest.raises(AgentNotFound):
            await registry.require(ORG, uuid4())


# ---------------------------------------------------------------------------
# INV-2: Expired sessions cannot authorize protected actions.
# ---------------------------------------------------------------------------


class TestExpiredSessionDenied:
    async def test_expired_session_token_rejected(self):
        from security.identity.authentication import PrincipalKind, VerifiedPrincipal

        mgr = SessionManager(default_ttl=timedelta(seconds=30))
        principal = VerifiedPrincipal(
            subject_ref=uuid4(),
            organization_id=ORG,
            agent_ref=uuid4(),
            principal_kind=PrincipalKind.AGENT,
        )
        token, record = await mgr.open(principal)
        stale = record.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
        await mgr.store.update(stale)
        with pytest.raises(SessionExpired):
            await mgr.validate(token)

    async def test_expired_session_blocks_continuous_verification(self):
        """Even with a live grant, an expired session denies access."""
        pm = PermissionManager()
        subject = uuid4()
        await pm.request_grant(PERM_ADMIN(), _grant_draft(subject))
        sm = SessionManager()
        from security.identity.authentication import PrincipalKind, VerifiedPrincipal

        principal = VerifiedPrincipal(
            subject_ref=subject,
            organization_id=ORG,
            agent_ref=subject,
            principal_kind=PrincipalKind.AGENT,
        )
        _, record = await sm.open(principal)
        stale = record.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
        await sm.store.update(stale)
        verifier = ContinuousVerifier(pm.controller, session_verifier=SessionManagerVerifier(sm))
        result = await verifier.verify(ORG, subject, "resources.read", session_id=record.session_id)
        assert not result.permitted
        assert result.reason == "session_invalid"


# ---------------------------------------------------------------------------
# INV-3: Agents cannot grant themselves privileges.
# ---------------------------------------------------------------------------


class TestNoSelfPrivilege:
    async def test_agent_cannot_register_agents(self, registry):
        agent = Actor(principal_kind="agent")
        from security.identity.agent_registry import AgentDraft

        draft = AgentDraft(
            organization_id=ORG,
            owner_ref=agent.subject_ref,
            owner_kind="human",
            display_name="self",
        )
        with pytest.raises(PermissionDenied):
            await registry.register(agent, draft)

    async def test_agent_cannot_manage_permissions(self):
        pm = PermissionManager()
        agent = Actor(
            principal_kind="agent", scopes=frozenset({"permissions.manage", "permissions.approve"})
        )
        with pytest.raises(PermDenied):
            await pm.request_grant(agent, _grant_draft(uuid4()))

    async def test_agent_cannot_declare_privileged_capabilities(self, registry, human):
        from security.identity.agent_registry import AgentDraft

        for cap in ("admin.x", "identity.y", "policy.z", "agents.w"):
            draft = AgentDraft(
                organization_id=ORG,
                owner_ref=human.subject_ref,
                owner_kind="human",
                display_name="c",
                declared_capabilities=frozenset({cap}),
            )
            with pytest.raises(InvalidDeclaration):
                await registry.register(human, draft)

    async def test_agent_cannot_decide_approvals(self):
        engine = ApprovalEngine()
        requester = Actor(
            subject_ref=uuid4(),
            organization_id=ORG,
            principal_kind="agent",
            scopes=frozenset({"approvals.request"}),
        )
        approval = await engine.create(
            requester,
            action="a.b",
            resource_type="t",
            resource_id="r",
            request_hash="sha256:" + "00" * 32,
        )
        agent_reviewer = Actor(principal_kind="agent", scopes=frozenset({"approvals.review"}))
        from security.human_approval.approval_engine import ApprovalDenied

        with pytest.raises(ApprovalDenied):
            await engine.decide(agent_reviewer, ORG, approval.approval_id, approve=True)


# ---------------------------------------------------------------------------
# INV-4: Revoked permissions are no longer accepted.
# ---------------------------------------------------------------------------


class TestRevokedPermissionsRejected:
    async def test_revoked_grant_denies_despite_warm_cache(self):
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        grant = await PermissionManager(store=store).request_grant(
            PERM_ADMIN(), _grant_draft(subject)
        )
        assert (await controller.check(ORG, subject, "resources.read")).permitted
        await PermissionManager(store=store).revoke_grant(PERM_ADMIN(), ORG, grant.grant_id)
        decision = await controller.check(ORG, subject, "resources.read")
        assert not decision.permitted

    async def test_revoked_credential_cannot_authenticate(
        self, verifier, registry, human, rsa_private
    ):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1", "sha256:" + "ab" * 32)
        await registry.revoke_credential(human, agent.agent_ref, "qa-k1")
        token = mint_token(
            rsa_private,
            typ="agent",
            sub=agent.agent_ref,
            org=agent.organization_id,
            agent_ref=agent.agent_ref,
        )
        with pytest.raises(CredentialRevoked):
            await verifier.verify(token)

    async def test_revoked_agent_cannot_authenticate(self, verifier, registry, human, rsa_private):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1", "sha256:" + "ab" * 32)
        await registry.revoke(human, agent.agent_ref)
        token = mint_token(
            rsa_private,
            typ="agent",
            sub=agent.agent_ref,
            org=agent.organization_id,
            agent_ref=agent.agent_ref,
        )
        with pytest.raises(AgentStateRejected):
            await verifier.verify(token)


# ---------------------------------------------------------------------------
# INV-5: Pending approvals cannot authorize protected actions.
# ---------------------------------------------------------------------------


class TestPendingApprovalCannotAuthorize:
    async def test_pending_grant_does_not_authorize(self):
        pm = PermissionManager()
        subject = uuid4()
        grant = await pm.request_grant(PERM_ADMIN(), _grant_draft(subject, "permissions.manage"))
        assert grant.status is GrantStatus.PENDING_APPROVAL
        assert not (await pm.check(ORG, subject, "permissions.manage")).permitted

    async def test_pending_approval_cannot_be_consumed(self):
        engine = ApprovalEngine()
        requester = Actor(
            subject_ref=uuid4(),
            organization_id=ORG,
            principal_kind="agent",
            scopes=frozenset({"approvals.request"}),
        )
        approval = await engine.create(
            requester,
            action="a.b",
            resource_type="t",
            resource_id="r",
            request_hash="sha256:" + "00" * 32,
        )
        from security.human_approval.approval_engine import InvalidTransition

        with pytest.raises(InvalidTransition):
            await engine.consume(
                ORG,
                approval.approval_id,
                action="a.b",
                resource_type="t",
                resource_id="r",
                request_hash="sha256:" + "00" * 32,
            )


# ---------------------------------------------------------------------------
# INV-6: Agents cannot approve their own restricted requests.
# ---------------------------------------------------------------------------


class TestNoSelfApproval:
    async def test_requester_cannot_decide_own_approval(self):
        engine = ApprovalEngine()
        dual = Actor(
            principal_kind="human", scopes=frozenset({"approvals.request", "approvals.review"})
        )
        approval = await engine.create(
            dual,
            action="a.b",
            resource_type="t",
            resource_id="r",
            request_hash="sha256:" + "11" * 32,
        )
        from security.human_approval.approval_engine import ApprovalDenied

        with pytest.raises(ApprovalDenied):
            await engine.decide(dual, ORG, approval.approval_id, approve=True)

    async def test_proposer_cannot_approve_own_policy(self):
        engine = PolicyEngine()
        dual = Actor(scopes=frozenset({"policy.propose", "policy.approve"}))
        bundle = PolicyBundle(version="1.0.0", organization_id=ORG, status="draft")
        await engine.propose(dual, bundle)
        from security.zero_trust.policy_engine import PolicyPermissionDenied

        with pytest.raises(PolicyPermissionDenied):
            await engine.approve(dual, ORG, "1.0.0")

    async def test_requester_cannot_approve_own_privileged_grant(self):
        pm = PermissionManager()
        dual = PERM_ADMIN()
        grant = await pm.request_grant(dual, _grant_draft(uuid4(), "agents.manage"))
        with pytest.raises(PermDenied):
            await pm.approve_grant(dual, ORG, grant.grant_id)


# ---------------------------------------------------------------------------
# INV-7: Risk scores cannot override explicit authorization denial;
#        trust scores cannot independently grant access.
# ---------------------------------------------------------------------------


class TestRiskAndTrustCannotAuthorize:
    async def test_critical_risk_cannot_override_deny(self):
        engine = PolicyEngine()
        await _active_policy(
            engine, rules=[PolicyRule(id="deny", effect=Effect.DENY, actions=("*",))]
        )
        from security.zero_trust.policy_engine import RiskContext

        decision = await engine.evaluate(
            _authz_request().model_copy(update={"risk": RiskContext(score=1.0, band="CRITICAL")})
        )
        assert decision.outcome is Outcome.DENY

    async def test_trust_verified_cannot_create_access(self):
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        scorer = TrustScorer()
        assessment = await scorer.score(
            ORG,
            subject,
            TrustSignals(
                agent_state=_AS.ACTIVE,
                principal_kind=PrincipalKind.AGENT,
                identity_verified=True,
                session_valid=True,
                policy_compliance_rate=1.0,
                authorized_activity_count_30d=1000,
                signal_age_seconds=0,
                service_available=True,
            ),
        )
        assert assessment.classification is TrustClass.VERIFIED
        assert not (await controller.check(ORG, subject, "resources.read")).permitted


# ---------------------------------------------------------------------------
# INV-8: Organizations cannot access each other's protected resources.
# ---------------------------------------------------------------------------


class TestOrgIsolation:
    async def test_cross_org_policy_lookup_fails(self):
        engine = PolicyEngine()
        await _active_policy(engine, org=ORG)
        with pytest.raises(PolicyUnavailable):
            await engine.evaluate(_authz_request(org=ORG_B))

    async def test_cross_org_permission_check_finds_nothing(self):
        pm = PermissionManager()
        subject = uuid4()
        await pm.request_grant(PERM_ADMIN(), _grant_draft(subject))
        # Same subject_ref string, different org -> no grant.
        assert not (await pm.check(ORG_B, subject, "resources.read")).permitted

    async def test_cross_org_resource_denied_by_policy(self):
        engine = PolicyEngine()
        await _active_policy(
            engine, rules=[PolicyRule(id="allow", effect=Effect.ALLOW, actions=("*",))]
        )
        req = _authz_request(org=ORG).model_copy(
            update={
                "resource": ResourceRef(
                    type="model", id="m-1", owner_ref=uuid4(), organization_id=ORG_B
                )
            }
        )
        decision = await engine.evaluate(req)
        assert decision.outcome is Outcome.DENY
        assert "cross_tenant_resource" in decision.reason_codes

    async def test_cross_org_session_record_invisible(self):
        from security.identity.authentication import PrincipalKind, VerifiedPrincipal

        mgr = SessionManager()
        principal = VerifiedPrincipal(
            subject_ref=uuid4(),
            organization_id=ORG,
            agent_ref=uuid4(),
            principal_kind=PrincipalKind.AGENT,
        )
        _, record = await mgr.open(principal)
        assert await mgr.get(ORG_B, record.session_id) is None


# ---------------------------------------------------------------------------
# INV-9: Unavailable authorization services fail safely.
# ---------------------------------------------------------------------------


class TestUnavailableFailsSafe:
    async def test_no_active_policy_is_unavailable_never_allow(self):
        engine = PolicyEngine()
        with pytest.raises(PolicyUnavailable):
            await engine.evaluate(_authz_request())

    async def test_evaluation_exception_returns_unavailable(self):
        engine = PolicyEngine()
        await _active_policy(engine)

        class Exploding:
            def evaluate(self, request, bundle):
                raise RuntimeError("boom")

        engine._evaluator = Exploding()
        decision = await engine.evaluate(_authz_request())
        assert decision.outcome is Outcome.UNAVAILABLE

    async def test_missing_authorizer_denies_mcp_invocation(self):
        from security.mcp_gateway.gateway import (
            InvocationOutcome,
            InvocationRequest,
            McpGateway,
            MockToolExecutor,
        )
        from security.mcp_gateway.tool_registry import ToolRegistry
        from security.mcp_gateway.tool_validator import ToolValidator

        class FakeIdentity:
            async def verify(self, credential):
                from security.identity.authentication import (
                    PrincipalKind,
                    VerifiedPrincipal,
                )

                return VerifiedPrincipal(
                    subject_ref=uuid4(),
                    organization_id=ORG,
                    agent_ref=uuid4(),
                    principal_kind=PrincipalKind.AGENT,
                )

        registry = ToolRegistry()
        actor = Actor(
            subject_ref=uuid4(),
            organization_id=ORG,
            principal_kind="human",
            scopes=frozenset({"mcp.register", "mcp.admin"}),
        )
        tool = await registry.register(actor, name="echo", version="1.0.0")
        await registry.activate(actor, tool.tool_ref)
        gw = McpGateway(
            registry=registry,
            authorizer=None,
            validator=ToolValidator(),
            executor=MockToolExecutor(),
            identity=FakeIdentity(),
        )
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "authorization_unavailable" in result.reason_codes

    async def test_session_verifier_outage_fails_closed(self):
        class Exploding:
            async def session_valid(self, org, sid):
                raise RuntimeError("down")

        pm = PermissionManager()
        subject = uuid4()
        await pm.request_grant(PERM_ADMIN(), _grant_draft(subject))
        verifier = ContinuousVerifier(pm.controller, session_verifier=Exploding())
        result = await verifier.verify(ORG, subject, "resources.read", session_id=uuid4())
        assert not result.permitted
        assert result.reason == "session_invalid"
