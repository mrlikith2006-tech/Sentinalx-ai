"""Typed request/response schemas for the digital twin service API.

Frontend-ready (OpenCode) and integration-ready (Claude Code). All org-scoped;
no arbitrary command execution or unrestricted config — only declared enums.
"""
from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TwinErrorCode(str, Enum):
    NOT_FOUND = "twin.not_found"
    INVALID_INPUT = "twin.invalid_input"
    UNAUTHORIZED = "twin.unauthorized"
    FORBIDDEN = "twin.forbidden"
    CONFLICT = "twin.conflict"
    TIMEOUT = "twin.timeout"
    UNAVAILABLE = "twin.unavailable"
    NOT_IMPLEMENTED = "twin.not_implemented"


class TwinError(BaseModel):
    model_config = ConfigDict(frozen=True)
    code: TwinErrorCode
    message: str
    correlation_id: UUID | None = None


class TwinOk(BaseModel):
    model_config = ConfigDict(frozen=True)
    ok: bool = True


# ---- simulation lifecycle -------------------------------------------------

class SimulationState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CreateSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    scenario_id: str | None = None           # from SCENARIO_REGISTRY keys
    config: dict[str, Any] = Field(default_factory=dict)  # bounded keys only
    organization_id: UUID | None = None      # defaults to caller's org


class SimulationConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int = 42
    duration_seconds: float = Field(default=60.0, gt=0, le=3600)
    max_events: int = Field(default=10000, ge=1, le=1_000_000)
    resource_limits: dict[str, float] = Field(default_factory=dict)


class VirtualEnterpriseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    orgs: int = Field(default=3, ge=1, le=50)
    departments_per_org: int = Field(default=4, ge=1, le=20)
    employees_per_dept: int = Field(default=5, ge=0, le=200)
    agents_per_org: int = Field(default=3, ge=0, le=50)
    docs_per_dept: int = Field(default=4, ge=0, le=100)
    seed: int = 42


class AgentRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    role: str = Field(default="general", max_length=64)
    capabilities: tuple[str, ...] = ()


class SimulationView(BaseModel):
    model_config = ConfigDict(frozen=True)
    simulation_id: UUID
    organization_id: UUID
    name: str
    state: SimulationState
    scenario_id: str | None
    created_at: datetime
    clock_seconds: float = 0.0
    event_count: int = 0


class SimulationEventView(BaseModel):
    model_config = ConfigDict(frozen=True)
    event_id: UUID
    simulation_id: UUID
    occurred_at: datetime
    kind: str
    severity: str
    activity: str | None = None
    correlation_id: UUID | None = None


class SimulationResultView(BaseModel):
    model_config = ConfigDict(frozen=True)
    simulation_id: UUID
    state: SimulationState
    report: dict[str, Any] = Field(default_factory=dict)
    completed_at: datetime | None = None


class HistoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True)
    simulation_id: UUID
    name: str
    state: SimulationState
    created_at: datetime
    duration_seconds: float | None = None


class Page(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[Any, ...]
    total: int
    offset: int
    limit: int
    has_more: bool


# ---- datasets / policy / benchmarks ---------------------------------------

class DatasetGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: VirtualEnterpriseConfig = Field(default_factory=VirtualEnterpriseConfig)
    export_format: Literal["json", "jsonl", "csv"] = "jsonl"


class DatasetView(BaseModel):
    model_config = ConfigDict(frozen=True)
    dataset_id: str
    version: str
    counts: dict[str, int]
    content_sha256: str
    entities: int
    license_id: str


class PolicySimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline: dict[str, Any]
    candidate: dict[str, Any]
    requests: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class PolicySimulateResponse(BaseModel):
    model_config = ConfigDict(frozen=True)
    comparison: dict[str, Any]
    report_hash: str


class BenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    benchmark: Literal["latency", "memory", "scalability", "reliability"]
    profile: Literal["lightweight", "standard", "extended"] = "lightweight"
    seed: int = 42
    params: dict[str, Any] = Field(default_factory=dict)


class BenchmarkResultView(BaseModel):
    model_config = ConfigDict(frozen=True)
    job_id: UUID
    benchmark: str
    status: Literal["queued", "running", "completed", "failed"]
    result: dict[str, Any] | None = None
    error: str | None = None


class ResourceReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    organization_id: UUID
    active_simulations: int
    queued_jobs: int
    events_processed: int
    resource_limits: dict[str, float]
    utilization: dict[str, float]


class HealthView(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: Literal["healthy", "degraded", "unavailable"]
    version: str = "0.1.0"
    uptime_seconds: float
    checks: dict[str, bool]


# ---- scenario registry / alerts / research metadata ------------------------

class ScenarioInfo(BaseModel):
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    objective: str
    participants: tuple[str, ...]
    resources: tuple[str, ...]
    expected_outcomes: tuple[str, ...]
    seed: int
    time_limit_seconds: float
    suite: str = "normal_operations"


class AlertRuleView(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    severity: Literal["critical", "warning"]
    window_seconds: int
    description: str


class AlertCatalogView(BaseModel):
    model_config = ConfigDict(frozen=True)
    rules: tuple[AlertRuleView, ...]
    source: str = "infrastructure/monitoring/ALERT_CATALOG.md"
    note: str = "definitions only; live alerting via Prometheus+Alertmanager"


class ResearchExperimentView(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    title: str
    kind: Literal["component", "mock", "integration_deferred"]
    description: str
    default_trials: int


class ResearchExperimentList(BaseModel):
    model_config = ConfigDict(frozen=True)
    experiments: tuple[ResearchExperimentView, ...]
    suite: str = "sentinelai-x-phase5-research-eval"
    disclaimer: str = "synthetic/component-level; not verified production"
