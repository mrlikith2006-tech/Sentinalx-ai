from typing import Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID


T = TypeVar("T")


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=8192)
    role: Literal["user"] = "user"


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=64)
    input: list[Message] = Field(min_length=1, max_length=16)


class Decision(BaseModel):
    decision_id: UUID
    outcome: Literal["allow", "deny"]
    

class Gateway(Protocol):
    async def evaluate(self, request: InferenceRequest, credential: str) -> Decision: ...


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
