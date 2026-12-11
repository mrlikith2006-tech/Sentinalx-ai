"""Mock MCP gateway service — review/validation shape only.

Simulates the fixed-pipeline concept (identity → lookup → schema → authZ →
execute) without any real tool execution. Invocation results are synthetic
and clearly labeled. Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin

_DENY_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
}


@dataclass
class MockTool:
    name: str
    organization_id: str
    schema: dict = field(default_factory=lambda: {"type": "object"})
    active: bool = True


@dataclass(frozen=True)
class MockInvocationResult(MockResult):
    status: str = "completed"  # completed|denied|approval_required|rejected
    tool: str = ""
    output: dict = field(default_factory=dict)
    reason: str | None = None


class MockMcpGateway(OutcomeMixin):
    service_name = "mock-mcp-gateway"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._tools: dict[tuple[str, str], MockTool] = {}
        self.invocations: list[dict] = []

    def register_tool(self, tool: MockTool) -> None:
        self._tools[(tool.organization_id, tool.name)] = tool

    def invoke(
        self,
        *,
        organization_id: str,
        subject_ref: str,
        tool_name: str,
        arguments: dict,
        authorized: bool,
        outcome: MockOutcome | str | None = None,
    ) -> MockInvocationResult:
        resolved = self._resolve(outcome)
        self.invocations.append(
            {"organization_id": organization_id, "tool": tool_name, "subject": subject_ref}
        )
        tool = self._tools.get((organization_id, tool_name))
        if tool is None or not tool.active:
            return MockInvocationResult(
                service=self.service_name, outcome=resolved, status="denied",
                tool=tool_name, reason="tool_not_found_or_inactive",
            )
        if resolved in _DENY_OUTCOMES or not authorized:
            return MockInvocationResult(
                service=self.service_name, outcome=resolved, status="denied",
                tool=tool_name,
                reason=resolved.value if resolved in _DENY_OUTCOMES else "authorization_denied",
            )
        if resolved == MockOutcome.UNCERTAIN:
            return MockInvocationResult(
                service=self.service_name, outcome=resolved, status="completed",
                tool=tool_name,
                output={"uncertain": True, "synthetic": True},
            )
        digest = hashlib.sha256(
            json.dumps(arguments, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        return MockInvocationResult(
            service=self.service_name, outcome=resolved, status="completed",
            tool=tool_name,
            output={"echo_digest": digest, "synthetic": True},
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
