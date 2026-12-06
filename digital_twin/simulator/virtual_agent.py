"""Virtual agent definitions for the security digital twin enterprise.

All agents are synthetic/fictional. No real identities, credentials, or
system access is represented.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class AgentRole(str, Enum):
    """Synthetic agent roles within the enterprise."""

    ANALYST = "analyst"
    DEVELOPER = "developer"
    ADMINISTRATOR = "administrator"
    RESEARCHER = "researcher"
    VIEWER = "viewer"
    SERVICE_ACCOUNT = "service_account"
    APPROVER = "approver"


class VirtualAgent(BaseModel):
    """A synthetic AI agent within the virtual enterprise.

    Never represents a real person or system account.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    agent_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    role: AgentRole = Field(default=AgentRole.ANALYST)
    organization_id: UUID | None = None
    department_id: UUID | None = None
    capabilities: tuple[str, ...] = Field(default=(), max_length=32)
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    synthetic: bool = Field(default=True)

    def to_graph_node(self) -> dict[str, Any]:
        """Export as a graph node compatible with DeepSeek graph intelligence."""
        return {
            "id": str(self.agent_id),
            "label": self.name,
            "type": "agent",
            "role": self.role.value,
            "organization_id": str(self.organization_id) if self.organization_id else None,
            "department_id": str(self.department_id) if self.department_id else None,
            "capabilities": list(self.capabilities),
            "is_active": self.is_active,
            "synthetic": self.synthetic,
        }
