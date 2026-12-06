"""Virtual enterprise environment for the security digital twin.

Represents a fictional enterprise AI ecosystem for reproducible defensive
security research. All organizations, identities, resources, and
relationships are synthetic. No real infrastructure is discovered or
reproduced.

NOTE (Phase 5 verification): this module was reconstructed after the
original file was found truncated to enum definitions only. Class fields
are coherent with the package's exported contract but have NOT been
validated against any consumer — the simulator package has no callers
yet. Treat as reference models, not verified contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from digital_twin.simulator.virtual_agent import VirtualAgent


class ResourceClassification(str, Enum):
    """Synthetic resource classification levels."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class ResourceType(str, Enum):
    """Types of virtual resources."""

    DOCUMENT = "document"
    DATABASE = "database"
    SERVICE = "service"
    KNOWLEDGE_REPOSITORY = "knowledge_repository"
    TOOL = "tool"


class ApprovalRole(str, Enum):
    """Human approval roles in the enterprise."""

    MANAGER = "manager"
    SECURITY_OFFICER = "security_officer"
    COMPLIANCE_OFFICER = "compliance_officer"
    DATA_OWNER = "data_owner"


class OrganizationSize(str, Enum):
    """Enterprise size profiles."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    MULTI_ORG = "multi_org"


class _Fictional(BaseModel):
    """Base for all enterprise entities — always fictional."""
    model_config = ConfigDict(extra="forbid")
    fictional: bool = True


class SyntheticIdentity(_Fictional):
    """A fictional human or service identity."""
    identity_id: UUID = Field(default_factory=uuid4)
    display_name: str = Field(min_length=1, max_length=128)
    kind: str = Field(default="human", pattern="^(human|service_account)$")
    organization_id: UUID | None = None
    department_id: UUID | None = None
    roles: tuple[ApprovalRole, ...] = ()


class VirtualResource(_Fictional):
    """A classified fictional resource."""
    resource_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    resource_type: ResourceType
    classification: ResourceClassification = ResourceClassification.INTERNAL
    organization_id: UUID | None = None
    owner_identity_id: UUID | None = None


class ApprovedMockTool(_Fictional):
    """A pre-approved harmless mock tool an agent may invoke.

    Never maps to a real executable; ``allowed_actions`` are abstract
    labels only (e.g. "read", "transform").
    """
    tool_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    allowed_actions: tuple[str, ...] = ()
    requires_approval: bool = False
    approver_roles: tuple[ApprovalRole, ...] = ()


class VirtualDepartment(_Fictional):
    department_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    organization_id: UUID


class VirtualOrganization(_Fictional):
    organization_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    size: OrganizationSize = OrganizationSize.SMALL
    departments: tuple[VirtualDepartment, ...] = ()


class VirtualService(_Fictional):
    """A fictional internal service endpoint (no real port binding)."""
    service_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    organization_id: UUID | None = None
    description: str = ""
    status: str = Field(default="available",
                        pattern="^(available|degraded|unavailable)$")


class VirtualKnowledgeRepository(_Fictional):
    repository_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    organization_id: UUID | None = None
    classification: ResourceClassification = ResourceClassification.INTERNAL
    document_count: int = Field(default=0, ge=0)


class SyntheticBusinessDocument(_Fictional):
    document_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1, max_length=256)
    organization_id: UUID | None = None
    department_id: UUID | None = None
    classification: ResourceClassification = ResourceClassification.INTERNAL
    content: str = Field(default="", max_length=100_000)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC))


class VirtualDatabase(_Fictional):
    database_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    organization_id: UUID | None = None
    classification: ResourceClassification = ResourceClassification.INTERNAL
    table_count: int = Field(default=0, ge=0)


class VirtualEnterprise(_Fictional):
    """Top-level container for a fictional enterprise simulation."""
    enterprise_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=128)
    size: OrganizationSize = OrganizationSize.SMALL
    seed: int = 42
    version: str = "v1"
    organizations: tuple[VirtualOrganization, ...] = ()
    departments: tuple[VirtualDepartment, ...] = ()
    identities: tuple[SyntheticIdentity, ...] = ()
    agents: tuple[VirtualAgent, ...] = ()
    resources: tuple[VirtualResource, ...] = ()
    tools: tuple[ApprovedMockTool, ...] = ()
    services: tuple[VirtualService, ...] = ()
    repositories: tuple[VirtualKnowledgeRepository, ...] = ()
    documents: tuple[SyntheticBusinessDocument, ...] = ()
    databases: tuple[VirtualDatabase, ...] = ()
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC))

    def counts(self) -> dict[str, int]:
        return {
            "organizations": len(self.organizations),
            "departments": len(self.departments),
            "identities": len(self.identities),
            "agents": len(self.agents),
            "resources": len(self.resources),
            "tools": len(self.tools),
            "services": len(self.services),
            "repositories": len(self.repositories),
            "documents": len(self.documents),
            "databases": len(self.databases),
        }

    def validate_fictional(self) -> list[str]:
        """Return violations; empty list = all entities fictional."""
        violations = []
        for coll_name in ("organizations", "departments", "identities",
                          "agents", "resources", "tools", "services",
                          "repositories", "documents", "databases"):
            for item in getattr(self, coll_name):
                if getattr(item, "fictional", True) is not True:
                    violations.append(f"{coll_name}:{item}")
        return violations
