"""Approved MCP tool registry: metadata, lifecycle, org isolation, history.

Tool descriptions and schemas are *data*, never instructions. A registered
tool gains no authority by existing — every invocation is independently
authorized by the gateway. Only ACTIVE tools may execute.
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

MAX_TOOLS_PER_ORG = 256
MAX_SCHEMA_BYTES = 64 * 1024
MAX_DESCRIPTION = 1024

MCP_SPEC_VERSION = "2025-06-18"  # JSON-RPC 2.0 tool model we interoperate with


class ToolStatus(str, Enum):
    REGISTERED = "registered"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class RiskClass(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Risk classes that always require human approval before execution.
APPROVAL_RISK_CLASSES = frozenset({RiskClass.HIGH, RiskClass.CRITICAL})
EXECUTABLE_STATES = frozenset({ToolStatus.ACTIVE})


class ToolRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tool_ref: UUID
    organization_id: UUID
    name: str = Field(min_length=1, max_length=128,
                      pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.\-]*$")
    version: str = Field(min_length=1, max_length=32)
    description: str = Field(default="", max_length=MAX_DESCRIPTION)
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    output_schema: dict[str, Any] | None = None
    risk_class: RiskClass = RiskClass.LOW
    requires_approval: bool = False
    status: ToolStatus = ToolStatus.REGISTERED
    rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    max_output_bytes: int = Field(default=1 << 20, ge=1024, le=64 << 20)
    registered_by: UUID
    registered_at: datetime
    activated_at: datetime | None = None
    suspended_at: datetime | None = None
    revoked_at: datetime | None = None
    record_version: int = Field(default=1, ge=1)


class ToolEventKind(str, Enum):
    REGISTERED = "mcp.tool.registered"
    ACTIVATED = "mcp.tool.activated"
    SUSPENDED = "mcp.tool.suspended"
    REINSTATED = "mcp.tool.reinstated"
    REVOKED = "mcp.tool.revoked"


class ToolEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    tool_ref: UUID
    kind: ToolEventKind
    actor_kind: str
    actor_ref: UUID
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class ToolEventSink(Protocol):
    async def publish(self, event: ToolEvent) -> None: ...


class NullToolEventSink:
    async def publish(self, event: ToolEvent) -> None:
        return None


class ToolStore(Protocol):
    async def put(self, tool: ToolRecord) -> None: ...
    async def get(self, org: UUID, tool_ref: UUID) -> ToolRecord | None: ...
    async def get_by_name(self, org: UUID, name: str) -> ToolRecord | None: ...
    async def list(self, org: UUID) -> list[ToolRecord]: ...
    async def append_event(self, event: ToolEvent) -> None: ...
    async def events_for(self, org: UUID, tool_ref: UUID | None) -> list[ToolEvent]: ...


class InMemoryToolStore:
    def __init__(self) -> None:
        self._tools: dict[tuple[UUID, UUID], ToolRecord] = {}
        self._events: list[ToolEvent] = []

    async def put(self, tool: ToolRecord) -> None:
        existing = self._tools.get((tool.organization_id, tool.tool_ref))
        if existing is not None and existing.record_version != tool.record_version - 1:
            from security.mcp_gateway.gateway import ToolConflict
            raise ToolConflict(tool.tool_ref)
        self._tools[(tool.organization_id, tool.tool_ref)] = tool

    async def get(self, org: UUID, tool_ref: UUID) -> ToolRecord | None:
        return self._tools.get((org, tool_ref))

    async def get_by_name(self, org: UUID, name: str) -> ToolRecord | None:
        for (o, _), t in self._tools.items():
            if o == org and t.name == name:
                return t
        return None

    async def list(self, org: UUID) -> list[ToolRecord]:
        return [t for (o, _), t in self._tools.items() if o == org]

    async def append_event(self, event: ToolEvent) -> None:
        self._events.append(event)

    async def events_for(self, org: UUID, tool_ref: UUID | None) -> list[ToolEvent]:
        return sorted((e for e in self._events if e.organization_id == org
                       and (tool_ref is None or e.tool_ref == tool_ref)),
                      key=lambda e: e.occurred_at)


class ToolRegistry:
    """Org-scoped tool lifecycle. Registration never implies authorization."""

    def __init__(self, store: ToolStore | None = None,
                 sink: ToolEventSink | None = None) -> None:
        self._store = store if store is not None else InMemoryToolStore()
        self._sink = sink if sink is not None else NullToolEventSink()

    @property
    def store(self) -> ToolStore:
        return self._store

    async def _emit(self, tool: ToolRecord, kind: ToolEventKind,
                    actor: ToolActor, detail: str = "") -> None:
        event = ToolEvent(organization_id=tool.organization_id,
                          tool_ref=tool.tool_ref, kind=kind,
                          actor_kind=actor.principal_kind, actor_ref=actor.subject_ref,
                          occurred_at=datetime.now(UTC), detail=detail[:256])
        await self._store.append_event(event)
        await self._sink.publish(event)

    async def register(self, actor: ToolActor, *, name: str, version: str,
                       description: str = "", input_schema: dict | None = None,
                       output_schema: dict | None = None,
                       risk_class: RiskClass = RiskClass.LOW,
                       requires_approval: bool = False,
                       rate_limit_per_minute: int = 60,
                       timeout_seconds: float = 5.0,
                       max_output_bytes: int = 1 << 20) -> ToolRecord:
        from security.mcp_gateway.gateway import ToolRegistryError, ToolValidationFailed
        if actor.principal_kind == "agent":
            raise ToolRegistryError("agent_registration_forbidden")
        if "mcp.register" not in actor.scopes:
            raise ToolRegistryError("missing_register_scope")
        org = actor.organization_id
        if len(await self._store.list(org)) >= MAX_TOOLS_PER_ORG:
            raise ToolRegistryError("tool_limit_reached")
        if await self._store.get_by_name(org, name) is not None:
            raise ToolRegistryError("duplicate_tool_name")
        import json as _json
        for schema in (input_schema or {}, output_schema or {}):
            if _json.dumps(schema).encode().__len__() > MAX_SCHEMA_BYTES:
                raise ToolValidationFailed("schema_too_large")
        now = datetime.now(UTC)
        record = ToolRecord(
            tool_ref=uuid4(), organization_id=org, name=name, version=version,
            description=description[:MAX_DESCRIPTION],
            input_schema=input_schema or {"type": "object"},
            output_schema=output_schema, risk_class=risk_class,
            requires_approval=requires_approval or risk_class in APPROVAL_RISK_CLASSES,
            status=ToolStatus.REGISTERED, rate_limit_per_minute=rate_limit_per_minute,
            timeout_seconds=timeout_seconds, max_output_bytes=max_output_bytes,
            registered_by=actor.subject_ref, registered_at=now)
        await self._store.put(record)
        await self._emit(record, ToolEventKind.REGISTERED, actor)
        return record

    async def _transition(self, actor: ToolActor, tool_ref: UUID,
                          target: ToolStatus, kind: ToolEventKind,
                          *, require: frozenset[ToolStatus],
                          scope: str, detail: str = "") -> ToolRecord:
        from security.mcp_gateway.gateway import ToolNotFound, ToolRegistryError
        if actor.principal_kind == "agent":
            raise ToolRegistryError("agent_lifecycle_forbidden")
        if scope not in actor.scopes:
            raise ToolRegistryError("missing_scope")
        tool = await self._store.get(actor.organization_id, tool_ref)
        if tool is None:
            raise ToolNotFound(tool_ref)
        if tool.status not in require:
            raise ToolRegistryError(f"invalid_transition:{tool.status.value}")
        now = datetime.now(UTC)
        updates: dict[str, object] = {
            "status": target, "record_version": tool.record_version + 1}
        if target is ToolStatus.ACTIVE:
            updates["activated_at"] = now
        elif target is ToolStatus.SUSPENDED:
            updates["suspended_at"] = now
        elif target is ToolStatus.REVOKED:
            updates["revoked_at"] = now
        updated = tool.model_copy(update=updates)
        await self._store.put(updated)
        await self._emit(updated, kind, actor, detail)
        return updated

    async def activate(self, actor: ToolActor, tool_ref: UUID) -> ToolRecord:
        return await self._transition(actor, tool_ref, ToolStatus.ACTIVE,
                                      ToolEventKind.ACTIVATED,
                                      require=frozenset({ToolStatus.REGISTERED,
                                                         ToolStatus.SUSPENDED}),
                                      scope="mcp.admin")

    async def suspend(self, actor: ToolActor, tool_ref: UUID, *, reason: str = ""
                      ) -> ToolRecord:
        """Human-controlled suspension of a tool."""
        from security.mcp_gateway.gateway import ToolRegistryError
        if actor.principal_kind != "human":
            raise ToolRegistryError("human_actor_required")
        return await self._transition(actor, tool_ref, ToolStatus.SUSPENDED,
                                      ToolEventKind.SUSPENDED,
                                      require=frozenset({ToolStatus.ACTIVE}),
                                      scope="mcp.admin", detail=reason[:256])

    async def reinstate(self, actor: ToolActor, tool_ref: UUID) -> ToolRecord:
        from security.mcp_gateway.gateway import ToolRegistryError
        if actor.principal_kind != "human":
            raise ToolRegistryError("human_actor_required")
        return await self._transition(actor, tool_ref, ToolStatus.ACTIVE,
                                      ToolEventKind.REINSTATED,
                                      require=frozenset({ToolStatus.SUSPENDED}),
                                      scope="mcp.admin")

    async def revoke(self, actor: ToolActor, tool_ref: UUID, *, reason: str = ""
                     ) -> ToolRecord:
        """Terminal revocation from any non-terminal state."""
        from security.mcp_gateway.gateway import ToolNotFound, ToolRegistryError
        if actor.principal_kind == "agent":
            raise ToolRegistryError("agent_lifecycle_forbidden")
        if "mcp.admin" not in actor.scopes:
            raise ToolRegistryError("missing_scope")
        tool = await self._store.get(actor.organization_id, tool_ref)
        if tool is None:
            raise ToolNotFound(tool_ref)
        if tool.status is ToolStatus.REVOKED:
            raise ToolRegistryError("already_revoked")
        updated = tool.model_copy(update={
            "status": ToolStatus.REVOKED, "revoked_at": datetime.now(UTC),
            "record_version": tool.record_version + 1})
        await self._store.put(updated)
        await self._emit(updated, ToolEventKind.REVOKED, actor, reason[:256])
        return updated

    async def get(self, org: UUID, tool_ref: UUID) -> ToolRecord | None:
        return await self._store.get(org, tool_ref)

    async def require(self, org: UUID, tool_ref: UUID) -> ToolRecord:
        from security.mcp_gateway.gateway import ToolNotFound
        tool = await self._store.get(org, tool_ref)
        if tool is None:
            raise ToolNotFound(tool_ref)
        return tool

    async def list(self, org: UUID) -> list[ToolRecord]:
        return await self._store.list(org)

    async def history(self, org: UUID, tool_ref: UUID | None = None
                      ) -> list[ToolEvent]:
        return await self._store.events_for(org, tool_ref)


class ToolActor(Protocol):
    subject_ref: UUID
    organization_id: UUID
    principal_kind: str
    scopes: frozenset[str]
