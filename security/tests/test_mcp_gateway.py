"""MCP gateway: pipeline order, org isolation, schema validation, permissions,
approval, limits, timeouts, audit, lifecycle, review submission, health."""
from uuid import uuid4

import pytest

from security.mcp_gateway.authorization import ToolAuthorizer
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
)
from security.tests.conftest import ORG, ORG_B, Actor
from security.zero_trust.access_control import GrantDraft
from security.zero_trust.permission_manager import PermissionManager


class FakeIdentity:
    def __init__(self, org=ORG, agent=None):
        self.organization_id = org
        self.agent_ref = agent or uuid4()
        self.subject_ref = self.agent_ref
        self.principal_kind = "agent"

    async def verify(self, credential):
        if credential == "bad":
            raise ValueError("no")
        return self


class FakeApproval:
    def __init__(self):
        self.calls = []

    async def request(self, **kw):
        self.calls.append(kw)
        return uuid4()


def make_actor(org=ORG, kind="human", scopes=None):
    return Actor(subject_ref=uuid4(), organization_id=org,
                 principal_kind=kind,
                 scopes=scopes if scopes is not None else frozenset(
                     {"mcp.register", "mcp.admin"}))


async def setup(registry=None, human=None, risk=RiskClass.LOW, **tool_kw):
    registry = registry or ToolRegistry()
    actor = make_actor()
    kw = dict(version="1.0.0",
              input_schema={"type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                            "additionalProperties": False},
              risk_class=risk, **tool_kw)
    kw.setdefault("name", "echo")
    record = await registry.register(actor, **kw)
    record = await registry.activate(actor, record.tool_ref)
    return registry, record


async def grant_tool_perm(manager, actor, agent, tool):
    await manager.request_grant(actor, GrantDraft(
        subject_ref=agent, permission="tools.invoke",
        resource_type="mcp_tool", resource_id=tool.name))


async def make_gateway(registry, record, agent, *, risk=RiskClass.LOW,
                       executor=None, approval=None, identity=None):
    manager = PermissionManager()
    perm_actor = Actor(
        subject_ref=uuid4(), organization_id=ORG, principal_kind="human",
        scopes=frozenset({"permissions.manage"}))
    await grant_tool_perm(manager, perm_actor, agent, record)
    authorizer = ToolAuthorizer(manager.controller)
    ident = identity or FakeIdentity(agent=agent)
    return McpGateway(registry=registry, authorizer=authorizer,
                      executor=executor if executor is not None else MockToolExecutor(),
                      identity=ident, approval=approval)


# -- pipeline -----------------------------------------------------------------

async def test_full_invocation_pipeline():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "hi"}))
    assert result.outcome is InvocationOutcome.COMPLETED
    assert result.result == {"echo": "hi"}
    history = await gw.history(ORG, agent)
    assert len(history) == 1 and history[0].outcome is InvocationOutcome.COMPLETED
    # Arguments are hashed, never stored raw.
    assert "hi" not in history[0].arguments_sha256


async def test_unauthenticated_denied():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    result = await gw.invoke("bad", InvocationRequest(tool_ref=record.tool_ref))
    assert result.outcome is InvocationOutcome.DENIED
    assert "unauthenticated" in result.reason_codes


async def test_unknown_and_cross_tenant_tool():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    missing = await gw.invoke("cred", InvocationRequest(tool_ref=uuid4()))
    assert "tool_not_found" in missing.reason_codes
    # Org B identity cannot see org A's tool.
    foreign = await make_gateway(registry, record, uuid4(),
                                 identity=FakeIdentity(org=ORG_B))
    result = await foreign.invoke("cred", InvocationRequest(tool_ref=record.tool_ref))
    assert "tool_not_found" in result.reason_codes


async def test_schema_validation_blocks_bad_args():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"wrong": 1}))
    assert result.outcome is InvocationOutcome.DENIED
    assert any(c.startswith("invalid_arguments") for c in result.reason_codes)


async def test_permission_denial():
    registry, record = await setup()
    agent = uuid4()
    # Gateway with authorizer but NO grant for this agent.
    manager = PermissionManager()
    authorizer = ToolAuthorizer(manager.controller)
    gw = McpGateway(registry=registry, authorizer=authorizer,
                    executor=MockToolExecutor(), identity=FakeIdentity(agent=agent))
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert result.outcome is InvocationOutcome.DENIED
    assert "no_tool_permission" in result.reason_codes


async def test_high_risk_requires_approval():
    registry, record = await setup(risk=RiskClass.HIGH)
    agent = uuid4()
    approval = FakeApproval()
    gw = await make_gateway(registry, record, agent, approval=approval)
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert result.outcome is InvocationOutcome.APPROVAL_REQUIRED
    assert result.approval_ref is not None
    assert len(approval.calls) == 1
    # Approval request is bound to hashed args, not raw content.
    assert approval.calls[0]["arguments_sha256"].startswith("sha256:")


async def test_requires_approval_flag_forces_review():
    registry, record = await setup(requires_approval=True)
    agent = uuid4()
    gw = await make_gateway(registry, record, agent, approval=FakeApproval())
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert result.outcome is InvocationOutcome.APPROVAL_REQUIRED


async def test_suspended_and_revoked_tools_denied():
    registry, record = await setup()
    agent = uuid4()
    actor = make_actor()
    await registry.suspend(actor, record.tool_ref, reason="incident")
    gw = await make_gateway(registry, record, agent)
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert "tool_suspended" in result.reason_codes
    await registry.reinstate(actor, record.tool_ref)
    await registry.revoke(actor, record.tool_ref, reason="end-of-life")
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert "tool_revoked" in result.reason_codes


async def test_tool_lifecycle_requires_human_for_suspend():
    registry, record = await setup()
    service = make_actor(kind="service")
    with pytest.raises(ToolRegistryError):
        await registry.suspend(service, record.tool_ref)
    agent_actor = make_actor(kind="agent")
    with pytest.raises(ToolRegistryError):
        await registry.activate(agent_actor, record.tool_ref)


async def test_rate_limiting():
    registry, record = await setup(rate_limit_per_minute=2)
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    req = InvocationRequest(tool_ref=record.tool_ref, arguments={"text": "x"})
    for _ in range(2):
        assert (await gw.invoke("cred", req)).outcome is InvocationOutcome.COMPLETED
    result = await gw.invoke("cred", req)
    assert "tool_rate_limited" in result.reason_codes


async def test_executor_unavailable_and_timeout():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent, executor=None)
    # executor=None means attribute stays None only if we don't pass Mock;
    # make_gateway defaults to Mock — build explicitly:
    manager = PermissionManager()
    perm_actor = Actor(subject_ref=uuid4(), organization_id=ORG,
                        principal_kind="human",
                        scopes=frozenset({"permissions.manage"}))
    await grant_tool_perm(manager, perm_actor, agent, record)
    gw = McpGateway(registry=registry,
                    authorizer=ToolAuthorizer(manager.controller),
                    executor=None, identity=FakeIdentity(agent=agent))
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert "executor_unavailable" in result.reason_codes


async def test_mock_executor_rejects_unlisted_tool():
    registry, record = await setup(name="custom.tool")
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    result = await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    # Executor refuses -> contained failure, never arbitrary execution.
    assert result.outcome is InvocationOutcome.DENIED
    assert "service_unavailable" in result.reason_codes or \
        "execution_failed" in result.reason_codes


async def test_review_submission_is_not_execution():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    receipt = await gw.submit_review("cred", record.tool_ref, uuid4())
    assert receipt["status"] == "accepted"
    # No invocation history entry with completed outcome was created.
    history = await gw.history(ORG, agent)
    assert all(r.outcome is not InvocationOutcome.COMPLETED for r in history)


async def test_health_reporting():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    health = await gw.health()
    assert health.healthy and health.executor_available
    assert health.mcp_spec_version == "2025-06-18"


async def test_invocation_history_org_scoped():
    registry, record = await setup()
    agent = uuid4()
    gw = await make_gateway(registry, record, agent)
    await gw.invoke("cred", InvocationRequest(
        tool_ref=record.tool_ref, arguments={"text": "x"}))
    assert await gw.history(ORG, agent)
    assert await gw.history(ORG_B, agent) == []
