"""Mock MCP gateway service — review/validation shape only.

Simulates the fixed-pipeline concept (identity → lookup → schema → authZ →
execute) without any real tool execution. Invocation results are synthetic
and clearly labeled.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field


@dataclass
class MockTool:
    name: str
    organization_id: str
    schema: dict = field(default_factory=lambda: {"type": "object"})
    active: bool = True


@dataclass
class MockInvocationResult:
    status: str  # "completed" | "denied" | "approval_required" | "rejected"
    tool: str
    output: dict = field(default_factory=dict)
    reason: str | None = None
    synthetic: bool = True


class MockMcpGateway:
    def __init__(self) -> None:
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
    ) -> MockInvocationResult:
        self.invocations.append(
            {"organization_id": organization_id, "tool": tool_name, "subject": subject_ref}
        )
        tool = self._tools.get((organization_id, tool_name))
        if tool is None or not tool.active:
            return MockInvocationResult("denied", tool_name, reason="tool_not_found_or_inactive")
        if not authorized:
            return MockInvocationResult("denied", tool_name, reason="authorization_denied")
        # Deterministic synthetic output derived from argument hash.
        digest = hashlib.sha256(
            json.dumps(arguments, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        return MockInvocationResult(
            "completed",
            tool_name,
            output={"echo_digest": digest, "synthetic": True},
        )
