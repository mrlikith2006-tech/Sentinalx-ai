"""Human-in-the-loop approval engine (Phase 2, step S5).

An approval is a single-use, expiring, context-bound grant for one protected
action. It is bound to the verified requester identity, action, resource and
a canonical request hash — a changed request can never reuse it.

States: PENDING -> APPROVED | REJECTED | EXPIRED | CANCELLED;
APPROVED -> CONSUMED | REVOKED | EXPIRED.
Terminal: REJECTED, EXPIRED, CANCELLED, CONSUMED, REVOKED.

Hard rules:
- Agents can never approve (only human reviewers with scope).
- The requester can never decide their own request.
- consume() re-validates the binding and context/policy versions; a stale
  approval must be re-requested — approvals never silently re-validate.
- All transitions are optimistic-versioned; concurrent decisions conflict.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_TTL = timedelta(hours=4)
MAX_TTL = timedelta(days=7)

SCOPE_REVIEW = "approvals.review"
SCOPE_REQUEST = "approvals.request"
SCOPE_ADMIN = "approvals.admin"
REVIEW_SCOPES = frozenset({SCOPE_REVIEW, SCOPE_ADMIN})


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    REVOKED = "revoked"
    CONSUMED = "consumed"


TERMINAL = frozenset({ApprovalStatus.REJECTED, ApprovalStatus.EXPIRED,
                      ApprovalStatus.CANCELLED, ApprovalStatus.CONSUMED,
                      ApprovalStatus.REVOKED})

_ALLOWED: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    ApprovalStatus.PENDING: frozenset({ApprovalStatus.APPROVED, ApprovalStatus.REJECTED,
                                       ApprovalStatus.EXPIRED, ApprovalStatus.CANCELLED}),
    ApprovalStatus.APPROVED: frozenset({ApprovalStatus.CONSUMED, ApprovalStatus.REVOKED,
                                        ApprovalStatus.EXPIRED}),
}


class ApprovalRequest(BaseModel):
    """Immutable identity of what is being approved. Bound fields are set at
    creation and verified again at consume time."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    approval_id: UUID
    organization_id: UUID
    requester_ref: UUID
    requester_kind: Literal["agent", "service", "human"]
    action: str = Field(min_length=1, max_length=128)
    resource_type: str = Field(min_length=1, max_length=64)
    resource_id: str = Field(min_length=1, max_length=256)
    request_hash: str = Field(min_length=8, max_length=128)
    policy_version: str | None = None
    context_version: int = Field(default=0, ge=0)
    risk_ref: str | None = None
    risk_category: str | None = None
    reason: str = Field(default="", max_length=512)
    context_summary: dict[str, Any] = Field(default_factory=dict)
    status: ApprovalStatus = ApprovalStatus.PENDING
    assigned_reviewer: UUID | None = None
    created_at: datetime
    expires_at: datetime
    decided_by: UUID | None = None
    decided_at: datetime | None = None
    decision_reason: str = Field(default="", max_length=512)
    consumed_at: datetime | None = None
    version: int = Field(default=1, ge=1)

    def binding_matches(self, *, action: str, resource_type: str,
                        resource_id: str, request_hash: str) -> bool:
        return (self.action == action and self.resource_type == resource_type
                and self.resource_id == resource_id and self.request_hash == request_hash)


class ApprovalEventKind(str, Enum):
    CREATED = "approval.created"
    APPROVED = "approval.approved"
    REJECTED = "approval.rejected"
    EXPIRED = "approval.expired"
    CANCELLED = "approval.cancelled"
    REVOKED = "approval.revoked"
    CONSUMED = "approval.consumed"
    STALE_REJECTED = "approval.stale_rejected"


class ApprovalEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    approval_id: UUID
    kind: ApprovalEventKind
    actor_kind: str
    actor_ref: UUID
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class ApprovalEventSink(Protocol):
    async def publish(self, event: ApprovalEvent) -> None: ...


class NullApprovalEventSink:
    async def publish(self, event: ApprovalEvent) -> None:
        return None


class ApprovalStore(Protocol):
    async def put(self, approval: ApprovalRequest) -> None: ...
    async def get(self, org: UUID, approval_id: UUID) -> ApprovalRequest | None: ...
    async def pending_for(self, org: UUID, requester_ref: UUID
                          ) -> list[ApprovalRequest]: ...
    async def list_pending(self, org: UUID) -> list[ApprovalRequest]: ...
    async def append_event(self, event: ApprovalEvent) -> None: ...
    async def events_for(self, org: UUID, approval_id: UUID | None
                         ) -> list[ApprovalEvent]: ...


class InMemoryApprovalStore:
    """Deterministic dev/test store. Durable storage is Codex-owned (CR-1)."""

    def __init__(self) -> None:
        self._items: dict[tuple[UUID, UUID], ApprovalRequest] = {}
        self._events: list[ApprovalEvent] = []

    async def put(self, approval: ApprovalRequest) -> None:
        existing = self._items.get((approval.organization_id, approval.approval_id))
        if existing is not None and existing.version != approval.version - 1:
            from security.human_approval.approval_engine import ApprovalConflict
            raise ApprovalConflict(approval.approval_id)
        self._items[(approval.organization_id, approval.approval_id)] = approval

    async def get(self, org: UUID, approval_id: UUID) -> ApprovalRequest | None:
        return self._items.get((org, approval_id))

    async def pending_for(self, org: UUID, requester_ref: UUID) -> list[ApprovalRequest]:
        return [a for (o, _), a in self._items.items()
                if o == org and a.requester_ref == requester_ref
                and a.status is ApprovalStatus.PENDING]

    async def list_pending(self, org: UUID) -> list[ApprovalRequest]:
        return [a for (o, _), a in self._items.items()
                if o == org and a.status is ApprovalStatus.PENDING]

    async def append_event(self, event: ApprovalEvent) -> None:
        self._events.append(event)

    async def events_for(self, org: UUID, approval_id: UUID | None
                         ) -> list[ApprovalEvent]:
        return sorted((e for e in self._events if e.organization_id == org
                       and (approval_id is None or e.approval_id == approval_id)),
                      key=lambda e: e.occurred_at)


class ApprovalError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class ApprovalNotFound(ApprovalError):
    def __init__(self, approval_id: UUID) -> None:
        super().__init__("approval_not_found", f"Unknown approval {approval_id}")


class ApprovalConflict(ApprovalError):
    def __init__(self, approval_id: UUID) -> None:
        super().__init__("approval_conflict",
                         f"Concurrent modification on approval {approval_id}")


class InvalidTransition(ApprovalError):
    def __init__(self, frm: ApprovalStatus, to: str) -> None:
        super().__init__("invalid_transition", f"Cannot move {frm.value} -> {to}")


class ApprovalDenied(ApprovalError):
    def __init__(self, detail: str) -> None:
        super().__init__("approval_denied", detail)


class ApprovalActor(Protocol):
    subject_ref: UUID
    organization_id: UUID
    principal_kind: str
    scopes: frozenset[str]


class ApprovalEngine:
    """State machine + persistence for approval requests."""

    def __init__(self, store: ApprovalStore | None = None,
                 sink: ApprovalEventSink | None = None) -> None:
        self._store = store if store is not None else InMemoryApprovalStore()
        self._sink = sink if sink is not None else NullApprovalEventSink()

    @property
    def store(self) -> ApprovalStore:
        return self._store

    async def _emit(self, approval: ApprovalRequest, kind: ApprovalEventKind,
                    actor: ApprovalActor, detail: str = "") -> None:
        event = ApprovalEvent(
            organization_id=approval.organization_id,
            approval_id=approval.approval_id, kind=kind,
            actor_kind=actor.principal_kind, actor_ref=actor.subject_ref,
            occurred_at=datetime.now(UTC), detail=detail[:256])
        await self._store.append_event(event)
        await self._sink.publish(event)

    async def _load(self, org: UUID, approval_id: UUID) -> ApprovalRequest:
        approval = await self._store.get(org, approval_id)
        if approval is None:
            raise ApprovalNotFound(approval_id)
        return approval

    def _transition(self, approval: ApprovalRequest, to: ApprovalStatus,
                    **updates: Any) -> ApprovalRequest:
        allowed = _ALLOWED.get(approval.status, frozenset())
        # Terminal states and same-state are never allowed except explicit ops.
        if approval.status in TERMINAL or to not in allowed:
            raise InvalidTransition(approval.status, to.value)
        return approval.model_copy(update={
            **updates, "status": to, "version": approval.version + 1})

    # -- lifecycle ---------------------------------------------------------------

    async def create(self, actor: ApprovalActor, *, action: str,
                     resource_type: str, resource_id: str, request_hash: str,
                     reason: str = "", context_summary: dict | None = None,
                     risk_ref: str | None = None, risk_category: str | None = None,
                     policy_version: str | None = None, context_version: int = 0,
                     ttl: timedelta = DEFAULT_TTL,
                     assigned_reviewer: UUID | None = None) -> ApprovalRequest:
        """Create a PENDING approval. Requester is the verified actor."""
        if SCOPE_REQUEST not in actor.scopes and actor.principal_kind != "service":
            raise ApprovalDenied("missing_request_scope")
        if actor.organization_id is None:
            raise ApprovalDenied("no_org")
        now = datetime.now(UTC)
        if ttl <= timedelta(0) or ttl > MAX_TTL:
            raise ApprovalDenied("invalid_ttl")
        requester_kind = actor.principal_kind if actor.principal_kind in (
            "agent", "service", "human") else "agent"
        approval = ApprovalRequest(
            approval_id=uuid4(), organization_id=actor.organization_id,
            requester_ref=actor.subject_ref, requester_kind=requester_kind,
            action=action, resource_type=resource_type, resource_id=resource_id,
            request_hash=request_hash, policy_version=policy_version,
            context_version=context_version, risk_ref=risk_ref,
            risk_category=risk_category, reason=reason[:512],
            context_summary=context_summary or {},
            assigned_reviewer=assigned_reviewer, created_at=now,
            expires_at=now + ttl)
        await self._store.put(approval)
        await self._emit(approval, ApprovalEventKind.CREATED, actor, reason[:256])
        return approval

    async def _expire_if_due(self, approval: ApprovalRequest) -> ApprovalRequest:
        if (approval.status is ApprovalStatus.PENDING
                and approval.expires_at <= datetime.now(UTC)):
            return approval.model_copy(update={
                "status": ApprovalStatus.EXPIRED, "version": approval.version + 1})
        if (approval.status is ApprovalStatus.APPROVED
                and approval.expires_at <= datetime.now(UTC)):
            return approval.model_copy(update={
                "status": ApprovalStatus.EXPIRED, "version": approval.version + 1})
        return approval

    async def decide(self, actor: ApprovalActor, org: UUID, approval_id: UUID,
                     *, approve: bool, reason: str = "") -> ApprovalRequest:
        """Human reviewer decision. Only assigned reviewer or approvals.admin.
        Requester can never decide their own request."""
        if actor.principal_kind != "human":
            raise ApprovalDenied("human_reviewer_required")
        if not actor.scopes & REVIEW_SCOPES:
            raise ApprovalDenied("missing_review_scope")
        approval = await self._load(org, approval_id)
        approval = await self._expire_if_due(approval)
        if approval.assigned_reviewer is not None and \
                approval.assigned_reviewer != actor.subject_ref and \
                SCOPE_ADMIN not in actor.scopes:
            raise ApprovalDenied("not_assigned_reviewer")
        if approval.requester_ref == actor.subject_ref:
            raise ApprovalDenied("self_approval_forbidden")
        to = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        updated = self._transition(approval, to,
                                   decided_by=actor.subject_ref,
                                   decided_at=datetime.now(UTC),
                                   decision_reason=reason[:512])
        await self._store.put(updated)
        await self._emit(updated,
                         ApprovalEventKind.APPROVED if approve
                         else ApprovalEventKind.REJECTED, actor, reason[:256])
        return updated

    async def cancel(self, actor: ApprovalActor, org: UUID,
                     approval_id: UUID, *, reason: str = "") -> ApprovalRequest:
        """Requester or approvals.admin cancels a pending request."""
        approval = await self._load(org, approval_id)
        approval = await self._expire_if_due(approval)
        is_requester = approval.requester_ref == actor.subject_ref
        is_admin = SCOPE_ADMIN in actor.scopes
        if not (is_requester or is_admin):
            raise ApprovalDenied("not_requester_or_admin")
        updated = self._transition(approval, ApprovalStatus.CANCELLED,
                                   decision_reason=reason[:512])
        await self._store.put(updated)
        await self._emit(updated, ApprovalEventKind.CANCELLED, actor,
                         reason[:256])
        return updated

    async def revoke(self, actor: ApprovalActor, org: UUID, approval_id: UUID,
                     *, reason: str = "") -> ApprovalRequest:
        """Revoke an APPROVED (unconsumed) approval — e.g. context changed."""
        if SCOPE_ADMIN not in actor.scopes or actor.principal_kind != "human":
            raise ApprovalDenied("admin_required")
        approval = await self._load(org, approval_id)
        updated = self._transition(approval, ApprovalStatus.REVOKED,
                                   decision_reason=reason[:512])
        await self._store.put(updated)
        await self._emit(updated, ApprovalEventKind.REVOKED, actor,
                         reason[:256])
        return updated

    async def expire_due(self) -> list[ApprovalRequest]:
        """Sweep pending/approved approvals past expires_at."""
        expired: list[ApprovalRequest] = []
        orgs = {a.organization_id for a in getattr(self._store, "_items", {}).values()}
        for org in orgs:
            for approval in await self._store.list_pending(org):
                if approval.expires_at <= datetime.now(UTC):
                    updated = approval.model_copy(update={
                        "status": ApprovalStatus.EXPIRED,
                        "version": approval.version + 1})
                    await self._store.put(updated)
                    expired.append(updated)
            # Also expire approved-but-unconsumed.
            for (o, _), a in getattr(self._store, "_items", {}).items():
                if o == org and a.status is ApprovalStatus.APPROVED \
                        and a.expires_at <= datetime.now(UTC):
                    updated = a.model_copy(update={
                        "status": ApprovalStatus.EXPIRED,
                        "version": a.version + 1})
                    await self._store.put(updated)
                    expired.append(updated)
        return expired

    async def consume(self, org: UUID, approval_id: UUID, *,
                      action: str, resource_type: str, resource_id: str,
                      request_hash: str, context_version: int = 0,
                      expected_policy_version: str | None = None) -> ApprovalRequest:
        """Single-use consume at execution time. Re-validates the full
        binding: action, resource, request hash, policy and context versions.
        Any mismatch or staleness fails closed — the approval stays usable
        only if nothing relevant changed."""
        approval = await self._load(org, approval_id)
        approval = await self._expire_if_due(approval)
        if approval.status is not ApprovalStatus.APPROVED:
            raise InvalidTransition(approval.status, "consumed")
        if approval.expires_at <= datetime.now(UTC):
            raise ApprovalDenied("approval_expired")
        if not approval.binding_matches(
                action=action, resource_type=resource_type,
                resource_id=resource_id, request_hash=request_hash):
            raise ApprovalDenied("binding_mismatch")
        if approval.context_version != context_version:
            raise ApprovalDenied("context_version_changed")
        if (expected_policy_version is not None
                and approval.policy_version is not None
                and approval.policy_version != expected_policy_version):
            raise ApprovalDenied("policy_version_changed")
        updated = self._transition(approval, ApprovalStatus.CONSUMED,
                                   consumed_at=datetime.now(UTC))
        await self._store.put(updated)
        sys_actor = _SystemApprovalActor(org)
        await self._emit(updated, ApprovalEventKind.CONSUMED, sys_actor)
        return updated

    async def get(self, org: UUID, approval_id: UUID) -> ApprovalRequest:
        return await self._load(org, approval_id)

    async def pending(self, org: UUID) -> list[ApprovalRequest]:
        return await self._store.list_pending(org)

    async def history(self, org: UUID, approval_id: UUID | None = None
                      ) -> list[ApprovalEvent]:
        return await self._store.events_for(org, approval_id)


class _SystemApprovalActor:
    principal_kind = "system"
    scopes = frozenset()

    def __init__(self, organization_id: UUID) -> None:
        self.organization_id = organization_id
        self.subject_ref = UUID(int=0)


# -- re-export for convenience ---------------------------------------------------
