"""Human approval: lifecycle, binding, single-use, self-approval denial,
concurrency, expiry, revocation, staleness, workflow adapters, events."""
import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from security.human_approval.approval_engine import (
    ApprovalDenied,
    ApprovalEngine,
    ApprovalNotFound,
    ApprovalStatus,
    InvalidTransition,
)
from security.human_approval.approval_workflow import (
    ApprovalRequestAdapter,
    ApprovalWorkflow,
    approval_view,
)
from security.tests.conftest import ORG, Actor


def requester(org=ORG, kind="agent", ref=None):
    return Actor(subject_ref=ref or uuid4(), organization_id=org,
                 principal_kind=kind, scopes=frozenset({"approvals.request"}))


def reviewer(org=ORG, ref=None, scopes=None):
    return Actor(subject_ref=ref or uuid4(), organization_id=org,
                 principal_kind="human",
                 scopes=scopes if scopes is not None else frozenset({"approvals.review"}))


def admin(org=ORG):
    return Actor(subject_ref=uuid4(), organization_id=org,
                 principal_kind="human",
                 scopes=frozenset({"approvals.admin", "approvals.review"}))


async def create(engine, actor=None, **kw):
    args = {"action": "mcp.invoke", "resource_type": "mcp_tool",
            "resource_id": str(uuid4()), "request_hash": "sha256:abc123",
            "reason": "sensitive tool", "risk_category": "high"}
    args.update(kw)
    return await engine.create(actor or requester(), **args)


# -- lifecycle -----------------------------------------------------------------

async def test_create_pending_with_binding():
    engine = ApprovalEngine()
    req = requester()
    approval = await create(engine, req)
    assert approval.status is ApprovalStatus.PENDING
    assert approval.approval_id is not None
    assert approval.requester_ref == req.subject_ref
    assert approval.expires_at > approval.created_at


async def test_approve_and_consume_single_use():
    engine = ApprovalEngine()
    req, rev = requester(), reviewer()
    approval = await create(engine, req)
    decided = await engine.decide(rev, ORG, approval.approval_id, approve=True)
    assert decided.status is ApprovalStatus.APPROVED
    consumed = await engine.consume(
        ORG, approval.approval_id, action=approval.action,
        resource_type=approval.resource_type, resource_id=approval.resource_id,
        request_hash=approval.request_hash,
        context_version=approval.context_version)
    assert consumed.status is ApprovalStatus.CONSUMED
    # Second consume fails — single use.
    with pytest.raises(InvalidTransition):
        await engine.consume(
            ORG, approval.approval_id, action=approval.action,
            resource_type=approval.resource_type,
            resource_id=approval.resource_id,
            request_hash=approval.request_hash,
            context_version=approval.context_version)


async def test_reject_and_cancel_and_revoke():
    engine = ApprovalEngine()
    # Reject.
    a1 = await create(engine)
    await engine.decide(reviewer(), ORG, a1.approval_id, approve=False,
                        reason="too risky")
    assert (await engine.get(ORG, a1.approval_id)).status is ApprovalStatus.REJECTED
    # Cancel by requester.
    req = requester()
    a2 = await create(engine, req)
    await engine.cancel(req, ORG, a2.approval_id, reason="no longer needed")
    assert (await engine.get(ORG, a2.approval_id)).status is ApprovalStatus.CANCELLED
    # Revoke approved by admin.
    a3 = await create(engine)
    await engine.decide(reviewer(), ORG, a3.approval_id, approve=True)
    await engine.revoke(admin(), ORG, a3.approval_id, reason="context changed")
    assert (await engine.get(ORG, a3.approval_id)).status is ApprovalStatus.REVOKED


async def test_expiry():
    engine = ApprovalEngine()
    approval = await create(engine, ttl=timedelta(milliseconds=50))
    await asyncio.sleep(0.06)
    expired = await engine.expire_due()
    assert any(e.approval_id == approval.approval_id for e in expired)
    assert (await engine.get(ORG, approval.approval_id)).status is ApprovalStatus.EXPIRED
    # Decision on expired fails.
    with pytest.raises(InvalidTransition):
        await engine.decide(reviewer(), ORG, approval.approval_id, approve=True)


async def test_self_approval_forbidden():
    engine = ApprovalEngine()
    req = Actor(subject_ref=uuid4(), organization_id=ORG,
                principal_kind="human",
                scopes=frozenset({"approvals.request", "approvals.review"}))
    approval = await create(engine, req)
    with pytest.raises(ApprovalDenied):
        await engine.decide(req, ORG, approval.approval_id, approve=True)


async def test_agents_cannot_decide():
    engine = ApprovalEngine()
    approval = await create(engine)
    agent_reviewer = Actor(subject_ref=uuid4(), organization_id=ORG,
                           principal_kind="agent",
                           scopes=frozenset({"approvals.review"}))
    with pytest.raises(ApprovalDenied):
        await engine.decide(agent_reviewer, ORG, approval.approval_id,
                            approve=True)


async def test_assigned_reviewer_enforcement():
    engine = ApprovalEngine()
    assigned = reviewer()
    approval = await create(engine, assigned_reviewer=assigned.subject_ref)
    other = reviewer()
    with pytest.raises(ApprovalDenied):
        await engine.decide(other, ORG, approval.approval_id, approve=True)
    # Admin can override assignment.
    await engine.decide(admin(), ORG, approval.approval_id, approve=True)
    assert (await engine.get(ORG, approval.approval_id)).status is ApprovalStatus.APPROVED


async def test_binding_mismatch_blocks_consume():
    engine = ApprovalEngine()
    approval = await create(engine)
    await engine.decide(reviewer(), ORG, approval.approval_id, approve=True)
    with pytest.raises(ApprovalDenied):
        await engine.consume(ORG, approval.approval_id,
                             action="different.action",
                             resource_type=approval.resource_type,
                             resource_id=approval.resource_id,
                             request_hash=approval.request_hash,
                             context_version=approval.context_version)
    with pytest.raises(ApprovalDenied):
        await engine.consume(ORG, approval.approval_id,
                             action=approval.action,
                             resource_type=approval.resource_type,
                             resource_id=approval.resource_id,
                             request_hash="sha256:DIFFERENT",
                             context_version=approval.context_version)


async def test_context_version_change_blocks_consume():
    engine = ApprovalEngine()
    approval = await create(engine, context_version=1)
    await engine.decide(reviewer(), ORG, approval.approval_id, approve=True)
    with pytest.raises(ApprovalDenied):
        await engine.consume(ORG, approval.approval_id,
                             action=approval.action,
                             resource_type=approval.resource_type,
                             resource_id=approval.resource_id,
                             request_hash=approval.request_hash,
                             context_version=2)  # permissions/context changed


async def test_policy_version_change_blocks_consume():
    engine = ApprovalEngine()
    approval = await create(engine, policy_version="1.0.0")
    await engine.decide(reviewer(), ORG, approval.approval_id, approve=True)
    with pytest.raises(ApprovalDenied):
        await engine.consume(ORG, approval.approval_id,
                             action=approval.action,
                             resource_type=approval.resource_type,
                             resource_id=approval.resource_id,
                             request_hash=approval.request_hash,
                             context_version=approval.context_version,
                             expected_policy_version="2.0.0")


async def test_concurrent_decisions_conflict():
    engine = ApprovalEngine()
    approval = await create(engine)
    r1, r2 = reviewer(), reviewer()
    results = await asyncio.gather(
        engine.decide(r1, ORG, approval.approval_id, approve=True),
        engine.decide(r2, ORG, approval.approval_id, approve=False),
        return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(successes) == 1
    assert failures and isinstance(failures[0], (InvalidTransition,
                                                 ApprovalDenied))


async def test_cross_tenant_isolation():
    engine = ApprovalEngine()
    approval = await create(engine)
    other_org = uuid4()
    with pytest.raises(ApprovalNotFound):
        await engine.decide(reviewer(org=other_org), other_org,
                            approval.approval_id, approve=True)


async def test_events_and_history():
    engine = ApprovalEngine()
    approval = await create(engine)
    await engine.decide(reviewer(), ORG, approval.approval_id, approve=True)
    await engine.consume(ORG, approval.approval_id,
                         action=approval.action,
                         resource_type=approval.resource_type,
                         resource_id=approval.resource_id,
                         request_hash=approval.request_hash,
                         context_version=approval.context_version)
    history = await engine.history(ORG, approval.approval_id)
    kinds = [e.kind.value for e in history]
    assert kinds == ["approval.created", "approval.approved",
                     "approval.consumed"]


# -- workflow adapters ------------------------------------------------------------

async def test_mcp_approval_port_adapter():
    engine = ApprovalEngine()
    workflow = ApprovalWorkflow(engine)
    adapter = ApprovalRequestAdapter(workflow)
    tool_ref, agent_ref = uuid4(), uuid4()
    approval_id = await adapter.request(
        organization_id=ORG, agent_ref=agent_ref, tool_ref=tool_ref,
        arguments_sha256="sha256:feed", reason="high risk tool")
    approval = await engine.get(ORG, approval_id)
    assert approval.action == "mcp.invoke"
    assert approval.resource_type == "mcp_tool"
    assert approval.request_hash == "sha256:feed"
    assert approval.status is ApprovalStatus.PENDING


async def test_approval_view_safe_projection():
    engine = ApprovalEngine()
    approval = await create(engine, context_summary={"model": "local"})
    view = approval_view(approval)
    assert view["status"] == "pending"
    assert "request_hash" not in view  # hash not exposed in listing
    assert view["context_summary"] == {"model": "local"}
