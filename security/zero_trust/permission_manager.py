"""Dynamic permission lifecycle management (Phase 2, step S3).

Operations: grant requests (immediate for standard permissions, two-human
approval for privileged ones), approval/rejection, revocation, expiration
sweep, restrictions, inheritance links, and permission history/events.

Hard rules:
- Agent principals can never perform management operations — agents cannot
  modify their own (or anyone's) permission grants.
- Privileged permissions (permissions.manage, policies.manage,
  agents.manage) require approval by a *different* human than the requester.
- Every mutation emits a PermissionEvent and is replayable via history.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from security.zero_trust.access_control import (
    ALL_PERMISSIONS,
    MANAGE_SCOPES,
    MAX_GRANT_LIFETIME,
    PRIVILEGED_PERMISSIONS,
    AccessController,
    GrantDraft,
    GrantStatus,
    InheritanceLink,
    InMemoryPermissionStore,
    NullPermissionEventSink,
    PermissionEvent,
    PermissionEventKind,
    PermissionEventSink,
    PermissionGrant,
    PermissionRestriction,
    PermissionStore,
)

SCOPE_REQUEST = "permissions.request"
SCOPE_APPROVE = "permissions.approve"


class PermissionError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class PermissionDenied(PermissionError):
    def __init__(self, detail: str = "permission_denied") -> None:
        super().__init__(detail, f"Permission management denied: {detail}")


class GrantNotFound(PermissionError):
    def __init__(self, grant_id: UUID) -> None:
        super().__init__("grant_not_found", f"Unknown grant {grant_id}")


class InvalidGrant(PermissionError):
    def __init__(self, detail: str) -> None:
        super().__init__("invalid_grant", detail)


class PermissionActor(Protocol):
    subject_ref: UUID
    organization_id: UUID
    principal_kind: str
    agent_ref: UUID | None
    scopes: frozenset[str]


class PermissionManager:
    def __init__(self, store: PermissionStore | None = None,
                 controller: AccessController | None = None,
                 sink: PermissionEventSink | None = None) -> None:
        self._store = store if store is not None else InMemoryPermissionStore()
        self._controller = controller if controller is not None else AccessController(self._store)
        self._sink = sink if sink is not None else NullPermissionEventSink()

    @property
    def store(self) -> PermissionStore:
        return self._store

    @property
    def controller(self) -> AccessController:
        return self._controller

    # -- guards ---------------------------------------------------------------

    def _require_manager(self, actor: PermissionActor) -> None:
        """Management is human/service-only; agents can never manage grants."""
        if actor.principal_kind == "agent":
            raise PermissionDenied("agent_management_forbidden")
        if actor.principal_kind == "human":
            if not actor.scopes & MANAGE_SCOPES:
                raise PermissionDenied("missing_manage_scope")
        elif actor.principal_kind == "service":
            if SCOPE_REQUEST not in actor.scopes:
                raise PermissionDenied("missing_request_scope")
        else:
            raise PermissionDenied("unknown_actor_kind")

    def _require_org(self, actor: PermissionActor, org: UUID) -> None:
        if actor.organization_id != org:
            raise PermissionDenied("cross_tenant")

    async def _emit(self, org: UUID, subject_ref: UUID, kind: PermissionEventKind,
                    actor: PermissionActor, detail: str = "") -> None:
        event = PermissionEvent(
            organization_id=org, subject_ref=subject_ref, kind=kind,
            actor_kind=actor.principal_kind, actor_ref=actor.subject_ref,
            occurred_at=datetime.now(UTC), detail=detail[:256])
        await self._store.append_event(event)
        await self._sink.publish(event)

    # -- grant lifecycle ---------------------------------------------------------

    async def request_grant(self, actor: PermissionActor, draft: GrantDraft,
                            *, bound_session_id: UUID | None = None) -> PermissionGrant:
        """Request a permission grant.

        Standard permissions activate immediately for an authorized manager.
        Privileged permissions enter PENDING_APPROVAL and require a different
        human with ``permissions.approve``.
        """
        self._require_manager(actor)
        # Grants are stored under the actor's organization; subject_ref is
        # resolved within that org at check time, so cross-tenant grants
        # cannot be created through this API.
        org = actor.organization_id
        if draft.permission not in ALL_PERMISSIONS:
            raise InvalidGrant(f"Unknown permission {draft.permission!r}")
        if draft.expires_at is not None:
            now = datetime.now(UTC)
            if draft.expires_at <= now:
                raise InvalidGrant("expires_at must be in the future")
            if draft.expires_at > now + MAX_GRANT_LIFETIME:
                raise InvalidGrant("expires_at exceeds maximum grant lifetime")
        if draft.session_bound and bound_session_id is None:
            raise InvalidGrant("session_bound grants require bound_session_id")

        privileged = draft.permission in PRIVILEGED_PERMISSIONS
        status = GrantStatus.PENDING_APPROVAL if privileged else GrantStatus.ACTIVE
        grant = PermissionGrant(
            grant_id=uuid4(), organization_id=org, subject_ref=draft.subject_ref,
            permission=draft.permission, resource_type=draft.resource_type,
            resource_id=draft.resource_id, action=draft.action,
            status=status, granted_by=actor.subject_ref,
            approved_by=None if privileged else actor.subject_ref,
            created_at=datetime.now(UTC), expires_at=draft.expires_at,
            session_bound=draft.session_bound, bound_session_id=bound_session_id,
        )
        await self._store.put_grant(grant)
        await self._emit(org, draft.subject_ref,
                         PermissionEventKind.GRANT_REQUESTED, actor,
                         detail=f"{draft.permission} status={status.value}")
        return grant

    async def approve_grant(self, actor: PermissionActor, org: UUID,
                            grant_id: UUID, *, approve: bool = True) -> PermissionGrant:
        """Approve or reject a pending privileged grant. Human only, and the
        approver must differ from the requester (no self-approval)."""
        self._require_manager(actor)
        if actor.principal_kind != "human":
            raise PermissionDenied("human_approval_required")
        if SCOPE_APPROVE not in actor.scopes:
            raise PermissionDenied("missing_approve_scope")
        self._require_org(actor, org)
        grant = await self._store.get_grant(org, grant_id)
        if grant is None:
            raise GrantNotFound(grant_id)
        if grant.status is not GrantStatus.PENDING_APPROVAL:
            raise InvalidGrant(f"Grant is {grant.status.value}, not pending")
        if grant.granted_by == actor.subject_ref:
            raise PermissionDenied("self_approval_forbidden")
        updated = grant.model_copy(update={
            "status": GrantStatus.ACTIVE if approve else GrantStatus.REVOKED,
            "approved_by": actor.subject_ref if approve else grant.approved_by,
            "revoked_at": None if approve else datetime.now(UTC),
            "revoke_reason": "" if approve else "rejected_at_approval",
            "version": grant.version + 1,
        })
        await self._store.put_grant(updated)
        await self._emit(org, grant.subject_ref,
                         PermissionEventKind.GRANT_APPROVED if approve
                         else PermissionEventKind.GRANT_REJECTED, actor,
                         detail=grant.permission)
        return updated

    async def revoke_grant(self, actor: PermissionActor, org: UUID,
                           grant_id: UUID, *, reason: str = "") -> PermissionGrant:
        self._require_manager(actor)
        self._require_org(actor, org)
        grant = await self._store.get_grant(org, grant_id)
        if grant is None:
            raise GrantNotFound(grant_id)
        if grant.status in (GrantStatus.REVOKED, GrantStatus.EXPIRED):
            raise InvalidGrant(f"Grant already {grant.status.value}")
        # The grant's subject cannot revoke through an agent actor anyway
        # (agents are barred from management); humans/services may revoke any.
        updated = grant.model_copy(update={
            "status": GrantStatus.REVOKED, "revoked_at": datetime.now(UTC),
            "revoke_reason": reason[:256], "version": grant.version + 1})
        await self._store.put_grant(updated)
        await self._emit(org, grant.subject_ref,
                         PermissionEventKind.GRANT_REVOKED, actor,
                         detail=f"{grant.permission} {reason}"[:256])
        # Version bump via put_grant already invalidated cached decisions.
        return updated

    async def expire_due(self, now: datetime | None = None) -> list[PermissionGrant]:
        """System sweep: mark grants past expires_at as EXPIRED."""
        now = now or datetime.now(UTC)
        expired: list[PermissionGrant] = []
        for org in await self._orgs():
            for subject in await self._store.list_subjects(org):
                for grant in await self._store.grants_for(org, subject):
                    if (grant.status is GrantStatus.ACTIVE and grant.expires_at is not None
                            and grant.expires_at <= now):
                        updated = grant.model_copy(update={
                            "status": GrantStatus.EXPIRED,
                            "version": grant.version + 1})
                        await self._store.put_grant(updated)
                        await self._emit(org, subject,
                                         PermissionEventKind.GRANT_EXPIRED,
                                         _SystemActor(org), detail=grant.permission)
                        expired.append(updated)
        return expired

    async def _orgs(self) -> set[UUID]:
        # Derive orgs from events/grants via list_subjects is per-org; stores
        # expose subjects per org only. Track orgs seen in events instead.
        orgs = set()
        # InMemory store keeps events per org; use a lightweight scan.
        for event in getattr(self._store, "_events", []):
            orgs.add(event.organization_id)
        for (org, _grant_id) in getattr(self._store, "_grants", {}):
            orgs.add(org)
        return orgs

    # -- restrictions -------------------------------------------------------------

    async def add_restriction(self, actor: PermissionActor, org: UUID,
                              subject_ref: UUID, permission: str, *,
                              resource_type: str | None = None,
                              resource_id: str | None = None,
                              action: str | None = None,
                              reason: str = "") -> PermissionRestriction:
        self._require_manager(actor)
        self._require_org(actor, org)
        if permission not in ALL_PERMISSIONS:
            raise InvalidGrant(f"Unknown permission {permission!r}")
        restriction = PermissionRestriction(
            restriction_id=uuid4(), organization_id=org, subject_ref=subject_ref,
            permission=permission, resource_type=resource_type,
            resource_id=resource_id, action=action, reason=reason[:256],
            created_by=actor.subject_ref, created_at=datetime.now(UTC))
        await self._store.put_restriction(restriction)
        await self._emit(org, subject_ref, PermissionEventKind.RESTRICTION_ADDED,
                         actor, detail=f"{permission} {reason}"[:256])
        return restriction

    async def lift_restriction(self, actor: PermissionActor, org: UUID,
                               restriction_id: UUID) -> PermissionRestriction:
        self._require_manager(actor)
        self._require_org(actor, org)
        found = None
        for subject in await self._store.list_subjects(org):
            for r in await self._store.restrictions_for(org, subject):
                if r.restriction_id == restriction_id:
                    found = r
                    break
            if found:
                break
        if found is None or not found.is_active():
            raise GrantNotFound(restriction_id)
        lifted = found.model_copy(update={"lifted_at": datetime.now(UTC)})
        await self._store.put_restriction(lifted)
        await self._emit(org, found.subject_ref,
                         PermissionEventKind.RESTRICTION_LIFTED, actor,
                         detail=found.permission)
        return lifted

    # -- inheritance -----------------------------------------------------------------

    async def add_inheritance(self, actor: PermissionActor, org: UUID,
                              child_ref: UUID, parent_ref: UUID) -> InheritanceLink:
        """child inherits parent's grants. Cycle-checked, depth-bounded."""
        self._require_manager(actor)
        self._require_org(actor, org)
        if child_ref == parent_ref:
            raise InvalidGrant("self_inheritance")
        # Cycle check: parent must not already inherit from child.
        chain, _ = await self._controller._inheritance_chain(org, parent_ref)
        if child_ref in chain:
            raise InvalidGrant("inheritance_cycle")
        link = InheritanceLink(
            organization_id=org, child_ref=child_ref, parent_ref=parent_ref,
            created_by=actor.subject_ref, created_at=datetime.now(UTC))
        await self._store.add_inheritance(link)
        await self._emit(org, child_ref, PermissionEventKind.INHERITANCE_ADDED,
                         actor, detail=f"{child_ref}<-{parent_ref}")
        return link

    async def remove_inheritance(self, actor: PermissionActor, org: UUID,
                                 child_ref: UUID, parent_ref: UUID) -> bool:
        self._require_manager(actor)
        self._require_org(actor, org)
        removed = await self._store.remove_inheritance(org, child_ref, parent_ref)
        if removed:
            await self._emit(org, child_ref,
                             PermissionEventKind.INHERITANCE_REMOVED, actor)
        return removed

    # -- queries -----------------------------------------------------------------------

    async def check(self, org: UUID, subject_ref: UUID, permission: str,
                    resource_type: str | None = None, resource_id: str | None = None,
                    action: str | None = None, session_id: UUID | None = None,
                    *, use_cache: bool = True):
        return await self._controller.check(
            org, subject_ref, permission, resource_type, resource_id,
            action, session_id, use_cache=use_cache)

    async def grants_for(self, org: UUID, subject_ref: UUID) -> list[PermissionGrant]:
        return await self._store.grants_for(org, subject_ref)

    async def history(self, org: UUID, subject_ref: UUID | None = None
                      ) -> list[PermissionEvent]:
        return await self._store.events_for(org, subject_ref)

    async def effective(self, org: UUID, subject_ref: UUID):
        return await self._controller.effective_grants(org, subject_ref)


class _SystemActor:
    principal_kind = "system"

    def __init__(self, organization_id: UUID) -> None:
        self.organization_id = organization_id
        self.subject_ref = UUID(int=0)
        self.agent_ref = None
        self.scopes = frozenset()
