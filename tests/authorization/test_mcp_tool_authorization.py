"""Phase 2 MCP gateway QA: tool authorization, invocation pipeline,
fail-closed dependency handling and audit records.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from conftest import ORG, ORG_B, Actor

from security.identity.authentication import (
    PrincipalKind,
    VerifiedPrincipal,
)
from security.mcp_gateway.authorization import (
    McpDecision,
    ToolAuthorizer,
)
from security.mcp_gateway.gateway import (
    InvocationOutcome,
    InvocationRequest,
    McpGateway,
    MockToolExecutor,
    ToolRegistryError,
)
from security.mcp_gateway.tool_registry import (
    RiskClass,
    ToolRegistry,
    ToolStatus,
)
from security.mcp_gateway.tool_validator import ToolValidator
from security.zero_trust.access_control import (
    AccessController,
    GrantDraft,
    InMemoryPermissionStore,
)
from security.zero_trust.permission_manager import PermissionManager

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


class FakeIdentity:
    """IdentityPort double returning a fixed verified principal."""

    def __init__(self, principal=None, *, fail=False):
        self._principal = principal
        self._fail = fail

    async def verify(self, credential: str):
        if self._fail:
            raise RuntimeError("bad credential")
        return self._principal


def _principal(agent_ref=None, org=ORG):
    return VerifiedPrincipal(
        subject_ref=agent_ref or uuid4(), organization_id=org,
        agent_ref=agent_ref, principal_kind=PrincipalKind.AGENT,
        credential_ref="qa-k1")


async def _registered_tool(registry, actor, *, name="echo", risk=RiskClass.LOW,
                           requires_approval=False, org=ORG):
    tool = await registry.register(
        actor, name=name, version="1.0.0", risk_class=risk,
        requires_approval=requires_approval)
    return await registry.activate(actor, tool.tool_ref)


def _tool_actor(org=ORG):
    return Actor(subject_ref=uuid4(), organization_id=org,
                 principal_kind="human",
                 scopes=frozenset({"mcp.register", "mcp.admin"}))


async def _grant_tools_permission(pm, subject, org=ORG):
    await pm.request_grant(
        Actor(subject_ref=uuid4(), organization_id=org,
              principal_kind="human",
              scopes=frozenset({"permissions.manage"})),
        GrantDraft(subject_ref=subject, permission="tools.invoke",
                   resource_type="mcp_tool", resource_id="*",
                   action="invoke"))


# ---------------------------------------------------------------------------
# ToolAuthorizer
# ---------------------------------------------------------------------------

class TestToolAuthorizer:
    async def test_cross_tenant_tool_denied(self):
        controller = AccessController(InMemoryPermissionStore())
        authorizer = ToolAuthorizer(controller)
        foreign_tool = (await ToolRegistry().register(
            _tool_actor(org=ORG_B), name="echo", version="1.0.0"))
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=uuid4(), tool=foreign_tool)
        assert decision.decision is McpDecision.DENY
        assert "cross_tenant_tool" in decision.reason_codes

    async def test_non_active_tool_denied(self):
        registry = ToolRegistry()
        tool = await registry.register(_tool_actor(), name="echo",
                                       version="1.0.0")
        # REGISTERED, not ACTIVE.
        controller = AccessController(InMemoryPermissionStore())
        authorizer = ToolAuthorizer(controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=uuid4(), tool=tool)
        assert decision.decision is McpDecision.DENY
        assert "tool_registered" in decision.reason_codes

    async def test_no_permission_denied(self):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor())
        controller = AccessController(InMemoryPermissionStore())
        authorizer = ToolAuthorizer(controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=uuid4(), tool=tool)
        assert decision.decision is McpDecision.DENY
        assert "no_tool_permission" in decision.reason_codes

    async def test_low_risk_tool_allowed_with_grant(self):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor())
        pm = PermissionManager()
        agent = uuid4()
        await _grant_tools_permission(pm, agent)
        authorizer = ToolAuthorizer(pm.controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=agent, tool=tool)
        assert decision.decision is McpDecision.ALLOW
        assert "authorized" in decision.reason_codes

    @pytest.mark.parametrize("risk", [RiskClass.HIGH, RiskClass.CRITICAL])
    async def test_high_risk_requires_approval(self, risk):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor(), risk=risk)
        pm = PermissionManager()
        agent = uuid4()
        await _grant_tools_permission(pm, agent)
        authorizer = ToolAuthorizer(pm.controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=agent, tool=tool)
        assert decision.decision is McpDecision.REQUIRE_APPROVAL
        assert "sensitive_tool" in decision.reason_codes

    async def test_requires_approval_flag_forces_approval(self):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor(),
                                      requires_approval=True)
        pm = PermissionManager()
        agent = uuid4()
        await _grant_tools_permission(pm, agent)
        authorizer = ToolAuthorizer(pm.controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=agent, tool=tool)
        assert decision.decision is McpDecision.REQUIRE_APPROVAL

    async def test_grant_scoped_to_other_tool_denies(self):
        registry = ToolRegistry()
        tool_a = await _registered_tool(registry, _tool_actor(), name="echo")
        tool_b = await _registered_tool(registry, _tool_actor(), name="add")
        pm = PermissionManager()
        agent = uuid4()
        await pm.request_grant(
            Actor(subject_ref=uuid4(), organization_id=ORG,
                  principal_kind="human",
                  scopes=frozenset({"permissions.manage"})),
            GrantDraft(subject_ref=agent, permission="tools.invoke",
                       resource_type="mcp_tool", resource_id="echo",
                       action="invoke"))
        authorizer = ToolAuthorizer(pm.controller)
        assert (await authorizer.authorize(
            organization_id=ORG, agent_ref=agent, tool=tool_a)
        ).decision is McpDecision.ALLOW
        assert (await authorizer.authorize(
            organization_id=ORG, agent_ref=agent, tool=tool_b)
        ).decision is McpDecision.DENY


# ---------------------------------------------------------------------------
# McpGateway.invoke pipeline
# ---------------------------------------------------------------------------

class TestInvokePipeline:
    async def _gateway(self, *, with_grant=True, risk=RiskClass.LOW,
                       approval=None, executor=None, identity=None):
        registry = ToolRegistry()
        actor = _tool_actor()
        tool = await _registered_tool(registry, actor, name="echo",
                                      risk=risk)
        pm = PermissionManager()
        agent_ref = uuid4()
        if with_grant:
            await _grant_tools_permission(pm, agent_ref)
        authorizer = ToolAuthorizer(pm.controller)
        principal = _principal(agent_ref=agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=authorizer,
            validator=ToolValidator(),
            executor=executor if executor is not None else MockToolExecutor(),
            identity=identity if identity is not None else FakeIdentity(principal),
            approval=approval)
        return gw, tool, agent_ref

    async def test_happy_path_executes_and_audits(self):
        gw, tool, agent_ref = await self._gateway()
        result = await gw.invoke("cred", InvocationRequest(
            tool_ref=tool.tool_ref, arguments={"text": "hi"}))
        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.result == {"echo": "hi"}
        history = await gw.history(ORG, agent_ref)
        assert len(history) == 1
        assert history[0].outcome is InvocationOutcome.COMPLETED
        # Arguments are hashed, never stored raw.
        assert "hi" not in history[0].arguments_sha256

    async def test_no_identity_port_denies(self):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor())
        gw = McpGateway(registry=registry, identity=None)
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "identity_unavailable" in result.reason_codes

    async def test_authentication_failure_denies(self):
        gw, tool, _ = await self._gateway(identity=FakeIdentity(fail=True))
        result = await gw.invoke("bad", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "unauthenticated" in result.reason_codes

    async def test_service_principal_without_agent_denied(self):
        svc = VerifiedPrincipal(
            subject_ref=uuid4(), organization_id=ORG, agent_ref=None,
            principal_kind=PrincipalKind.SERVICE)
        gw, tool, _ = await self._gateway(identity=FakeIdentity(svc))
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        # agent_ref falls back to subject_ref for services -> proceeds to
        # tool lookup; denial comes later (no grant). Either way not COMPLETED.
        assert result.outcome is not InvocationOutcome.COMPLETED

    async def test_unknown_tool_denied(self):
        gw, _, _ = await self._gateway()
        result = await gw.invoke("cred", InvocationRequest(tool_ref=uuid4()))
        assert result.outcome is InvocationOutcome.DENIED
        assert "tool_not_found" in result.reason_codes

    async def test_inactive_tool_denied(self):
        registry = ToolRegistry()
        tool = await registry.register(_tool_actor(), name="echo",
                                       version="1.0.0")  # stays REGISTERED
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry,
            authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=MockToolExecutor(),
            identity=FakeIdentity(_principal(agent_ref)))
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "tool_registered" in result.reason_codes

    async def test_no_grant_denied_before_execution(self):
        gw, tool, _ = await self._gateway(with_grant=False)
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "no_tool_permission" in result.reason_codes

    async def test_schema_violation_denied(self):
        registry = ToolRegistry()
        tool = await registry.register(
            _tool_actor(), name="echo", version="1.0.0",
            input_schema={"type": "object",
                          "properties": {"text": {"type": "string"}},
                          "required": ["text"],
                          "additionalProperties": False})
        await registry.activate(_tool_actor(), tool.tool_ref)
        # Re-fetch with same actor scopes is fine; use fresh actor for activate.
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=MockToolExecutor(),
            identity=FakeIdentity(_principal(agent_ref)))
        result = await gw.invoke("cred", InvocationRequest(
            tool_ref=tool.tool_ref, arguments={"text": 123}))
        assert result.outcome is InvocationOutcome.DENIED
        assert any(c.startswith("invalid_arguments") for c in result.reason_codes)

    async def test_rate_limit_denies(self):
        registry = ToolRegistry()
        tool = await registry.register(
            _tool_actor(), name="echo", version="1.0.0",
            rate_limit_per_minute=1)
        await registry.activate(_tool_actor(), tool.tool_ref)
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=MockToolExecutor(),
            identity=FakeIdentity(_principal(agent_ref)))
        req = InvocationRequest(tool_ref=tool.tool_ref,
                                arguments={"text": "x"})
        first = await gw.invoke("cred", req)
        second = await gw.invoke("cred", req)
        assert first.outcome is InvocationOutcome.COMPLETED
        assert second.outcome is InvocationOutcome.DENIED
        assert "tool_rate_limited" in second.reason_codes

    async def test_approval_required_path_without_port(self):
        gw, tool, _ = await self._gateway(risk=RiskClass.HIGH, approval=None)
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.APPROVAL_REQUIRED
        assert "approval_required" in result.reason_codes
        assert result.approval_ref is None

    async def test_approval_port_failure_fails_closed(self):
        class BadApproval:
            async def request(self, **kw):
                raise RuntimeError("approval service down")

        gw, tool, _ = await self._gateway(risk=RiskClass.HIGH,
                                          approval=BadApproval())
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "approval_unavailable" in result.reason_codes

    async def test_approval_port_returns_ref(self):
        approval_id = uuid4()

        class GoodApproval:
            async def request(self, **kw):
                return approval_id

        gw, tool, _ = await self._gateway(risk=RiskClass.HIGH,
                                          approval=GoodApproval())
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.APPROVAL_REQUIRED
        assert result.approval_ref == approval_id

    async def test_missing_authorizer_denies(self):
        registry = ToolRegistry()
        tool = await _registered_tool(registry, _tool_actor())
        gw = McpGateway(
            registry=registry, authorizer=None,
            validator=ToolValidator(), executor=MockToolExecutor(),
            identity=FakeIdentity(_principal(uuid4())))
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "authorization_unavailable" in result.reason_codes

    async def test_missing_executor_denies(self):
        gw, tool, _ = await self._gateway(executor=None)
        # executor=None in _gateway means MockToolExecutor; build manually.
        registry = ToolRegistry()
        actor = _tool_actor()
        tool = await _registered_tool(registry, actor)
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=None,
            identity=FakeIdentity(_principal(agent_ref)))
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "executor_unavailable" in result.reason_codes

    async def test_executor_failure_contained(self):
        class ExplodingExecutor:
            async def execute(self, tool, arguments, *, timeout_seconds):
                raise RuntimeError("boom")

        gw, tool, _ = await self._gateway(executor=ExplodingExecutor())
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "execution_failed" in result.reason_codes

    async def test_executor_timeout_contained(self):
        class SlowExecutor:
            async def execute(self, tool, arguments, *, timeout_seconds):
                import asyncio
                await asyncio.sleep(60)
                return {}

        registry = ToolRegistry()
        tool = await registry.register(
            _tool_actor(), name="echo", version="1.0.0", timeout_seconds=0.05)
        await registry.activate(_tool_actor(), tool.tool_ref)
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=SlowExecutor(),
            identity=FakeIdentity(_principal(agent_ref)))
        result = await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref))
        assert result.outcome is InvocationOutcome.DENIED
        assert "execution_timeout" in result.reason_codes

    async def test_output_schema_violation_denied(self):
        class BadResultExecutor:
            async def execute(self, tool, arguments, *, timeout_seconds):
                return {"wrong": "shape"}

        registry = ToolRegistry()
        tool = await registry.register(
            _tool_actor(), name="echo", version="1.0.0",
            output_schema={"type": "object",
                           "properties": {"echo": {"type": "string"}},
                           "required": ["echo"]})
        await registry.activate(_tool_actor(), tool.tool_ref)
        pm = PermissionManager()
        agent_ref = uuid4()
        await _grant_tools_permission(pm, agent_ref)
        gw = McpGateway(
            registry=registry, authorizer=ToolAuthorizer(pm.controller),
            validator=ToolValidator(), executor=BadResultExecutor(),
            identity=FakeIdentity(_principal(agent_ref)))
        result = await gw.invoke("cred", InvocationRequest(
            tool_ref=tool.tool_ref, arguments={}))
        assert result.outcome is InvocationOutcome.DENIED
        assert "invalid_result" in result.reason_codes

    async def test_submit_review_never_executes(self):
        gw, tool, agent_ref = await self._gateway()
        receipt = await gw.submit_review("cred", tool.tool_ref, uuid4())
        assert receipt["status"] == "accepted"
        # It records a DENIED review-submission, not an execution.
        history = await gw.history(ORG, agent_ref)
        assert history[-1].outcome is InvocationOutcome.DENIED
        assert "review_submitted" in history[-1].reason_codes

    async def test_cross_org_invocation_history_isolated(self):
        gw, tool, agent_ref = await self._gateway()
        await gw.invoke("cred", InvocationRequest(tool_ref=tool.tool_ref,
                                                  arguments={"text": "x"}))
        assert await gw.history(ORG_B, agent_ref) == []

    async def test_health_reports_component_availability(self):
        gw, _, _ = await self._gateway()
        health = await gw.health()
        assert health.registry_available
        assert health.validator_available
        assert health.executor_available
        assert health.healthy
        assert health.mcp_spec_version


# ---------------------------------------------------------------------------
# Tool registry lifecycle guards
# ---------------------------------------------------------------------------

class TestToolRegistryGuards:
    async def test_agent_cannot_register_or_manage_tools(self):
        registry = ToolRegistry()
        agent = Actor(principal_kind="agent",
                      scopes=frozenset({"mcp.register", "mcp.admin"}))
        with pytest.raises(ToolRegistryError):
            await registry.register(agent, name="evil", version="1.0.0")
        tool = await _registered_tool(registry, _tool_actor(), name="echo")
        with pytest.raises(ToolRegistryError):
            await registry.activate(agent, tool.tool_ref)
        with pytest.raises(ToolRegistryError):
            await registry.revoke(agent, tool.tool_ref)

    async def test_duplicate_tool_name_rejected(self):
        registry = ToolRegistry()
        actor = _tool_actor()
        await _registered_tool(registry, actor, name="echo")
        with pytest.raises(ToolRegistryError):
            await registry.register(actor, name="echo", version="2.0.0")

    async def test_suspended_tool_cannot_execute(self):
        registry = ToolRegistry()
        actor = _tool_actor()
        tool = await _registered_tool(registry, actor)
        await registry.suspend(actor, tool.tool_ref, reason="qa")
        assert tool.tool_ref is not None
        stored = await registry.get(ORG, tool.tool_ref)
        assert stored.status is ToolStatus.SUSPENDED
        # Authorizer also denies non-active.
        controller = AccessController(InMemoryPermissionStore())
        authorizer = ToolAuthorizer(controller)
        decision = await authorizer.authorize(
            organization_id=ORG, agent_ref=uuid4(), tool=stored)
        assert decision.decision is McpDecision.DENY

    async def test_revoked_tool_is_terminal(self):
        registry = ToolRegistry()
        actor = _tool_actor()
        tool = await _registered_tool(registry, actor)
        await registry.revoke(actor, tool.tool_ref, reason="qa")
        with pytest.raises(ToolRegistryError):
            await registry.activate(actor, tool.tool_ref)

    async def test_high_risk_tool_auto_requires_approval(self):
        registry = ToolRegistry()
        tool = await registry.register(_tool_actor(), name="danger",
                                       version="1.0.0",
                                       risk_class=RiskClass.CRITICAL)
        assert tool.requires_approval is True
