"""Public v1 schemas and independent access/service ports."""
from typing import Generic, Literal, Protocol, TypeVar
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.contracts.gateway import Identity


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class ListQuery(Contract):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=100000)
    sort: Literal["created_at", "-created_at"] = "-created_at"
    since: AwareDatetime | None = None
    id: UUID | None = None


T = TypeVar("T")


class Page(Contract, Generic[T]):
    items: list[T]
    offset: int
    limit: int
    has_more: bool


class Record(Contract):
    id: UUID
    created_at: AwareDatetime


class Agent(Record):
    agent_ref: UUID


class Session(Record):
    agent_id: UUID
    user_id: UUID
    session_ref: UUID


class Policy(Record):
    policy_ref: UUID
    version: str


class Approval(Record):
    approval_ref: UUID
    event_id: UUID


class Audit(Record):
    audit_ref: UUID
    event_id: UUID


class Model(Record):
    model_ref: UUID
    version: str


class Experiment(Record):
    experiment_ref: UUID
    dataset_ref: UUID


class Benchmark(Record):
    experiment_id: UUID
    metric: str
    unit: str
    value: float


class AssessmentRecord(Record):
    session_id: UUID
    policy_id: UUID
    request_id: UUID
    kind: str


class Dashboard(Contract):
    organization_id: UUID
    events_path: Literal["/api/v1/events"] = "/api/v1/events"
    live_events_path: Literal["/api/v1/events/ws"] = "/api/v1/events/ws"


class PublicSettings(Contract):
    api_version: Literal["v1"] = "v1"
    max_page_size: Literal[100] = 100
    requests_per_minute: int


class AnalysisRequest(Contract):
    evidence_ref: UUID


class BehaviorRequest(AnalysisRequest):
    agent_ref: UUID


class GraphRequest(AnalysisRequest):
    graph_ref: UUID


class ExplanationRequest(AnalysisRequest):
    decision_id: UUID


class ToolReviewRequest(AnalysisRequest):
    tool_ref: UUID


class RetrievalRequest(AnalysisRequest):
    collection_ref: UUID


class PrivacyRequest(AnalysisRequest):
    policy_ref: UUID


class SimulationRequest(AnalysisRequest):
    scenario_ref: UUID


class ReportRequest(AnalysisRequest):
    experiment_ref: UUID


class ServiceReceipt(Contract):
    operation_id: UUID
    status: Literal["accepted"]


class ApiAccess(Protocol):
    async def authenticate(self, credential: str) -> Identity: ...
    async def authorize(self, identity: Identity, action: str, resource_id: UUID | None) -> bool: ...


class DomainService(Protocol):
    async def submit(self, operation: str, identity: Identity, request: AnalysisRequest,
                     request_id: UUID) -> ServiceReceipt: ...
