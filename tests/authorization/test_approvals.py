"""Phase 2 human-approval QA: request creation, decisions, expiry,
revocation, single-use consumption with binding re-validation.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import ORG, Actor

from security.human_approval.approval_engine import (
    MAX_TTL,
    ApprovalConflict,
    ApprovalDenied,
    ApprovalEngine,
    ApprovalNotFound,
    ApprovalStatus,
    InMemoryApprovalStore,
    InvalidTransition,
)
from security.human_approval.approval_workflow import (
    ApprovalRequestAdapter,
    ApprovalWorkflow,
    approval_view,
)

pytestmark = [pytest.mark.authorization, pytest.mark.unit]

BINDING = {"action": "inference.generate", "resource_type": "model",
           "resource_id": "m-1", "request_hash": "sha256:" + "ab" * 32}


def _requester(org=ORG, kind="agent"):
    return Actor(subject_ref=uuid4(), organization_id=org,
                 principal_kind=kind,
                 scopes=frozenset({"approvals.request"}))


def _reviewer(org=ORG, scopes=frozenset({"approvals.review"})):
    return Actor(subject_ref=uuid4(), organization_id=org,
                 principal_kind="human", scopes=scopes)


async def _pending(engine=None, **kw):
    engine = engine or ApprovalEngine()
    actor = _requester()
    approval = await engine.create(actor, **{**BINDING, **kw})
    return engine, actor, approval


class TestCreation:
    async def test_create_pending_with_binding(self):
        engine, actor, approval = await _pending()
        assert approval.status is ApprovalStatus.PENDING
        assert approval.requester_ref == actor.subject_ref
        assert approval.expires_at > approval.created_at
        kinds = [e.kind.value for e in await engine.history(ORG, approval.approval_id)]
        assert kinds == ["approval.created"]

    async def test_create_requires_request_scope(self):
        engine = ApprovalEngine()
        actor = Actor(principal_kind="agent", scopes=frozenset())
        with pytest.raises(ApprovalDenied):
            await engine.create(actor, **BINDING)

    async def test_service_may_request_without_scope(self):
        engine = ApprovalEngine()
        svc = Actor(principal_kind="service", scopes=frozenset())
        approval = await engine.create(svc, **BINDING)
        assert approval.status is ApprovalStatus.PENDING
        assert approval.requester_kind == "service"

    async def test_ttl_bounds_enforced(self):
        engine = ApprovalEngine()
        actor = _requester()
        with pytest.raises(ApprovalDenied):
            await engine.create(actor, ttl=timedelta(0), **BINDING)
        with pytest.raises(ApprovalDenied):
            await engine.create(actor, ttl=MAX_TTL + timedelta(days=1), **BINDING)
        ok = await engine.create(actor, ttl=timedelta(minutes=1), **BINDING)
        assert ok.expires_at - ok.created_at == timedelta(minutes=1)


class TestDecision:
    async def test_human_reviewer_approves(self):
        engine, _, approval = await _pending()
        reviewer = _reviewer()
        decided = await engine.decide(reviewer, ORG, approval.approval_id,
                                      approve=True, reason="qa ok")
        assert decided.status is ApprovalStatus.APPROVED
        assert decided.decided_by == reviewer.subject_ref
        assert decided.decision_reason == "qa ok"

    async def test_agent_cannot_decide(self):
        engine, _, approval = await _pending()
        agent = Actor(principal_kind="agent",
                      scopes=frozenset({"approvals.review"}))
        with pytest.raises(ApprovalDenied):
            await engine.decide(agent, ORG, approval.approval_id, approve=True)

    async def test_human_without_review_scope_denied(self):
        engine, _, approval = await _pending()
        with pytest.raises(ApprovalDenied):
            await engine.decide(_reviewer(scopes=frozenset({"agents.read"})),
                                ORG, approval.approval_id, approve=True)

    async def test_self_approval_forbidden(self):
        """Requester who is also a reviewer cannot decide own request."""
        engine = ApprovalEngine()
        dual = Actor(principal_kind="human",
                     scopes=frozenset({"approvals.request", "approvals.review"}))
        approval = await engine.create(dual, **BINDING)
        with pytest.raises(ApprovalDenied) as exc:
            await engine.decide(dual, ORG, approval.approval_id, approve=True)
        assert "self_approval" in str(exc.value)

    async def test_assigned_reviewer_enforced(self):
        engine = ApprovalEngine()
        requester = _requester()
        assigned = uuid4()
        approval = await engine.create(
            requester, assigned_reviewer=assigned, **BINDING)
        # Different reviewer without admin -> denied.
        with pytest.raises(ApprovalDenied):
            await engine.decide(_reviewer(), ORG, approval.approval_id,
                                approve=True)
        # Assigned reviewer -> allowed.
        ok = await engine.decide(
            Actor(subject_ref=assigned, principal_kind="human",
                  scopes=frozenset({"approvals.review"})),
            ORG, approval.approval_id, approve=True)
        assert ok.status is ApprovalStatus.APPROVED

    async def test_admin_scope_overrides_assignment(self):
        engine = ApprovalEngine()
        requester = _requester()
        approval = await engine.create(
            requester, assigned_reviewer=uuid4(), **BINDING)
        admin = _reviewer(scopes=frozenset({"approvals.admin"}))
        decided = await engine.decide(admin, ORG, approval.approval_id,
                                      approve=True)
        assert decided.status is ApprovalStatus.APPROVED

    async def test_decide_unknown_approval(self):
        engine = ApprovalEngine()
        with pytest.raises(ApprovalNotFound):
            await engine.decide(_reviewer(), ORG, uuid4(), approve=True)

    async def test_decide_terminal_state_invalid(self):
        engine, _, approval = await _pending()
        reviewer = _reviewer()
        await engine.decide(reviewer, ORG, approval.approval_id, approve=False)
        with pytest.raises(InvalidTransition):
            await engine.decide(reviewer, ORG, approval.approval_id,
                                approve=True)

    async def test_expired_pending_cannot_be_decided(self):
        engine, _, approval = await _pending(ttl=timedelta(milliseconds=1))
        import asyncio
        await asyncio.sleep(0.01)
        # Lazy expiry flips PENDING -> EXPIRED; transition then fails closed.
        with pytest.raises(InvalidTransition):
            await engine.decide(_reviewer(), ORG, approval.approval_id,
                                approve=True)


class TestCancelRevokeExpire:
    async def test_requester_can_cancel(self):
        engine, actor, approval = await _pending()
        cancelled = await engine.cancel(actor, ORG, approval.approval_id,
                                        reason="no longer needed")
        assert cancelled.status is ApprovalStatus.CANCELLED

    async def test_admin_can_cancel_foreign_request(self):
        engine, _, approval = await _pending()
        admin = Actor(principal_kind="human",
                      scopes=frozenset({"approvals.admin"}))
        cancelled = await engine.cancel(admin, ORG, approval.approval_id)
        assert cancelled.status is ApprovalStatus.CANCELLED

    async def test_unrelated_cannot_cancel(self):
        engine, _, approval = await _pending()
        stranger = Actor(principal_kind="human",
                         scopes=frozenset({"approvals.review"}))
        with pytest.raises(ApprovalDenied):
            await engine.cancel(stranger, ORG, approval.approval_id)

    async def test_revoke_approved_requires_admin_human(self):
        engine, _, approval = await _pending()
        reviewer = _reviewer()
        await engine.decide(reviewer, ORG, approval.approval_id, approve=True)
        # Non-admin cannot revoke.
        with pytest.raises(ApprovalDenied):
            await engine.revoke(reviewer, ORG, approval.approval_id)
        # Agent admin-shaped actor still denied (human required).
        agent = Actor(principal_kind="agent",
                      scopes=frozenset({"approvals.admin"}))
        with pytest.raises(ApprovalDenied):
            await engine.revoke(agent, ORG, approval.approval_id)
        admin = Actor(principal_kind="human",
                      scopes=frozenset({"approvals.admin"}))
        revoked = await engine.revoke(admin, ORG, approval.approval_id,
                                      reason="context changed")
        assert revoked.status is ApprovalStatus.REVOKED

    async def test_expire_due_sweeps_pending_and_approved(self):
        engine = ApprovalEngine()
        requester = _requester()
        pending = await engine.create(requester, ttl=timedelta(milliseconds=1),
                                      **BINDING)
        approved = await engine.create(requester, ttl=timedelta(milliseconds=1),
                                       **{**BINDING, "resource_id": "m-2"})
        await engine.decide(_reviewer(), ORG, approved.approval_id, approve=True)
        import asyncio
        await asyncio.sleep(0.01)
        expired = await engine.expire_due()
        ids = {e.approval_id for e in expired}
        assert {pending.approval_id, approved.approval_id} <= ids


class TestConsume:
    async def _approved(self, engine=None, **kw):
        engine, _, approval = await _pending(engine=engine, **kw)
        await engine.decide(_reviewer(), ORG, approval.approval_id,
                            approve=True)
        return engine, approval

    async def test_consume_with_exact_binding(self):
        engine, approval = await self._approved()
        consumed = await engine.consume(
            ORG, approval.approval_id, **BINDING)
        assert consumed.status is ApprovalStatus.CONSUMED
        assert consumed.consumed_at is not None

    async def test_pending_cannot_be_consumed(self):
        """Mandatory invariant: pending approvals never authorize."""
        engine, _, approval = await _pending()
        with pytest.raises(InvalidTransition):
            await engine.consume(ORG, approval.approval_id, **BINDING)

    async def test_rejected_cannot_be_consumed(self):
        engine, _, approval = await _pending()
        await engine.decide(_reviewer(), ORG, approval.approval_id,
                            approve=False)
        with pytest.raises(InvalidTransition):
            await engine.consume(ORG, approval.approval_id, **BINDING)

    async def test_single_use_only(self):
        engine, approval = await self._approved()
        await engine.consume(ORG, approval.approval_id, **BINDING)
        with pytest.raises(InvalidTransition):
            await engine.consume(ORG, approval.approval_id, **BINDING)

    @pytest.mark.parametrize("field,bad", [
        ("action", "other.action"),
        ("resource_type", "dataset"),
        ("resource_id", "m-2"),
        ("request_hash", "sha256:" + "cd" * 32),
    ])
    async def test_binding_mismatch_denied(self, field, bad):
        engine, approval = await self._approved()
        binding = {**BINDING, field: bad}
        with pytest.raises(ApprovalDenied) as exc:
            await engine.consume(ORG, approval.approval_id, **binding)
        assert "binding_mismatch" in str(exc.value)
        # Approval remains APPROVED (usable with correct binding).
        still = await engine.get(ORG, approval.approval_id)
        assert still.status is ApprovalStatus.APPROVED

    async def test_context_version_change_denied(self):
        engine, approval = await self._approved(context_version=3)
        with pytest.raises(ApprovalDenied) as exc:
            await engine.consume(ORG, approval.approval_id, context_version=4,
                                 **BINDING)
        assert "context_version_changed" in str(exc.value)
        ok = await engine.consume(ORG, approval.approval_id,
                                  context_version=3, **BINDING)
        assert ok.status is ApprovalStatus.CONSUMED

    async def test_policy_version_change_denied(self):
        engine, approval = await self._approved(policy_version="1.0.0")
        with pytest.raises(ApprovalDenied) as exc:
            await engine.consume(ORG, approval.approval_id,
                                 expected_policy_version="2.0.0", **BINDING)
        assert "policy_version_changed" in str(exc.value)

    async def test_expired_approved_cannot_be_consumed(self):
        store = InMemoryApprovalStore()
        engine = ApprovalEngine(store=store)
        _, _, approval = await _pending(engine=engine)
        await engine.decide(_reviewer(), ORG, approval.approval_id,
                            approve=True)
        # Force expiry deterministically: backdate expires_at on the stored
        # APPROVED record (avoids a wall-clock race with a tiny create ttl).
        stored = await engine.get(ORG, approval.approval_id)
        await store.put(stored.model_copy(update={
            "expires_at": datetime.now(UTC) - timedelta(seconds=1),
            "version": stored.version + 1}))
        with pytest.raises((ApprovalDenied, InvalidTransition)):
            await engine.consume(ORG, approval.approval_id, **BINDING)

    async def test_concurrent_decisions_conflict(self):
        """Optimistic versioning: a stale put raises ApprovalConflict."""
        store = InMemoryApprovalStore()
        engine = ApprovalEngine(store=store)
        _, _, approval = await _pending(engine=engine)
        # Simulate a concurrent writer bumping the version.
        stale = approval.model_copy(update={"version": approval.version})
        newer = approval.model_copy(update={
            "status": ApprovalStatus.APPROVED, "version": approval.version + 1})
        await store.put(newer)
        with pytest.raises(ApprovalConflict):
            await store.put(stale)


class TestWorkflowAndViews:
    async def test_workflow_request_and_decide(self):
        notified = []

        class Notifier:
            async def notify_pending(self, approval):
                notified.append(("pending", approval.approval_id))

            async def notify_decided(self, approval):
                notified.append(("decided", approval.approval_id))

        wf = ApprovalWorkflow(notifier=Notifier())
        requester = _requester()
        approval = await wf.request(requester, **BINDING)
        assert notified == [("pending", approval.approval_id)]
        decided = await wf.decide(_reviewer(), ORG, approval.approval_id,
                                  approve=True)
        assert decided.status is ApprovalStatus.APPROVED
        assert ("decided", approval.approval_id) in notified

    async def test_notifier_failure_does_not_block(self):
        class BadNotifier:
            async def notify_pending(self, approval):
                raise RuntimeError("smtp down")

            async def notify_decided(self, approval):
                raise RuntimeError("smtp down")

        wf = ApprovalWorkflow(notifier=BadNotifier())
        approval = await wf.request(_requester(), **BINDING)
        assert approval.status is ApprovalStatus.PENDING

    async def test_mcp_approval_port_adapter(self):
        wf = ApprovalWorkflow()
        adapter = ApprovalRequestAdapter(wf)
        approval_id = await adapter.request(
            organization_id=ORG, agent_ref=uuid4(), tool_ref=uuid4(),
            arguments_sha256="sha256:" + "ef" * 32, reason="sensitive tool")
        approval = await wf.engine.get(ORG, approval_id)
        assert approval.action == "mcp.invoke"
        assert approval.resource_type == "mcp_tool"
        assert approval.request_hash == "sha256:" + "ef" * 32

    def test_approval_view_is_minimized(self):
        approval = ApprovalRequest_stub()
        view = approval_view(approval)
        assert set(view) == {
            "approval_id", "status", "action", "resource", "reason",
            "risk_category", "requester", "assigned_reviewer",
            "created_at", "expires_at", "decided_at", "context_summary"}
        # No internal/version fields leak.
        assert "version" not in view
        assert "request_hash" not in view


def ApprovalRequest_stub():
    from security.human_approval.approval_engine import ApprovalRequest
    now = datetime.now(UTC)
    return ApprovalRequest(
        approval_id=uuid4(), organization_id=ORG, requester_ref=uuid4(),
        requester_kind="agent", action="a.b", resource_type="t",
        resource_id="r", request_hash="sha256:" + "00" * 32,
        created_at=now, expires_at=now + timedelta(hours=1))
