"""MCP security gateway: the defensive boundary for tool invocations.

Workflow (every step mandatory, fail closed):
  request -> identity -> tool lookup/status -> schema validation ->
  permission evaluation -> policy/approval -> authorized execution ->
  output validation -> audit event.

This service never executes arbitrary commands and never treats tool
descriptions, arguments or results as authorization instructions. Execution
goes through an injected ToolExecutor port; the shipped MockToolExecutor
provides harmless synthetic tools for development and tests only.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from security.mcp_gateway.authorization import McpDecision, ToolAuthorizer
from security.mcp_gateway.tool_registry import (
    ToolRecord,
    ToolRegistry,
    ToolStatus,
)
from security.mcp_gateway.tool_validator import ToolValidator


class McpError(Exception):
    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.message = message or reason


class ToolNotFound(McpError):
    def __init__(self, tool_ref: UUID) -> None:
        super().__init__("tool_not_found", f"Unknown tool {tool_ref}")


class ToolRegistryError(McpError):
    pass


class ToolConflict(McpError):
    def __init__(self, tool_ref: UUID) -> None:
        super().__init__("tool_conflict", f"Concurrent update on {tool_ref}")


class ToolValidationFailed(McpError):
    pass


class InvocationDenied(McpError):
    pass


class ApprovalRequired(McpError):
    def __init__(self, approval_ref: UUID | None = None) -> None:
        super().__init__("approval_required",
                         "Tool invocation requires human approval")
        self.approval_ref = approval_ref


class ServiceUnavailable(McpError):
    pass


class InvocationOutcome(str, Enum):
    COMPLETED = "completed"
    DENIED = "denied"
    APPROVAL_REQUIRED = "approval_required"
    FAILED = "failed"


class InvocationRecord(BaseModel):
    """Audit-safe invocation history. Hashed arguments, never raw payloads."""
    model_config = ConfigDict(frozen=True)
    invocation_id: UUID
    organization_id: UUID
    agent_ref: UUID
    tool_ref: UUID
    outcome: InvocationOutcome
    reason_codes: tuple[str, ...]
    arguments_sha256: str
    latency_ms: float = Field(ge=0)
    occurred_at: datetime
    approval_ref: UUID | None = None


class InvocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_ref: UUID
    arguments: dict[str, Any] | None = None
    session_id: UUID | None = None


class InvocationResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    invocation_id: UUID
    outcome: InvocationOutcome
    result: Any | None = None
    reason_codes: tuple[str, ...] = ()
    approval_ref: UUID | None = None
    latency_ms: float = Field(ge=0)


class IdentityPort(Protocol):
    async def verify(self, credential: str) -> Any: ...  # VerifiedPrincipal


class ApprovalPort(Protocol):
    """Requests a human approval bound to this invocation. Implemented by
    security/human_approval (S5); until then composition supplies an adapter
    that fails closed."""
    async def request(self, *, organization_id: UUID, agent_ref: UUID,
                      tool_ref: UUID, arguments_sha256: str,
                      reason: str) -> UUID: ...


class ToolExecutor(Protocol):
    """Executes an approved tool call. Implementations must be harmless,
    bounded and tenant-scoped. Never arbitrary command execution."""
    async def execute(self, tool: ToolRecord, arguments: dict[str, Any],
                      *, timeout_seconds: float) -> Any: ...


class MockToolExecutor:
    """Deterministic synthetic executor for development/tests.

    Provides a fixed set of harmless tools (echo, add, current_time_utc).
    Refuses any tool name outside the allowlist — it cannot run commands,
    open connections, or touch the filesystem.
    """

    ALLOWED = frozenset({"echo", "add", "current_time_utc", "synthetic.review"})

    async def execute(self, tool: ToolRecord, arguments: dict[str, Any],
                      *, timeout_seconds: float) -> Any:
        if tool.name not in self.ALLOWED:
            raise ServiceUnavailable("executor_tool_not_supported")
        if tool.name == "echo":
            return {"echo": arguments.get("text", "")}
        if tool.name == "add":
            return {"sum": arguments.get("a", 0) + arguments.get("b", 0)}
        if tool.name == "current_time_utc":
            return {"utc": datetime.now(UTC).isoformat()}
        return {"reviewed": True, "tool": tool.name}


class InvocationEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    agent_ref: UUID
    tool_ref: UUID
    invocation_id: UUID
    outcome: InvocationOutcome
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class InvocationEventSink(Protocol):
    async def publish(self, event: InvocationEvent) -> None: ...


class NullInvocationEventSink:
    async def publish(self, event: InvocationEvent) -> None:
        return None


class InvocationStore(Protocol):
    async def append(self, record: InvocationRecord) -> None: ...
    async def list_for_agent(self, org: UUID, agent_ref: UUID,
                             limit: int = 100) -> list[InvocationRecord]: ...
    async def get(self, org: UUID, invocation_id: UUID) -> InvocationRecord | None: ...


class InMemoryInvocationStore:
    def __init__(self) -> None:
        self._records: dict[tuple[UUID, UUID], InvocationRecord] = {}

    async def append(self, record: InvocationRecord) -> None:
        self._records[(record.organization_id, record.invocation_id)] = record

    async def list_for_agent(self, org: UUID, agent_ref: UUID,
                             limit: int = 100) -> list[InvocationRecord]:
        rows = [r for (o, _), r in self._records.items()
                if o == org and r.agent_ref == agent_ref]
        return sorted(rows, key=lambda r: r.occurred_at, reverse=True)[:limit]

    async def get(self, org: UUID, invocation_id: UUID) -> InvocationRecord | None:
        return self._records.get((org, invocation_id))


class RateLimiter:
    """Per-(org, agent, tool) sliding-window invocation limit."""

    def __init__(self) -> None:
        self._hits: dict[tuple[UUID, UUID, UUID], deque[float]] = defaultdict(deque)

    def allow(self, org: UUID, agent: UUID, tool: UUID, limit: int) -> bool:
        now = time.monotonic()
        window = self._hits[(org, agent, tool)]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True


class McpHealth(BaseModel):
    model_config = ConfigDict(frozen=True)
    registry_available: bool
    validator_available: bool
    executor_available: bool
    approval_port_available: bool
    healthy: bool
    mcp_spec_version: str
    checked_at: datetime


class McpGateway:
    """Orchestrates the defensive MCP invocation pipeline."""

    def __init__(self, *, registry: ToolRegistry | None = None,
                 authorizer: ToolAuthorizer | None = None,
                 validator: ToolValidator | None = None,
                 executor: ToolExecutor | None = None,
                 identity: IdentityPort | None = None,
                 approval: ApprovalPort | None = None,
                 invocation_store: InvocationStore | None = None,
                 invocation_sink: InvocationEventSink | None = None,
                 rate_limiter: RateLimiter | None = None,
                 max_invocations_per_agent_per_minute: int = 120) -> None:
        self._registry = registry if registry is not None else ToolRegistry()
        self._validator = validator if validator is not None else ToolValidator()
        self._executor = executor  # may be None -> unavailable
        self._identity = identity
        self._approval = approval
        self._store = invocation_store if invocation_store is not None else InMemoryInvocationStore()
        self._sink = invocation_sink if invocation_sink is not None else NullInvocationEventSink()
        self._limiter = rate_limiter if rate_limiter is not None else RateLimiter()
        self._agent_limit = max_invocations_per_agent_per_minute
        self._authorizer = authorizer  # required for invoke(); may be None -> deny

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    @property
    def store(self) -> InvocationStore:
        return self._store

    def _args_hash(self, arguments: Any) -> str:
        try:
            payload = json.dumps(arguments, sort_keys=True, default=str).encode()
        except (TypeError, ValueError):
            payload = b"<unserializable>"
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    async def _audit(self, org: UUID, agent: UUID, tool_ref: UUID,
                     invocation_id: UUID, outcome: InvocationOutcome,
                     record: InvocationRecord, detail: str = "") -> None:
        await self._store.append(record)
        await self._sink.publish(InvocationEvent(
            organization_id=org, agent_ref=agent, tool_ref=tool_ref,
            invocation_id=invocation_id, outcome=outcome,
            occurred_at=datetime.now(UTC), detail=detail[:256]))

    async def _deny(self, org: UUID, agent: UUID, tool_ref: UUID,
                    invocation_id: UUID, codes: tuple[str, ...],
                    args_hash: str, started: float,
                    approval_ref: UUID | None = None) -> InvocationResult:
        outcome = (InvocationOutcome.APPROVAL_REQUIRED
                   if "approval_required" in codes else InvocationOutcome.DENIED)
        record = InvocationRecord(
            invocation_id=invocation_id, organization_id=org, agent_ref=agent,
            tool_ref=tool_ref, outcome=outcome, reason_codes=codes,
            arguments_sha256=args_hash,
            latency_ms=(time.monotonic() - started) * 1000,
            occurred_at=datetime.now(UTC), approval_ref=approval_ref)
        await self._audit(org, agent, tool_ref, invocation_id, outcome, record)
        return InvocationResult(invocation_id=invocation_id, outcome=outcome,
                                reason_codes=codes, approval_ref=approval_ref,
                                latency_ms=record.latency_ms)

    async def invoke(self, credential: str, request: InvocationRequest
                     ) -> InvocationResult:
        """Full defensive pipeline. Never raises for policy outcomes — returns
        structured InvocationResult; raises only for malformed input."""
        started = time.monotonic()
        invocation_id = uuid4()
        request = InvocationRequest.model_validate(request)
        args_hash = self._args_hash(request.arguments)

        # 1. Identity verification (mandatory, fail closed).
        if self._identity is None:
            return await self._deny(UUID(int=0), UUID(int=0), request.tool_ref,
                                    invocation_id, ("identity_unavailable",),
                                    args_hash, started)
        try:
            principal = await self._identity.verify(credential)
        except Exception:  # noqa: BLE001 - any auth failure denies
            return await self._deny(UUID(int=0), UUID(int=0), request.tool_ref,
                                    invocation_id, ("unauthenticated",),
                                    args_hash, started)
        org = principal.organization_id
        agent = principal.agent_ref or principal.subject_ref
        if agent is None:
            return await self._deny(org, UUID(int=0), request.tool_ref,
                                    invocation_id, ("no_agent_identity",),
                                    args_hash, started)

        # 2. Tool lookup + org isolation + status.
        tool = await self._registry.get(org, request.tool_ref)
        if tool is None:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("tool_not_found",), args_hash, started)
        if tool.status is not ToolStatus.ACTIVE:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    (f"tool_{tool.status.value}",), args_hash, started)

        # 3. Invocation limits (per-tool sliding window + per-agent ceiling).
        if not self._limiter.allow(org, agent, request.tool_ref,
                                   tool.rate_limit_per_minute):
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("tool_rate_limited",), args_hash, started)
        agent_bucket = UUID(int=0)  # shared per-agent bucket key
        if not self._limiter.allow(org, agent, agent_bucket,
                                   self._agent_limit):
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("agent_rate_limited",), args_hash, started)

        # 4. Schema validation.
        try:
            self._validator.validate_arguments(tool, request.arguments)
        except ToolValidationFailed as exc:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    (exc.reason,), args_hash, started)

        # 5-6. Permission evaluation + policy decision.
        if self._authorizer is None:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("authorization_unavailable",), args_hash, started)
        auth = await self._authorizer.authorize(
            organization_id=org, agent_ref=agent, tool=tool,
            session_id=request.session_id)
        if auth.decision is McpDecision.DENY:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    auth.reason_codes, args_hash, started)
        if auth.decision is McpDecision.REQUIRE_APPROVAL:
            approval_ref = None
            if self._approval is not None:
                try:
                    approval_ref = await self._approval.request(
                        organization_id=org, agent_ref=agent, tool_ref=tool.tool_ref,
                        arguments_sha256=args_hash, reason=",".join(auth.reason_codes))
                except Exception:  # noqa: BLE001 - approval outage fails closed
                    return await self._deny(org, agent, request.tool_ref,
                                            invocation_id, ("approval_unavailable",),
                                            args_hash, started)
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("approval_required",), args_hash, started,
                                    approval_ref=approval_ref)
        if auth.decision is not McpDecision.ALLOW:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("authorization_unavailable",), args_hash, started)

        # 7. Authorized execution (bounded timeout, bounded output).
        if self._executor is None:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("executor_unavailable",), args_hash, started)
        try:
            async with asyncio.timeout(min(tool.timeout_seconds, 30.0)):
                result = await self._executor.execute(
                    tool, request.arguments or {},
                    timeout_seconds=tool.timeout_seconds)
        except TimeoutError:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("execution_timeout",), args_hash, started)
        except ServiceUnavailable:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("service_unavailable",), args_hash, started)
        except Exception:  # noqa: BLE001 - executor failure is contained
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    ("execution_failed",), args_hash, started)

        # 8. Response/output validation.
        try:
            self._validator.validate_result(tool, result)
        except ToolValidationFailed as exc:
            return await self._deny(org, agent, request.tool_ref, invocation_id,
                                    (exc.reason,), args_hash, started)

        # 9. Audit event.
        latency = (time.monotonic() - started) * 1000
        record = InvocationRecord(
            invocation_id=invocation_id, organization_id=org, agent_ref=agent,
            tool_ref=tool.tool_ref, outcome=InvocationOutcome.COMPLETED,
            reason_codes=("completed",), arguments_sha256=args_hash,
            latency_ms=latency, occurred_at=datetime.now(UTC))
        await self._audit(org, agent, tool.tool_ref, invocation_id,
                          InvocationOutcome.COMPLETED, record)
        return InvocationResult(invocation_id=invocation_id,
                                outcome=InvocationOutcome.COMPLETED,
                                result=result, reason_codes=("completed",),
                                latency_ms=latency)

    # -- review submission (contract mcp.submit) ---------------------------------

    async def submit_review(self, credential: str, tool_ref: UUID,
                            evidence_ref: UUID) -> dict[str, Any]:
        """Review-submission path for POST /api/v1/mcp (DomainService port).

        Verifies identity, validates the tool exists in the caller's tenant,
        records a review-submission receipt. This NEVER executes the tool and
        NEVER grants authorization — review is a separate human workflow.
        """
        if self._identity is None:
            raise ServiceUnavailable("identity_unavailable")
        try:
            principal = await self._identity.verify(credential)
        except Exception:  # noqa: BLE001
            raise InvocationDenied("unauthenticated") from None
        org = principal.organization_id
        tool = await self._registry.get(org, tool_ref)
        if tool is None:
            raise ToolNotFound(tool_ref)
        # Audit the review submission itself.
        invocation_id = uuid4()
        record = InvocationRecord(
            invocation_id=invocation_id, organization_id=org,
            agent_ref=principal.agent_ref or principal.subject_ref,
            tool_ref=tool_ref, outcome=InvocationOutcome.DENIED,
            reason_codes=("review_submitted",),
            arguments_sha256=self._args_hash({"evidence_ref": str(evidence_ref)}),
            latency_ms=0.0, occurred_at=datetime.now(UTC))
        await self._audit(org, record.agent_ref, tool_ref, invocation_id,
                          InvocationOutcome.DENIED, record, detail="review_submitted")
        return {"operation_id": invocation_id, "status": "accepted"}

    async def history(self, org: UUID, agent_ref: UUID, *, limit: int = 100
                      ) -> list[InvocationRecord]:
        return await self._store.list_for_agent(org, agent_ref, limit)

    async def health(self) -> McpHealth:
        from security.mcp_gateway.tool_registry import MCP_SPEC_VERSION
        return McpHealth(
            registry_available=self._registry is not None,
            validator_available=self._validator is not None,
            executor_available=self._executor is not None,
            approval_port_available=self._approval is not None,
            healthy=(self._registry is not None and self._validator is not None
                     and self._executor is not None),
            mcp_spec_version=MCP_SPEC_VERSION,
            checked_at=datetime.now(UTC))
