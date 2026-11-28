"""Runtime service contracts. Roles and routes are deployment-owned."""
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from uuid import UUID

from backend.contracts.gateway import Evidence


class Role(str, Enum):
    THREAT = "threat_detection"
    BEHAVIOR = "behavioral_analysis"
    GRAPH = "graph_risk_analysis"
    PRIVACY = "privacy_protection"
    RAG = "rag_security"
    AUTH = "authorization"
    EXPLAIN = "explainability"
    AUDIT = "audit_and_forensics"


class Signal(str, Enum):
    CLEAR = "clear"
    REVIEW = "needs_review"
    BLOCK = "block"
    UNAVAILABLE = "unavailable"


class WorkflowContext(Evidence):
    organization_id: UUID
    request_id: UUID
    agent_ref: UUID
    evidence_ref: UUID


class Finding(Evidence):
    signal: Signal
    evidence_ref: UUID | None = None


@dataclass(frozen=True)
class Message:
    sender: Role
    finding: Finding
    withheld: bool = False


@dataclass(frozen=True)
class Task:
    workflow_id: UUID
    context: WorkflowContext
    capability: Role
    upstream: tuple[Message, ...]
    attempt: int


class RuntimeAgent(Protocol):
    async def start(self) -> None: ...
    async def assess(self, task: Task) -> Finding: ...
    async def stop(self) -> None: ...


class Oversight(Protocol):
    async def reviewed(self, workflow_id: UUID, context: WorkflowContext,
                       findings: tuple[Message, ...]) -> bool: ...


class Aggregator(Protocol):
    def combine(self, findings: tuple[Message, ...]) -> Signal: ...


class TransientAgentError(Exception):
    """Replay is safe and the task had no external side effects."""
