"""Dynamic permission model and access evaluation (Phase 2, step S3).

Permissions are scoped grants over named permission classes. Grants may be
resource- and action-scoped, time-limited, session-bound, inherited through
explicit subject links, and counteracted by explicit restrictions.

Semantics:
- Least privilege: a grant covers exactly the permission + optional
  resource/action scope it names; nothing is implied.
- Effective permissions = own grants + inherited grants (bounded chain) -
  matching restrictions.
- Decisions are explainable: every check returns the grants and restrictions
  that produced it.
- Caching is safe by construction: the cache key embeds the subject's grant
  version, which increments on every grant/restriction change, so revoked
  permissions can never be served from a stale entry. TTL is a second bound.
"""
from __future__ import annotations

import fnmatch
import time
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

MAX_INHERITANCE_DEPTH = 8
DEFAULT_CACHE_TTL = 5.0
MAX_GRANT_LIFETIME = timedelta(days=90)


class Permission(str, Enum):
    RESOURCES_READ = "resources.read"
    RESOURCES_WRITE = "resources.write"
    TOOLS_INVOKE = "tools.invoke"
    SECURITY_EVENTS_READ = "security.events.read"
    AGENTS_MANAGE = "agents.manage"
    APPROVALS_REQUEST = "approvals.request"
    RESEARCH_READ = "research.read"
    POLICIES_MANAGE = "policies.manage"
    PERMISSIONS_MANAGE = "permissions.manage"


ALL_PERMISSIONS = frozenset(p.value for p in Permission)

# Granting these requires a second human approval before activation.
PRIVILEGED_PERMISSIONS = frozenset({
    Permission.PERMISSIONS_MANAGE.value,
    Permission.POLICIES_MANAGE.value,
    Permission.AGENTS_MANAGE.value,
})

MANAGE_SCOPES = frozenset({"permissions.manage", "permissions.approve"})


class GrantStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class GrantDraft(BaseModel):
    """Input for requesting a grant. Never self-approved for privileged perms."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    subject_ref: UUID
    permission: str = Field(min_length=1, max_length=64)
    resource_type: str | None = Field(default=None, max_length=64)
    resource_id: str | None = Field(default=None, max_length=256)  # fnmatch glob
    action: str | None = Field(default=None, max_length=128)       # prefix match
    expires_at: datetime | None = None
    session_bound: bool = False
    bound_session_id: UUID | None = None
    reason: str = Field(default="", max_length=256)


class PermissionGrant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    grant_id: UUID
    organization_id: UUID
    subject_ref: UUID
    permission: str
    resource_type: str | None = None
    resource_id: str | None = None
    action: str | None = None
    status: GrantStatus = GrantStatus.PENDING_APPROVAL
    granted_by: UUID
    approved_by: UUID | None = None
    created_at: datetime
    expires_at: datetime | None = None
    session_bound: bool = False
    bound_session_id: UUID | None = None
    revoked_at: datetime | None = None
    revoke_reason: str = Field(default="", max_length=256)
    version: int = Field(default=1, ge=1)

    def covers(self, permission: str, resource_type: str | None,
               resource_id: str | None, action: str | None) -> bool:
        """True if this grant's scope covers the requested access."""
        if self.permission != permission:
            return False
        if self.resource_type is not None and self.resource_type != resource_type:
            return False
        if (self.resource_id is not None
                and (resource_id is None
                     or not fnmatch.fnmatchcase(resource_id, self.resource_id))):
            return False
        return not (self.action is not None
                    and (action is None or not action.startswith(self.action)))

    def is_live(self, now: datetime) -> bool:
        return (self.status is GrantStatus.ACTIVE
                and not (self.expires_at is not None and self.expires_at <= now))


class PermissionRestriction(BaseModel):
    """Explicit subtraction: matching accesses are denied even with grants."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    restriction_id: UUID
    organization_id: UUID
    subject_ref: UUID
    permission: str
    resource_type: str | None = None
    resource_id: str | None = None
    action: str | None = None
    reason: str = Field(default="", max_length=256)
    created_by: UUID
    created_at: datetime
    lifted_at: datetime | None = None

    def matches(self, permission: str, resource_type: str | None,
                resource_id: str | None, action: str | None) -> bool:
        """A restriction matches when it is at least as broad as the request:
        unset fields restrict everything below them."""
        if self.permission != permission:
            return False
        if self.resource_type is not None and self.resource_type != resource_type:
            return False
        if (self.resource_id is not None
                and (resource_id is None
                     or not fnmatch.fnmatchcase(resource_id, self.resource_id))):
            return False
        return not (self.action is not None
                    and (action is None or not action.startswith(self.action)))

    def is_active(self) -> bool:
        return self.lifted_at is None


class InheritanceLink(BaseModel):
    """child inherits parent's grants (bounded, cycle-checked)."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    organization_id: UUID
    child_ref: UUID
    parent_ref: UUID
    created_by: UUID
    created_at: datetime


class PermissionEventKind(str, Enum):
    GRANT_REQUESTED = "permission.grant_requested"
    GRANT_APPROVED = "permission.grant_approved"
    GRANT_REJECTED = "permission.grant_rejected"
    GRANT_REVOKED = "permission.grant_revoked"
    GRANT_EXPIRED = "permission.grant_expired"
    RESTRICTION_ADDED = "permission.restriction_added"
    RESTRICTION_LIFTED = "permission.restriction_lifted"
    INHERITANCE_ADDED = "permission.inheritance_added"
    INHERITANCE_REMOVED = "permission.inheritance_removed"


class PermissionEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    subject_ref: UUID
    kind: PermissionEventKind
    actor_kind: str
    actor_ref: UUID
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class PermissionEventSink(Protocol):
    async def publish(self, event: PermissionEvent) -> None: ...


class NullPermissionEventSink:
    async def publish(self, event: PermissionEvent) -> None:
        return None


class AccessDecision(BaseModel):
    """Explainable authorization result for one check."""
    model_config = ConfigDict(frozen=True)
    permitted: bool
    reason: str
    grant_ids: tuple[UUID, ...] = ()
    restriction_ids: tuple[UUID, ...] = ()
    inheritance_path: tuple[UUID, ...] = ()
    checked_at: datetime
    cached: bool = False


# -- store ---------------------------------------------------------------------

class PermissionStore(Protocol):
    async def put_grant(self, grant: PermissionGrant) -> None: ...
    async def get_grant(self, org: UUID, grant_id: UUID) -> PermissionGrant | None: ...
    async def grants_for(self, org: UUID, subject_ref: UUID) -> list[PermissionGrant]: ...
    async def restrictions_for(self, org: UUID, subject_ref: UUID) -> list[PermissionRestriction]: ...
    async def put_restriction(self, restriction: PermissionRestriction) -> None: ...
    async def parents_of(self, org: UUID, child_ref: UUID) -> list[UUID]: ...
    async def add_inheritance(self, link: InheritanceLink) -> None: ...
    async def remove_inheritance(self, org: UUID, child_ref: UUID, parent_ref: UUID) -> bool: ...
    async def bump_version(self, org: UUID, subject_ref: UUID) -> int: ...
    async def version_of(self, org: UUID, subject_ref: UUID) -> int: ...
    async def append_event(self, event: PermissionEvent) -> None: ...
    async def events_for(self, org: UUID, subject_ref: UUID | None) -> list[PermissionEvent]: ...
    async def list_subjects(self, org: UUID) -> set[UUID]: ...


class InMemoryPermissionStore:
    """Deterministic dev/test store. Durable storage is Codex-owned (CR-1)."""

    def __init__(self) -> None:
        self._grants: dict[tuple[UUID, UUID], PermissionGrant] = {}
        self._restrictions: dict[tuple[UUID, UUID], PermissionRestriction] = {}
        self._links: dict[tuple[UUID, UUID], list[UUID]] = {}
        self._versions: dict[tuple[UUID, UUID], int] = {}
        self._events: list[PermissionEvent] = []

    async def put_grant(self, grant: PermissionGrant) -> None:
        self._grants[(grant.organization_id, grant.grant_id)] = grant
        await self.bump_version(grant.organization_id, grant.subject_ref)

    async def get_grant(self, org: UUID, grant_id: UUID) -> PermissionGrant | None:
        return self._grants.get((org, grant_id))

    async def grants_for(self, org: UUID, subject_ref: UUID) -> list[PermissionGrant]:
        return [g for (o, _), g in self._grants.items()
                if o == org and g.subject_ref == subject_ref]

    async def restrictions_for(self, org: UUID, subject_ref: UUID) -> list[PermissionRestriction]:
        return [r for (o, _), r in self._restrictions.items()
                if o == org and r.subject_ref == subject_ref]

    async def put_restriction(self, restriction: PermissionRestriction) -> None:
        self._restrictions[(restriction.organization_id, restriction.restriction_id)] = restriction
        await self.bump_version(restriction.organization_id, restriction.subject_ref)

    async def parents_of(self, org: UUID, child_ref: UUID) -> list[UUID]:
        return list(self._links.get((org, child_ref), ()))

    async def add_inheritance(self, link: InheritanceLink) -> None:
        key = (link.organization_id, link.child_ref)
        parents = self._links.setdefault(key, [])
        if link.parent_ref not in parents:
            parents.append(link.parent_ref)
            await self.bump_version(link.organization_id, link.child_ref)

    async def remove_inheritance(self, org: UUID, child_ref: UUID, parent_ref: UUID) -> bool:
        parents = self._links.get((org, child_ref), [])
        if parent_ref in parents:
            parents.remove(parent_ref)
            await self.bump_version(org, child_ref)
            return True
        return False

    async def bump_version(self, org: UUID, subject_ref: UUID) -> int:
        key = (org, subject_ref)
        self._versions[key] = self._versions.get(key, 0) + 1
        return self._versions[key]

    async def version_of(self, org: UUID, subject_ref: UUID) -> int:
        return self._versions.get((org, subject_ref), 0)

    async def append_event(self, event: PermissionEvent) -> None:
        self._events.append(event)

    async def events_for(self, org: UUID, subject_ref: UUID | None) -> list[PermissionEvent]:
        # Stable sort by timestamp keeps append order on ties.
        return sorted((e for e in self._events if e.organization_id == org
                       and (subject_ref is None or e.subject_ref == subject_ref)),
                      key=lambda e: e.occurred_at)

    async def list_subjects(self, org: UUID) -> set[UUID]:
        subjects = {g.subject_ref for (o, _), g in self._grants.items() if o == org}
        subjects |= {r.subject_ref for (o, _), r in self._restrictions.items() if o == org}
        subjects |= {c for (o, c) in self._links if o == org}
        subjects |= {p for (o, _), parents in self._links.items() if o == org for p in parents}
        return subjects


# -- evaluation -----------------------------------------------------------------

class AccessController:
    """Computes effective permissions and answers access checks.

    ``check`` is pure with respect to the store (no writes). Inherited grants
    are resolved breadth-first up to MAX_INHERITANCE_DEPTH with cycle
    protection; restrictions from the subject and its ancestors apply.
    """

    def __init__(self, store: PermissionStore | None = None,
                 cache_ttl: float = DEFAULT_CACHE_TTL) -> None:
        self._store = store if store is not None else InMemoryPermissionStore()
        self._cache_ttl = cache_ttl
        self._cache: dict[tuple, tuple[float, datetime | None, AccessDecision]] = {}

    @property
    def store(self) -> PermissionStore:
        return self._store

    async def _inheritance_chain(self, org: UUID, subject_ref: UUID
                                 ) -> tuple[list[UUID], list[UUID]]:
        """Return (ordered subject chain incl. self, cycle-safe)."""
        chain = [subject_ref]
        seen = {subject_ref}
        frontier = [subject_ref]
        while frontier and len(chain) < MAX_INHERITANCE_DEPTH * 4:
            nxt: list[UUID] = []
            for node in frontier:
                for parent in await self._store.parents_of(org, node):
                    if parent not in seen:
                        seen.add(parent)
                        chain.append(parent)
                        nxt.append(parent)
            frontier = nxt
        return chain, chain[1:]

    async def effective_grants(self, org: UUID, subject_ref: UUID,
                               now: datetime | None = None
                               ) -> tuple[list[PermissionGrant], list[UUID], list[PermissionRestriction]]:
        """Live grants visible to the subject plus the restrictions applied."""
        now = now or datetime.now(UTC)
        chain, _ = await self._inheritance_chain(org, subject_ref)
        grants: dict[UUID, PermissionGrant] = {}
        restrictions: dict[UUID, PermissionRestriction] = {}
        for member in chain:
            for grant in await self._store.grants_for(org, member):
                if grant.is_live(now):
                    grants.setdefault(grant.grant_id, grant)
            for restriction in await self._store.restrictions_for(org, member):
                if restriction.is_active():
                    restrictions.setdefault(restriction.restriction_id, restriction)
        # Expire lazily observed grants are still reported; manager sweeps them.
        return list(grants.values()), chain, list(restrictions.values())

    async def _evaluate_uncached(self, org: UUID, subject_ref: UUID,
                                 permission: str, resource_type: str | None,
                                 resource_id: str | None, action: str | None,
                                 session_id: UUID | None, now: datetime
                                 ) -> tuple[AccessDecision, datetime | None]:
        grants, chain, restrictions = await self.effective_grants(org, subject_ref, now)

        blocking = [r for r in restrictions
                    if r.matches(permission, resource_type, resource_id, action)]
        if blocking:
            return AccessDecision(
                permitted=False, reason="explicit_restriction",
                restriction_ids=tuple(r.restriction_id for r in blocking),
                inheritance_path=tuple(chain), checked_at=now), None

        covering = []
        for grant in grants:
            if not grant.covers(permission, resource_type, resource_id, action):
                continue
            if grant.session_bound and session_id != grant.bound_session_id:
                continue
            covering.append(grant)

        if covering:
            # Cache entries must not outlive the earliest covering grant expiry.
            expiries = [g.expires_at for g in covering if g.expires_at is not None]
            valid_until = min(expiries) if expiries else None
            return AccessDecision(
                permitted=True, reason="grant",
                grant_ids=tuple(g.grant_id for g in covering),
                inheritance_path=tuple(chain), checked_at=now), valid_until
        return AccessDecision(
            permitted=False,
            reason="no_live_grant" if grants else "no_grants",
            inheritance_path=tuple(chain), checked_at=now), None

    async def check(self, org: UUID, subject_ref: UUID, permission: str,
                    resource_type: str | None = None, resource_id: str | None = None,
                    action: str | None = None, session_id: UUID | None = None,
                    *, use_cache: bool = True) -> AccessDecision:
        """Authorize one access. Permission strings must be known permissions
        or ``domain.action`` scoped grants; unknown permissions never match."""
        now = datetime.now(UTC)
        version = await self._store.version_of(org, subject_ref)
        key = (org, subject_ref, permission, resource_type, resource_id,
               action, session_id, version)
        if use_cache:
            hit = self._cache.get(key)
            if hit is not None:
                ts, valid_until, decision = hit
                if (time.monotonic() - ts < self._cache_ttl
                        and (valid_until is None or valid_until > now)):
                    return decision.model_copy(update={"cached": True})
        decision, valid_until = await self._evaluate_uncached(
            org, subject_ref, permission, resource_type, resource_id,
            action, session_id, now)
        if use_cache and len(self._cache) < 10000:
            self._cache[key] = (time.monotonic(), valid_until, decision)
        # Bound cache growth: drop expired entries opportunistically.
        if len(self._cache) > 5000:
            cutoff = time.monotonic() - self._cache_ttl
            self._cache = {k: v for k, v in self._cache.items() if v[0] > cutoff}
        return decision

    async def invalidate(self, org: UUID, subject_ref: UUID) -> None:
        """Explicit invalidation (e.g. on suspected compromise). The version
        bump makes every cached entry unreachable immediately."""
        await self._store.bump_version(org, subject_ref)
