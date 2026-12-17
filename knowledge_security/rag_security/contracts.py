"""Internal Phase 4 ports; not new shared or network contracts."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from pydantic import Field

from backend.contracts.gateway import (
    Authorization,
    Check,
    Evidence,
    Identity,
    SecurityEvent,
)


class RagRequest(Evidence):
    request_id: UUID
    agent_ref: UUID
    collection_ref: UUID
    source_refs: tuple[UUID, ...] = Field(min_length=1, max_length=16)
    query: str = Field(min_length=1, max_length=8192)
    limit: int = Field(default=5, ge=1, le=16)


class Source(Evidence):
    organization_id: UUID
    collection_ref: UUID
    source_ref: UUID
    trust: float = Field(ge=0, le=1, allow_inf_nan=False)
    approved: bool = False


class Document(Evidence):
    organization_id: UUID
    collection_ref: UUID
    source_ref: UUID
    document_ref: UUID
    text: str = Field(min_length=1, max_length=16384)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Claim(Evidence):
    text: str = Field(min_length=1, max_length=4096)
    document_ref: UUID


class Generation(Evidence):
    claims: tuple[Claim, ...] = Field(min_length=1, max_length=16)


class RagResult(Evidence):
    request_id: UUID
    decision_id: UUID
    status: str
    output: str | None = None
    citations: tuple[UUID, ...] = ()
    confidence: float = 0.0


@dataclass(frozen=True)
class Services:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, RagRequest, str, tuple[UUID, ...]], Awaitable[Authorization]]
    retrieve: Callable[[Identity, RagRequest], Awaitable[tuple[Document, ...]]]
    privacy: Callable[[Identity, RagRequest, tuple[Document, ...], Generation | None], Awaitable[Check]]
    generate: Callable[[Identity, RagRequest, tuple[Document, ...]], Awaitable[Generation]]
    publish: Callable[[SecurityEvent], Awaitable[None]]
