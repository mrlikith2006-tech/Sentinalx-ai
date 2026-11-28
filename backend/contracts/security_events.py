"""Version 1 event wire contract. Only controlled labels, timestamps and opaque IDs."""
from datetime import datetime, timezone
import json
from enum import Enum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Kind(str, Enum):
    SECURITY_ASSESSED = "security.assessed"
    SECURITY_BLOCKED = "security.blocked"
    AUTH_ALLOWED = "authorization.allowed"
    AUTH_DENIED = "authorization.denied"
    APPROVAL_REQUESTED = "approval.requested"
    PRIVACY_ASSESSED = "privacy.assessed"
    PRIVACY_BLOCKED = "privacy.blocked"
    RISK_UPDATED = "risk.updated"
    AGENT_STARTED = "agent.started"
    AGENT_STOPPED = "agent.stopped"
    SERVICE_HEALTHY = "service.healthy"
    SERVICE_FAILED = "service.failed"
    EXPERIMENT_STARTED = "research.started"
    EXPERIMENT_FINISHED = "research.finished"


Severity = Literal["info", "warning", "error"]
Category = Literal["security", "authorization", "approval", "privacy", "risk", "agent", "service", "research"]
LEVELS = ("info", "warning", "error")


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")
    schema_version: Literal["1.0"] = "1.0"
    event_id: UUID = Field(default_factory=uuid4)
    correlation_id: UUID
    organization_id: UUID
    subject_ref: UUID
    occurred_at: AwareDatetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    kind: Kind
    producer: Literal["gateway", "security", "ml", "privacy", "rag", "runtime", "twin", "monitor", "research"]

    @classmethod
    def from_wire(cls, raw: str | bytes) -> "Event":
        data = json.loads(raw)
        if not isinstance(data, dict) or not {"event_id", "occurred_at", "schema_version"} <= data.keys():
            raise ValueError("Incomplete event envelope")
        return cls.model_validate(data)

    @property
    def category(self) -> str:
        return self.kind.value.split(".")[0]

    @property
    def severity(self) -> Severity:
        if self.kind == Kind.SERVICE_FAILED:
            return "error"
        if self.kind in (Kind.AUTH_DENIED, Kind.SECURITY_BLOCKED, Kind.PRIVACY_BLOCKED, Kind.APPROVAL_REQUESTED):
            return "warning"
        return "info"


class EventFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category: Category | None = None
    min_severity: Severity = "info"

    def accepts(self, event: Event) -> bool:
        return (self.category is None or event.category == self.category) and (
            LEVELS.index(event.severity) >= LEVELS.index(self.min_severity))


class DashboardConnected(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    type: Literal["dashboard.connected"] = "dashboard.connected"
    version: Literal[1] = 1


class DashboardNotification(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    type: Literal["dashboard.event"] = "dashboard.event"
    version: Literal[1] = 1
    category: Category
    severity: Severity
    event: Event
