"""Security boundary tests.

INT-08 identity <-> authorization: a registered AgentRecord's agent_ref is
the subject AccessController evaluates; org isolation holds across the seam.
INT-09 authorization <-> human approval: an AccessController denial is the
signal that creates an ApprovalRequest; decide/consume binding semantics are
verified against the same org/subject.
INT-10 authorization <-> MCP gateway: ToolAuthorizer consults the same
AccessController, so a grant in the permission store is the only thing that
moves a tool invocation from DENY/REQUIRE_APPROVAL to ALLOW.

MOCK-FREE within security/: all components are the real in-memory services
owned by Devin. Cross-service wiring remains Phase 8.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from security.human_approval.approval_engine import (
    ApprovalDenied,
    ApprovalEngine,
    ApprovalStatus,
    InMemoryApprovalStore,
    InvalidTransition,
)
from security.identity.agent_registry import (
    SCOPE_LIFECYCLE,
    SCOPE_REGISTER,
    SCOPE_SUSPEND,
    AgentDraft,
    AgentRegistry,
    InMemoryIdentityStore,
)
from security.mcp_gateway.authorization import McpDecision, ToolAuthorizer
from security.mcp_gateway.tool_registry import (
    InMemoryToolStore,
    RiskClass,
    ToolRegistry,
)
from security.zero_trust.access_control import (
    AccessController,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
)

pytestmark = [pytest.mark.integration]


def _actor(org: UUID, kind: str = "human", scopes: frozenset = frozenset(),
           subject: UUID | None = None):
    return SimpleNamespace(
        subject_ref=subject or uuid4(), organization_id=org,
        principal_kind=kind, scopes=scopes,
        agent_ref=None if kind != "agent" else uuid4())


def _grant(org: UUID, subject: UUID, permission: str,
           resource_type: str | None = None, resource_id: str | None = None) -> PermissionGrant:
    return PermissionGrant(
        grant_id=uuid4(), organization_id=org, subject_ref=subject,
        permission=permission, status=GrantStatus.ACTIVE,
        resource_type=resource_type, resource_id=resource_id,
        granted_by=uuid4(), approved_by=uuid4(),
        created_at=datetime.now(UTC))


async def _seed(controller: AccessController, org: UUID, subject: UUID,
                permission: str, **kw) -> None:
    await controller.store.put_grant(_grant(org, subject, permission, **kw))


class TestIdentityAuthorizationBoundary:
    """INT-08: identity registry <-> access control."""

    async def test_registered_agent_is_authorization_subject(self):
        org = uuid4()
        registry = AgentRegistry(InMemoryIdentityStore())
        admin = _actor(org, scopes=frozenset({SCOPE_REGISTER, SCOPE_LIFECYCLE}))
        record = await registry.register(admin, AgentDraft(
            organization_id=org, owner_ref=admin.subject_ref,
            owner_kind="human", display_name="qa-agent"))
        await registry.activate(admin, record.agent_ref)

        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, record.agent_ref, "resources.read")

        decision = await controller.check(org, record.agent_ref, "resources.read")
        assert decision.permitted

    async def test_unregistered_subject_denied(self):
        org = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, uuid4(), "resources.read")  # grant to a different subject
        decision = await controller.check(org, uuid4(), "resources.read")
        assert not decision.permitted

    async def test_cross_org_isolation_at_identity_authz_seam(self):
        org_a, org_b = uuid4(), uuid4()
        registry = AgentRegistry(InMemoryIdentityStore())
        admin = _actor(org_a, scopes=frozenset({SCOPE_REGISTER, SCOPE_LIFECYCLE}))
        record = await registry.register(admin, AgentDraft(
            organization_id=org_a, owner_ref=admin.subject_ref,
            owner_kind="human", display_name="qa-agent-a"))
        await registry.activate(admin, record.agent_ref)

        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org_a, record.agent_ref, "resources.read")

        # Same agent_ref evaluated under another org must not inherit grants.
        assert not (await controller.check(
            org_b, record.agent_ref, "resources.read")).permitted

    async def test_suspended_agent_retains_no_implicit_access(self):
        """Lifecycle state is identity-domain; authz has no bypass for it —
        a suspended agent with a live grant is still grant-bound (documented
        boundary: revocation of access is a grant operation, not implicit)."""
        org = uuid4()
        registry = AgentRegistry(InMemoryIdentityStore())
        admin = _actor(org, scopes=frozenset({SCOPE_REGISTER, SCOPE_LIFECYCLE, SCOPE_SUSPEND}))
        record = await registry.register(admin, AgentDraft(
            organization_id=org, owner_ref=admin.subject_ref,
            owner_kind="human", display_name="qa-agent"))
        await registry.activate(admin, record.agent_ref)
        await registry.suspend(admin, record.agent_ref, reason="qa")

        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, record.agent_ref, "resources.read")
        # Authz layer alone still permits — identity state must be checked by
        # the caller/gateway. This pins the seam explicitly.
        assert (await controller.check(
            org, record.agent_ref, "resources.read")).permitted


class TestAuthorizationApprovalBoundary:
    """INT-09: access denial -> human approval -> single-use consume."""

    async def test_denied_action_creates_bound_approval(self):
        org = uuid4()
        requester = _actor(org, kind="agent", scopes=frozenset({"approvals.request"}))
        reviewer = _actor(org, scopes=frozenset({"approvals.review"}))
        engine = ApprovalEngine(InMemoryApprovalStore())

        request_hash = "a" * 64
        approval = await engine.create(
            requester, action="tools.invoke", resource_type="mcp_tool",
            resource_id="deploy.prod", request_hash=request_hash,
            reason="qa boundary")
        assert approval.status is ApprovalStatus.PENDING

        decided = await engine.decide(reviewer, org, approval.approval_id,
                                      approve=True, reason="ok")
        assert decided.status is ApprovalStatus.APPROVED

        consumed = await engine.consume(
            org, approval.approval_id, action="tools.invoke",
            resource_type="mcp_tool", resource_id="deploy.prod",
            request_hash=request_hash)
        assert consumed.status is ApprovalStatus.CONSUMED

    async def test_consume_rejects_binding_mismatch(self):
        org = uuid4()
        requester = _actor(org, kind="agent", scopes=frozenset({"approvals.request"}))
        reviewer = _actor(org, scopes=frozenset({"approvals.review"}))
        engine = ApprovalEngine(InMemoryApprovalStore())
        approval = await engine.create(
            requester, action="a", resource_type="t", resource_id="r1",
            request_hash="b" * 64)
        await engine.decide(reviewer, org, approval.approval_id, approve=True)

        with pytest.raises(ApprovalDenied, match="binding_mismatch"):
            await engine.consume(org, approval.approval_id, action="a",
                                 resource_type="t", resource_id="r2",
                                 request_hash="b" * 64)

    async def test_consume_is_single_use(self):
        org = uuid4()
        requester = _actor(org, kind="agent", scopes=frozenset({"approvals.request"}))
        reviewer = _actor(org, scopes=frozenset({"approvals.review"}))
        engine = ApprovalEngine(InMemoryApprovalStore())
        approval = await engine.create(
            requester, action="a", resource_type="t", resource_id="r",
            request_hash="c" * 64)
        await engine.decide(reviewer, org, approval.approval_id, approve=True)
        kw = {"action": "a", "resource_type": "t", "resource_id": "r",
              "request_hash": "c" * 64}
        await engine.consume(org, approval.approval_id, **kw)
        with pytest.raises(InvalidTransition):
            await engine.consume(org, approval.approval_id, **kw)

    async def test_requester_cannot_self_decide(self):
        org = uuid4()
        requester = _actor(org, kind="agent",
                           scopes=frozenset({"approvals.request", "approvals.review"}))
        engine = ApprovalEngine(InMemoryApprovalStore())
        approval = await engine.create(
            requester, action="a", resource_type="t", resource_id="r",
            request_hash="d" * 64)
        with pytest.raises(ApprovalDenied):
            await engine.decide(requester, org, approval.approval_id, approve=True)

    async def test_approval_does_not_create_permission_grant(self):
        """Approval and authorization are separate authorities: an APPROVED
        approval must not appear as an AccessController grant."""
        org = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        subject = uuid4()
        engine = ApprovalEngine(InMemoryApprovalStore())
        requester = _actor(org, kind="agent",
                           scopes=frozenset({"approvals.request"}),
                           subject=subject)
        reviewer = _actor(org, scopes=frozenset({"approvals.review"}))
        approval = await engine.create(
            requester, action="resources.read", resource_type="resource",
            resource_id="x", request_hash="e" * 64)
        await engine.decide(reviewer, org, approval.approval_id, approve=True)

        assert not (await controller.check(
            org, subject, "resources.read")).permitted
        assert await controller.store.grants_for(org, subject) == []


class TestAuthorizationMcpBoundary:
    """INT-10: MCP ToolAuthorizer <-> AccessController."""

    async def _tool(self, org: UUID, name: str = "qa.tool",
                    risk: RiskClass = RiskClass.LOW,
                    requires_approval: bool = False):
        registry = ToolRegistry(InMemoryToolStore())
        admin = _actor(org, scopes=frozenset({"mcp.register", "mcp.admin"}))
        tool = await registry.register(
            admin, name=name, version="1.0.0", risk_class=risk,
            requires_approval=requires_approval)
        return await registry.activate(admin, tool.tool_ref)

    async def test_grant_allows_low_risk_tool(self):
        org = uuid4()
        agent = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, agent, "tools.invoke")
        tool = await self._tool(org)

        result = await ToolAuthorizer(controller).authorize(
            organization_id=org, agent_ref=agent, tool=tool)
        assert result.decision is McpDecision.ALLOW

    async def test_no_grant_denies_with_reason(self):
        org = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        tool = await self._tool(org)
        result = await ToolAuthorizer(controller).authorize(
            organization_id=org, agent_ref=uuid4(), tool=tool)
        assert result.decision is McpDecision.DENY
        assert "no_tool_permission" in result.reason_codes

    async def test_high_risk_requires_approval_even_with_grant(self):
        org = uuid4()
        agent = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, agent, "tools.invoke")
        tool = await self._tool(org, name="qa.risky",
                                risk=RiskClass.HIGH)
        result = await ToolAuthorizer(controller).authorize(
            organization_id=org, agent_ref=agent, tool=tool)
        assert result.decision is McpDecision.REQUIRE_APPROVAL

    async def test_cross_org_tool_denied_before_permission_check(self):
        org, other = uuid4(), uuid4()
        agent = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, agent, "tools.invoke")
        tool = await self._tool(org)
        result = await ToolAuthorizer(controller).authorize(
            organization_id=other, agent_ref=agent, tool=tool)
        assert result.decision is McpDecision.DENY
        assert "cross_tenant_tool" in result.reason_codes

    async def test_inactive_tool_denied(self):
        org = uuid4()
        agent = uuid4()
        controller = AccessController(InMemoryPermissionStore())
        await _seed(controller, org, agent, "tools.invoke")
        registry = ToolRegistry(InMemoryToolStore())
        admin = _actor(org, scopes=frozenset({"mcp.register", "mcp.admin"}))
        tool = await registry.register(admin, name="qa.draft", version="1.0.0")
        # stays REGISTERED, never activated
        result = await ToolAuthorizer(controller).authorize(
            organization_id=org, agent_ref=agent, tool=tool)
        assert result.decision is McpDecision.DENY

    async def test_grant_revocation_flips_decision(self):
        """Data-consistency check: permission store is the single source —
        deleting the grant must deny on next check (cache-busted via version)."""
        org = uuid4()
        agent = uuid4()
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        grant = _grant(org, agent, "tools.invoke")
        await store.put_grant(grant)
        tool = await self._tool(org, name="qa.revoke")
        authorizer = ToolAuthorizer(controller)

        assert (await authorizer.authorize(
            organization_id=org, agent_ref=agent, tool=tool)
        ).decision is McpDecision.ALLOW

        # Replace grant with a revoked status -> next check denies.
        await store.put_grant(grant.model_copy(
            update={"status": GrantStatus.REVOKED}))
        assert (await authorizer.authorize(
            organization_id=org, agent_ref=agent, tool=tool)
        ).decision is McpDecision.DENY
