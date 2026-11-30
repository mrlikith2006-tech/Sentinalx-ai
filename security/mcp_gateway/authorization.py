"""Agent-to-tool authorization for MCP invocations.

Authorization composes verified identity state, the dynamic permission
grant for ``tools.invoke`` scoped to the tool, and the tool's risk class.
High/critical risk tools or tools flagged requires_approval produce
REQUIRE_APPROVAL — never an implicit allow. Tool descriptions and arguments
are never consulted as authorization input.
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from security.mcp_gateway.tool_registry import RiskClass, ToolRecord
from security.zero_trust.access_control import AccessController


class McpDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"
    UNAVAILABLE = "unavailable"


class McpAuthorization(BaseModel):
    model_config = ConfigDict(frozen=True)
    decision: McpDecision
    reason_codes: tuple[str, ...]
    permission_decision: str | None = None
    evaluated_at: datetime


class ToolAuthorizer:
    """Evaluates whether a verified agent may invoke a specific tool.

    ``permission`` is the dynamic-permission name (default ``tools.invoke``);
    resource scoping uses the tool's name so grants can be per-tool.
    """

    def __init__(self, controller: AccessController, *,
                 permission: str = "tools.invoke") -> None:
        self._controller = controller
        self._permission = permission

    async def authorize(self, *, organization_id: UUID, agent_ref: UUID,
                        tool: ToolRecord, session_id: UUID | None = None
                        ) -> McpAuthorization:
        now = datetime.now(UTC)

        # Org isolation: tool must belong to the caller's verified org.
        if tool.organization_id != organization_id:
            return McpAuthorization(
                decision=McpDecision.DENY, reason_codes=("cross_tenant_tool",),
                evaluated_at=now)

        # Status gate: only ACTIVE tools execute.
        if tool.status.value != "active":
            return McpAuthorization(
                decision=McpDecision.DENY,
                reason_codes=(f"tool_{tool.status.value}",), evaluated_at=now)

        # Dynamic permission check, scoped to this tool by name.
        decision = await self._controller.check(
            organization_id, agent_ref, self._permission,
            resource_type="mcp_tool", resource_id=tool.name,
            action="invoke", session_id=session_id)
        if not decision.permitted:
            return McpAuthorization(
                decision=McpDecision.DENY, reason_codes=("no_tool_permission",),
                permission_decision=decision.reason, evaluated_at=now)

        # Risk/approval policy.
        if tool.requires_approval or tool.risk_class in {
                RiskClass.HIGH, RiskClass.CRITICAL}:
            return McpAuthorization(
                decision=McpDecision.REQUIRE_APPROVAL,
                reason_codes=("sensitive_tool",),
                permission_decision=decision.reason, evaluated_at=now)

        return McpAuthorization(
            decision=McpDecision.ALLOW, reason_codes=("authorized",),
            permission_decision=decision.reason, evaluated_at=now)
