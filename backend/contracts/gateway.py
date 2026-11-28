"""Async adapter contracts. All decisions apply to the exact immutable call arguments."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from backend.contracts.interfaces import InferenceRequest, TokenUsage


class Evidence(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", revalidate_instances="always")


class Identity(Evidence):
    organization_id: UUID
    agent_ref: UUID


class Context(Identity):
    request_id: UUID
    decision_id: UUID
    action: Literal["inference.generate"] = "inference.generate"


class Check(Evidence):
    permitted: bool


class Risk(Evidence):
    score: float = Field(ge=0, le=1, allow_inf_nan=False)
    category: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None
    assessment_id: UUID | None = None
    config_version: int | None = Field(default=None, ge=1)


class Authorization(Evidence):
    outcome: Literal["allow", "deny", "approval_required"]
    policy_version: str = Field(min_length=1, max_length=96)


class Approval(Evidence):
    approval_ref: UUID


class Output(Evidence):
    content: str = Field(min_length=1, max_length=16384)
    usage: TokenUsage | None = None
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class SecurityEvent(Evidence):
    request_id: UUID
    decision_id: UUID
    identity: Identity | None
    occurred_at: datetime
    stages: tuple[str, ...]
    result: str
    policy_version: str | None


Assessment = Callable[[Context, InferenceRequest], Awaitable[Check]]


@dataclass(frozen=True)
class GatewayServices:
    identify: Callable[[str], Awaitable[Identity]]
    security: Assessment
    privacy: Assessment
    rag: Callable[[Context, tuple[UUID, ...]], Awaitable[Check]]
    risk: Callable[[Context, InferenceRequest], Awaitable[Risk]]
    authorize: Callable[[Context, InferenceRequest, Risk], Awaitable[Authorization]]
    request_approval: Callable[[Context, InferenceRequest, Authorization], Awaitable[Approval]]
    process: Callable[[Context, InferenceRequest], Awaitable[Output]]
    validate_output: Callable[[Context, Output], Awaitable[Check]]
    publish: Callable[[SecurityEvent], Awaitable[None]]
