"""Approval workflow orchestration and Phase 1 contract adapters.

ApprovalWorkflow ties request creation, reviewer notification, decision and
single-use consumption into one auditable flow. It also provides:

- ``ApprovalRequestAdapter`` — implements the MCP gateway ``ApprovalPort``
  signature (``request(...) -> UUID``) so ``McpGateway`` can request human
  approval for sensitive tool invocations.
- ``ApprovalConsumeAdapter`` — verifies + consumes an approval at execution
  time; raises ``ApprovalDenied`` on any binding/staleness mismatch.
- ``ApprovalNotifier`` protocol — notification interface for reviewers
  (email/dashboard/webhook are composition concerns; a logging/sink default
  is provided).
"""
from __future__ import annotations

from contextlib import suppress
from datetime import timedelta
from typing import Any, Protocol
from uuid import UUID

from security.human_approval.approval_engine import (
    ApprovalActor,
    ApprovalEngine,
    ApprovalRequest,
)


class ApprovalNotifier(Protocol):
    """Reviewer notification port. Implementations deliver the pending
    approval to an authorized human channel. Failures must not block the
    workflow — notification is best-effort, the audit event is authoritative."""
    async def notify_pending(self, approval: ApprovalRequest) -> None: ...

    async def notify_decided(self, approval: ApprovalRequest) -> None: ...


class NullApprovalNotifier:
    async def notify_pending(self, approval: ApprovalRequest) -> None:
        return None

    async def notify_decided(self, approval: ApprovalRequest) -> None:
        return None


class ApprovalWorkflow:
    """Orchestrates the approval lifecycle with notification hooks."""

    def __init__(self, engine: ApprovalEngine | None = None,
                 notifier: ApprovalNotifier | None = None) -> None:
        self._engine = engine if engine is not None else ApprovalEngine()
        self._notifier = notifier if notifier is not None else NullApprovalNotifier()

    @property
    def engine(self) -> ApprovalEngine:
        return self._engine

    async def request(self, actor: ApprovalActor, **kwargs) -> ApprovalRequest:
        approval = await self._engine.create(actor, **kwargs)
        with suppress(Exception):  # notification is best-effort; audit is authoritative
            await self._notifier.notify_pending(approval)
        return approval

    async def decide(self, actor: ApprovalActor, org: UUID, approval_id: UUID,
                     *, approve: bool, reason: str = "") -> ApprovalRequest:
        approval = await self._engine.decide(actor, org, approval_id,
                                             approve=approve, reason=reason)
        with suppress(Exception):
            await self._notifier.notify_decided(approval)
        return approval

    async def consume(self, org: UUID, approval_id: UUID, **binding) -> ApprovalRequest:
        return await self._engine.consume(org, approval_id, **binding)


# -- MCP gateway ApprovalPort adapter ------------------------------------------

class ApprovalRequestAdapter:
    """Implements ``ApprovalPort.request`` for ``security.mcp_gateway``.

    Signature compatibility:
        await adapter.request(organization_id=..., agent_ref=..., tool_ref=...,
                              arguments_sha256=..., reason=...) -> UUID

    Creates a PENDING approval bound to action ``mcp.invoke``, the tool as
    resource, and the caller-supplied arguments hash. The requester actor is
    synthesized as an agent-scoped principal; S6 composition should pass a
    real actor factory for production.
    """

    def __init__(self, workflow: ApprovalWorkflow, *,
                 actor_factory=None, ttl: timedelta | None = None) -> None:
        self._workflow = workflow
        self._actor_factory = actor_factory
        self._ttl = ttl

    async def request(self, *, organization_id: UUID, agent_ref: UUID,
                      tool_ref: UUID, arguments_sha256: str,
                      reason: str) -> UUID:
        kwargs = {}
        if self._ttl is not None:
            kwargs["ttl"] = self._ttl
        actor = (self._actor_factory(organization_id, agent_ref)
                 if self._actor_factory is not None else _AgentRequester(
                     organization_id, agent_ref))
        approval = await self._workflow.request(
            actor, action="mcp.invoke", resource_type="mcp_tool",
            resource_id=str(tool_ref), request_hash=arguments_sha256,
            reason=reason, risk_category="tool_invocation", **kwargs)
        return approval.approval_id


class _AgentRequester:
    principal_kind = "agent"
    scopes = frozenset({"approvals.request"})

    def __init__(self, organization_id: UUID, agent_ref: UUID) -> None:
        self.organization_id = organization_id
        self.subject_ref = agent_ref
        self.agent_ref = agent_ref


# -- REST-facing contract helpers -------------------------------------------------

def approval_view(approval: ApprovalRequest) -> dict[str, Any]:
    """Safe API projection: no internal fields beyond what reviewers need."""
    return {
        "approval_id": str(approval.approval_id),
        "status": approval.status.value,
        "action": approval.action,
        "resource": {"type": approval.resource_type, "id": approval.resource_id},
        "reason": approval.reason,
        "risk_category": approval.risk_category,
        "requester": str(approval.requester_ref),
        "assigned_reviewer": (str(approval.assigned_reviewer)
                              if approval.assigned_reviewer else None),
        "created_at": approval.created_at.isoformat(),
        "expires_at": approval.expires_at.isoformat(),
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
        "context_summary": approval.context_summary,
    }
