"""AI agent identity registry: lifecycle, ownership, capabilities, history.

Owns the authoritative record of which AI agents exist, which organization
they belong to, who owns them, which capabilities they *declare*, which
credential references are bound, and every lifecycle transition. This module
never stores credential material — only opaque references and fingerprints —
and it never grants permissions: capability declarations and lifecycle state
are evidence consumed by the policy engine, not authorization.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class AgentState(str, Enum):
    REGISTERED = "registered"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    EXPIRED = "expired"


TERMINAL_STATES = frozenset({AgentState.REVOKED, AgentState.EXPIRED})
AUTHENTICATABLE_STATES = frozenset({AgentState.ACTIVE})

# Capability declarations use a dotted namespace (e.g. "tools.read").
CAPABILITY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+){0,4}$")
MAX_DECLARED_CAPABILITIES = 64

# Namespaces that manage identity, policy, approvals, audit or sessions are
# privileged. An agent may never declare them for itself; only the policy
# engine may grant such powers through its own reviewed policy packs.
PRIVILEGED_CAPABILITY_PREFIXES = (
    "admin.",
    "identity.",
    "policy.",
    "approval.",
    "audit.",
    "session.",
    "agents.",
)

MAX_AGENT_LIFETIME = timedelta(days=365)
DEFAULT_CREDENTIAL_OVERLAP = timedelta(minutes=15)

SCOPE_REGISTER = "agents.register"
SCOPE_LIFECYCLE = "agents.lifecycle"
SCOPE_SUSPEND = "agents.suspend"
SCOPE_CREDENTIALS = "agents.credentials"
SCOPE_READ = "agents.read"


class RegistryError(Exception):
    """Base class for registry failures. ``reason`` is a stable error code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class AgentNotFound(RegistryError):
    def __init__(self, agent_ref: UUID) -> None:
        super().__init__("agent_not_found", f"Unknown agent {agent_ref}")


class StateConflict(RegistryError):
    def __init__(self, agent_ref: UUID, state: AgentState, attempted: str) -> None:
        super().__init__(
            "state_conflict",
            f"Agent {agent_ref} is {state.value}; cannot {attempted}",
        )


class PermissionDenied(RegistryError):
    def __init__(self, scope: str) -> None:
        super().__init__("permission_denied", f"Missing required scope {scope}")


class InvalidDeclaration(RegistryError):
    def __init__(self, detail: str) -> None:
        super().__init__("invalid_declaration", detail)


class IdentityEventKind(str, Enum):
    REGISTERED = "agent.registered"
    ACTIVATED = "agent.activated"
    SUSPENDED = "agent.suspended"
    REINSTATED = "agent.reinstated"
    REVOKED = "agent.revoked"
    DEREGISTERED = "agent.deregistered"
    EXPIRED = "agent.expired"
    CAPABILITIES_DECLARED = "agent.capabilities_declared"
    CREDENTIAL_ADDED = "agent.credential_added"
    CREDENTIAL_RETIRED = "agent.credential_retired"
    CREDENTIAL_ROTATED = "agent.credential_rotated"
    SESSION_OPENED = "session.opened"
    SESSION_REVOKED = "session.revoked"
    SESSION_EXPIRED = "session.expired"


class IdentityEvent(BaseModel):
    """Minimized, publishable identity lifecycle record. No secrets or payloads."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    agent_ref: UUID | None = None
    session_ref: UUID | None = None
    kind: IdentityEventKind
    actor_kind: Literal["human", "service", "system", "agent"]
    actor_ref: UUID
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class IdentityEventSink(Protocol):
    async def publish(self, event: IdentityEvent) -> None: ...


class NullIdentityEventSink:
    """Explicit no-op sink for compositions that handle events elsewhere."""

    async def publish(self, event: IdentityEvent) -> None:
        return None


class CredentialStatus(str, Enum):
    ACTIVE = "active"
    RETIRED = "retired"      # overlap window: still verifiable until overlap_until
    REVOKED = "revoked"      # never verifiable again


class CredentialBinding(BaseModel):
    """Opaque reference to a credential/key. Stores fingerprints only."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    credential_ref: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(min_length=16, max_length=128)  # e.g. sha256 thumbprint
    agent_ref: UUID
    organization_id: UUID
    status: CredentialStatus = CredentialStatus.ACTIVE
    created_at: datetime
    retired_at: datetime | None = None
    overlap_until: datetime | None = None
    rotated_to: str | None = None


class AgentRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent_ref: UUID
    organization_id: UUID
    owner_ref: UUID            # human or service principal accountable for the agent
    owner_kind: Literal["human", "service"]
    display_name: str = Field(min_length=1, max_length=128)
    declared_capabilities: frozenset[str] = frozenset()
    state: AgentState = AgentState.REGISTERED
    credential_refs: tuple[str, ...] = ()
    registered_by: UUID
    registered_at: datetime
    activated_at: datetime | None = None
    suspended_at: datetime | None = None
    suspended_reason: str = Field(default="", max_length=256)
    revoked_at: datetime | None = None
    expired_at: datetime | None = None
    not_after: datetime | None = None   # optional registrar-set lifetime bound
    version: int = Field(default=1, ge=1)


class LifecycleActor(Protocol):
    """Structural type for any verified principal performing lifecycle actions."""

    subject_ref: UUID
    organization_id: UUID
    principal_kind: str
    scopes: frozenset[str]
    agent_ref: UUID | None


class AgentDraft(BaseModel):
    """Registration input. Agents cannot self-register: actor must be human/service."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    organization_id: UUID
    owner_ref: UUID
    owner_kind: Literal["human", "service"]
    display_name: str = Field(min_length=1, max_length=128)
    declared_capabilities: frozenset[str] = frozenset()
    not_after: datetime | None = None


class IdentityStore(Protocol):
    async def get_agent(self, organization_id: UUID, agent_ref: UUID) -> AgentRecord | None: ...
    async def put_agent(self, record: AgentRecord) -> None: ...
    async def list_agents(self, organization_id: UUID) -> list[AgentRecord]: ...
    async def append_event(self, event: IdentityEvent) -> None: ...
    async def events_for(self, organization_id: UUID, agent_ref: UUID | None) -> list[IdentityEvent]: ...
    async def put_credential(self, binding: CredentialBinding) -> None: ...
    async def get_credential(self, organization_id: UUID, credential_ref: str) -> CredentialBinding | None: ...
    async def credentials_for(self, organization_id: UUID, agent_ref: UUID) -> list[CredentialBinding]: ...
    async def list_organizations(self) -> set[UUID]: ...


class InMemoryIdentityStore:
    """Deterministic dev/test store. Production persistence is a contract
    change request (see security/docs/phase_02_architecture.md CR-1)."""

    def __init__(self) -> None:
        self._agents: dict[tuple[UUID, UUID], AgentRecord] = {}
        self._events: list[IdentityEvent] = []
        self._credentials: dict[tuple[UUID, str], CredentialBinding] = {}

    async def get_agent(self, organization_id: UUID, agent_ref: UUID) -> AgentRecord | None:
        return self._agents.get((organization_id, agent_ref))

    async def put_agent(self, record: AgentRecord) -> None:
        key = (record.organization_id, record.agent_ref)
        existing = self._agents.get(key)
        if existing is not None and existing.version != record.version - 1:
            raise StateConflict(record.agent_ref, existing.state, "concurrent_update")
        self._agents[key] = record

    async def list_agents(self, organization_id: UUID) -> list[AgentRecord]:
        return [r for (org, _), r in self._agents.items() if org == organization_id]

    async def append_event(self, event: IdentityEvent) -> None:
        self._events.append(event)

    async def events_for(self, organization_id: UUID, agent_ref: UUID | None) -> list[IdentityEvent]:
        return [e for e in self._events
                if e.organization_id == organization_id
                and (agent_ref is None or e.agent_ref == agent_ref)]

    async def put_credential(self, binding: CredentialBinding) -> None:
        self._credentials[(binding.organization_id, binding.credential_ref)] = binding

    async def get_credential(self, organization_id: UUID, credential_ref: str) -> CredentialBinding | None:
        return self._credentials.get((organization_id, credential_ref))

    async def credentials_for(self, organization_id: UUID, agent_ref: UUID) -> list[CredentialBinding]:
        return [b for (org, _), b in self._credentials.items()
                if org == organization_id and b.agent_ref == agent_ref]

    async def list_organizations(self) -> set[UUID]:
        return {org for (org, _) in self._agents} | {org for (org, _) in self._credentials}


def _now() -> datetime:
    return datetime.now(UTC)


def _require_scope(actor: LifecycleActor, scope: str) -> None:
    if scope not in actor.scopes:
        raise PermissionDenied(scope)


def _require_org(actor: LifecycleActor, organization_id: UUID) -> None:
    if actor.organization_id != organization_id:
        raise PermissionDenied(SCOPE_READ)


def _validate_capabilities(capabilities: frozenset[str]) -> None:
    if len(capabilities) > MAX_DECLARED_CAPABILITIES:
        raise InvalidDeclaration("Too many declared capabilities")
    for cap in capabilities:
        if not CAPABILITY_PATTERN.match(cap):
            raise InvalidDeclaration(f"Malformed capability {cap!r}")
        if cap.startswith(PRIVILEGED_CAPABILITY_PREFIXES):
            raise InvalidDeclaration(
                f"Capability {cap!r} is in a privileged namespace and cannot be self-declared"
            )


class AgentRegistry:
    """Org-scoped agent lifecycle authority. All mutations emit IdentityEvents."""

    def __init__(self, store: IdentityStore | None = None,
                 sink: IdentityEventSink | None = None) -> None:
        self._store = store if store is not None else InMemoryIdentityStore()
        self._sink = sink if sink is not None else NullIdentityEventSink()

    @property
    def store(self) -> IdentityStore:
        return self._store

    async def _emit(self, record_or_none: AgentRecord | None, kind: IdentityEventKind,
                    actor: LifecycleActor, *, agent_ref: UUID | None = None,
                    session_ref: UUID | None = None, detail: str = "") -> None:
        event = IdentityEvent(
            organization_id=actor.organization_id,
            agent_ref=agent_ref if agent_ref is not None else (record_or_none.agent_ref if record_or_none else None),
            session_ref=session_ref,
            kind=kind,
            actor_kind=actor.principal_kind,  # type: ignore[arg-type]
            actor_ref=actor.subject_ref,
            occurred_at=_now(),
            detail=detail[:256],
        )
        await self._store.append_event(event)
        await self._sink.publish(event)

    # -- registration -----------------------------------------------------

    async def register(self, actor: LifecycleActor, draft: AgentDraft) -> AgentRecord:
        """Register a new agent in REGISTERED state.

        Only human or service principals holding ``agents.register`` may
        register agents; agent principals can never self-register. The agent
        starts inactive and cannot declare privileged capabilities.
        """
        if actor.principal_kind == "agent":
            raise PermissionDenied(SCOPE_REGISTER)
        _require_scope(actor, SCOPE_REGISTER)
        _require_org(actor, draft.organization_id)
        _validate_capabilities(draft.declared_capabilities)
        if draft.not_after is not None:
            if draft.not_after <= _now():
                raise InvalidDeclaration("not_after must be in the future")
            if draft.not_after > _now() + MAX_AGENT_LIFETIME:
                raise InvalidDeclaration("not_after exceeds maximum agent lifetime")

        record = AgentRecord(
            agent_ref=uuid4(),
            organization_id=draft.organization_id,
            owner_ref=draft.owner_ref,
            owner_kind=draft.owner_kind,
            display_name=draft.display_name,
            declared_capabilities=draft.declared_capabilities,
            state=AgentState.REGISTERED,
            registered_by=actor.subject_ref,
            registered_at=_now(),
            not_after=draft.not_after,
        )
        await self._store.put_agent(record)
        await self._emit(record, IdentityEventKind.REGISTERED, actor)
        return record

    # -- lifecycle transitions --------------------------------------------

    async def _transition(self, actor: LifecycleActor, agent_ref: UUID,
                          target: AgentState, kind: IdentityEventKind,
                          *, require: frozenset[AgentState], scope: str,
                          detail: str = "", human_only: bool = False) -> AgentRecord:
        _require_scope(actor, scope)
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if human_only and actor.principal_kind != "human":
            raise PermissionDenied("human_actor_required")
        if agent.state not in require:
            raise StateConflict(agent_ref, agent.state, kind.value)
        now = _now()
        updates: dict[str, object] = {"state": target, "version": agent.version + 1}
        if target is AgentState.ACTIVE:
            updates["activated_at"] = now
        elif target is AgentState.SUSPENDED:
            updates["suspended_at"] = now
            updates["suspended_reason"] = detail[:256]
        elif target in TERMINAL_STATES:
            updates["revoked_at" if target is AgentState.REVOKED else "expired_at"] = now
        updated = agent.model_copy(update=updates)
        await self._store.put_agent(updated)
        await self._emit(updated, kind, actor, detail=detail)
        return updated

    async def activate(self, actor: LifecycleActor, agent_ref: UUID) -> AgentRecord:
        """REGISTERED -> ACTIVE. Requires agents.lifecycle scope."""
        return await self._transition(
            actor, agent_ref, AgentState.ACTIVE, IdentityEventKind.ACTIVATED,
            require=frozenset({AgentState.REGISTERED}), scope=SCOPE_LIFECYCLE)

    async def suspend(self, actor: LifecycleActor, agent_ref: UUID, *,
                      reason: str) -> AgentRecord:
        """ACTIVE/REGISTERED -> SUSPENDED. Human principals only."""
        return await self._transition(
            actor, agent_ref, AgentState.SUSPENDED, IdentityEventKind.SUSPENDED,
            require=frozenset({AgentState.REGISTERED, AgentState.ACTIVE}),
            scope=SCOPE_SUSPEND, detail=reason, human_only=True)

    async def reinstate(self, actor: LifecycleActor, agent_ref: UUID) -> AgentRecord:
        """SUSPENDED -> ACTIVE. Human principals only."""
        return await self._transition(
            actor, agent_ref, AgentState.ACTIVE, IdentityEventKind.REINSTATED,
            require=frozenset({AgentState.SUSPENDED}),
            scope=SCOPE_SUSPEND, human_only=True)

    async def revoke(self, actor: LifecycleActor, agent_ref: UUID, *,
                     reason: str = "") -> AgentRecord:
        """Any non-terminal state -> REVOKED (terminal)."""
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if agent.state in TERMINAL_STATES:
            raise StateConflict(agent_ref, agent.state, "revoke")
        if actor.subject_ref != agent.owner_ref:
            _require_scope(actor, SCOPE_LIFECYCLE)
        now = _now()
        updated = agent.model_copy(update={
            "state": AgentState.REVOKED, "revoked_at": now,
            "version": agent.version + 1,
        })
        await self._store.put_agent(updated)
        await self._emit(updated, IdentityEventKind.REVOKED, actor, detail=reason)
        # Retire every bound credential so verification fails immediately.
        for binding in await self._store.credentials_for(actor.organization_id, agent_ref):
            if binding.status is CredentialStatus.ACTIVE:
                await self._retire_credential(binding, CredentialStatus.REVOKED, now)
        return updated

    async def deregister(self, actor: LifecycleActor, agent_ref: UUID) -> AgentRecord:
        """Owner-initiated removal: REVOKED plus deregistered event."""
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        revoked = await self.revoke(actor, agent_ref, reason="deregistered")
        await self._emit(revoked, IdentityEventKind.DEREGISTERED, actor)
        return revoked

    async def expire_due(self, now: datetime | None = None) -> list[AgentRecord]:
        """System sweep: mark agents past ``not_after`` as EXPIRED (terminal)."""
        now = now or _now()
        expired: list[AgentRecord] = []
        for org in await self._store.list_organizations():
            for agent in await self._store.list_agents(org):
                if (agent.state not in TERMINAL_STATES and agent.not_after is not None
                        and agent.not_after <= now):
                    updated = agent.model_copy(update={
                        "state": AgentState.EXPIRED, "expired_at": now,
                        "version": agent.version + 1,
                    })
                    await self._store.put_agent(updated)
                    await self._emit(updated, IdentityEventKind.EXPIRED, _SystemActor(org))
                    expired.append(updated)
        return expired

    # -- capabilities ------------------------------------------------------

    async def declare_capabilities(self, actor: LifecycleActor, agent_ref: UUID,
                                   capabilities: frozenset[str]) -> AgentRecord:
        """Replace the agent's declared capability set.

        Only the agent owner or a principal with agents.lifecycle may change
        declarations. Declarations are evidence for the policy engine; this
        module grants nothing.
        """
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if agent.state in TERMINAL_STATES:
            raise StateConflict(agent_ref, agent.state, "declare_capabilities")
        if actor.subject_ref != agent.owner_ref and SCOPE_LIFECYCLE not in actor.scopes:
            raise PermissionDenied(SCOPE_LIFECYCLE)
        _validate_capabilities(capabilities)
        updated = agent.model_copy(update={
            "declared_capabilities": capabilities, "version": agent.version + 1,
        })
        await self._store.put_agent(updated)
        await self._emit(updated, IdentityEventKind.CAPABILITIES_DECLARED, actor,
                         detail=f"{len(capabilities)} capabilities")
        return updated

    # -- credentials --------------------------------------------------------

    async def bind_credential(self, actor: LifecycleActor, agent_ref: UUID,
                              credential_ref: str, fingerprint: str) -> CredentialBinding:
        """Bind a credential *reference* (never secret material) to an agent."""
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if agent.state in TERMINAL_STATES:
            raise StateConflict(agent_ref, agent.state, "bind_credential")
        if actor.subject_ref != agent.owner_ref and SCOPE_CREDENTIALS not in actor.scopes:
            raise PermissionDenied(SCOPE_CREDENTIALS)
        existing = await self._store.get_credential(actor.organization_id, credential_ref)
        if existing is not None:
            raise InvalidDeclaration(f"Credential reference {credential_ref!r} already bound")
        binding = CredentialBinding(
            credential_ref=credential_ref, fingerprint=fingerprint,
            agent_ref=agent_ref, organization_id=actor.organization_id,
            status=CredentialStatus.ACTIVE, created_at=_now(),
        )
        await self._store.put_credential(binding)
        updated = agent.model_copy(update={
            "credential_refs": (*agent.credential_refs, credential_ref),
            "version": agent.version + 1,
        })
        await self._store.put_agent(updated)
        await self._emit(updated, IdentityEventKind.CREDENTIAL_ADDED, actor,
                         detail=credential_ref[:64])
        return binding

    async def rotate_credential(self, actor: LifecycleActor, agent_ref: UUID,
                                old_ref: str, new_ref: str, new_fingerprint: str,
                                *, overlap: timedelta = DEFAULT_CREDENTIAL_OVERLAP
                                ) -> CredentialBinding:
        """Rotate a credential: bind the new reference, retire the old one with
        a bounded overlap window during which both may verify."""
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if agent.state in TERMINAL_STATES:
            raise StateConflict(agent_ref, agent.state, "rotate_credential")
        if actor.subject_ref != agent.owner_ref and SCOPE_CREDENTIALS not in actor.scopes:
            raise PermissionDenied(SCOPE_CREDENTIALS)
        old = await self._store.get_credential(actor.organization_id, old_ref)
        if old is None or old.agent_ref != agent_ref:
            raise AgentNotFound(old_ref)
        if old.status is not CredentialStatus.ACTIVE:
            raise StateConflict(agent_ref, agent.state, "rotate_inactive_credential")
        now = _now()
        retired = old.model_copy(update={
            "status": CredentialStatus.RETIRED, "retired_at": now,
            "overlap_until": now + overlap, "rotated_to": new_ref,
        })
        await self._store.put_credential(retired)
        new = await self.bind_credential(actor, agent_ref, new_ref, new_fingerprint)
        await self._emit(agent, IdentityEventKind.CREDENTIAL_ROTATED, actor,
                         detail=f"{old_ref[:64]}->{new_ref[:64]}")
        return new

    async def revoke_credential(self, actor: LifecycleActor, agent_ref: UUID,
                                credential_ref: str) -> CredentialBinding:
        agent = await self._store.get_agent(actor.organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        if actor.subject_ref != agent.owner_ref and SCOPE_CREDENTIALS not in actor.scopes:
            raise PermissionDenied(SCOPE_CREDENTIALS)
        binding = await self._store.get_credential(actor.organization_id, credential_ref)
        if binding is None or binding.agent_ref != agent_ref:
            raise AgentNotFound(credential_ref)
        return await self._retire_credential(binding, CredentialStatus.REVOKED, _now())

    async def _retire_credential(self, binding: CredentialBinding,
                                 status: CredentialStatus, now: datetime) -> CredentialBinding:
        updated = binding.model_copy(update={
            "status": status, "retired_at": now,
            "overlap_until": None if status is CredentialStatus.REVOKED else binding.overlap_until,
        })
        await self._store.put_credential(updated)
        await self._emit(None, IdentityEventKind.CREDENTIAL_RETIRED,
                         _SystemActor(binding.organization_id),
                         agent_ref=binding.agent_ref,
                         detail=f"{binding.credential_ref[:64]}:{status.value}")
        return updated

    # -- queries ------------------------------------------------------------

    async def get(self, organization_id: UUID, agent_ref: UUID) -> AgentRecord | None:
        return await self._store.get_agent(organization_id, agent_ref)

    async def require(self, organization_id: UUID, agent_ref: UUID) -> AgentRecord:
        agent = await self._store.get_agent(organization_id, agent_ref)
        if agent is None:
            raise AgentNotFound(agent_ref)
        return agent

    async def list(self, organization_id: UUID) -> list[AgentRecord]:
        return await self._store.list_agents(organization_id)

    async def history(self, organization_id: UUID, agent_ref: UUID) -> list[IdentityEvent]:
        """Full lifecycle/credential history for one agent, oldest first."""
        # Stable sort by timestamp: equal timestamps keep append order.
        return sorted(
            await self._store.events_for(organization_id, agent_ref),
            key=lambda e: e.occurred_at,
        )

    async def org_history(self, organization_id: UUID) -> list[IdentityEvent]:
        return sorted(
            await self._store.events_for(organization_id, None),
            key=lambda e: e.occurred_at,
        )

    async def credential_status(self, organization_id: UUID,
                                credential_ref: str) -> CredentialBinding | None:
        return await self._store.get_credential(organization_id, credential_ref)


class _SystemActor:
    """Internal actor for system-initiated transitions (e.g. expiry sweep)."""

    principal_kind = "system"

    def __init__(self, organization_id: UUID) -> None:
        self.organization_id = organization_id
        self.subject_ref = UUID(int=0)
        self.scopes = frozenset()
        self.agent_ref = None
