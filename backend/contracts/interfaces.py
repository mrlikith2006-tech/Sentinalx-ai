from typing import Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID


T = TypeVar("T")


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    content: str = Field(min_length=1, max_length=8192)
    role: Literal["user"] = "user"


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")
    model: str = Field(min_length=1, max_length=64)
    input: tuple[Message, ...] = Field(min_length=1, max_length=16)
    agent_ref: UUID | None = None
    retrieval_refs: tuple[UUID, ...] = Field(default=(), max_length=16)


class TokenUsage(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", revalidate_instances="always")
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    source: Literal["reported", "estimated"]


class Decision(BaseModel):
    decision_id: UUID
    outcome: Literal["allow", "deny", "approval_required"]
    output: str | None = None
    usage: TokenUsage | None = None
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    approval_ref: UUID | None = None
    

class Gateway(Protocol):
    async def evaluate(self, request: InferenceRequest, credential: str, *, request_id: UUID) -> Decision: ...


class Status(BaseModel):
    status: str


class Envelope(BaseModel, Generic[T]):
    data: T
    request_id: UUID


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: UUID
    retryable: bool


class ErrorEnvelope(BaseModel):
    error: ErrorDetail
