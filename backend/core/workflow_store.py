"""Append-only workflow state. Sequence is assigned by the single workflow coordinator."""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select, text

from backend.contracts.runtime_agents import Role, Signal, WorkflowContext
from backend.database.connection import Database
from backend.database.models import WorkflowStep


@dataclass(frozen=True)
class Step:
    workflow_id: UUID
    context: WorkflowContext
    sequence: int
    state: str
    role: Role | None
    attempt: int
    signal: Signal | None
    at: datetime

    @classmethod
    def new(cls, workflow_id, context, sequence, state, role=None, attempt=0, signal=None):
        return cls(workflow_id, context, sequence, state, role, attempt, signal, datetime.now(UTC))


class WorkflowStore(Protocol):
    async def append(self, step: Step) -> None: ...
    async def history(self, organization_id: UUID, workflow_id: UUID) -> tuple[Step, ...]: ...


class MockWorkflowStore:
    """Local bounded history. Evicts only terminal workflows."""
    def __init__(self, capacity: int = 256):
        self.capacity = capacity
        self.rows: OrderedDict[tuple[UUID, UUID], list[Step]] = OrderedDict()

    async def append(self, step: Step) -> None:
        key = (step.context.organization_id, step.workflow_id)
        if key not in self.rows and len(self.rows) >= self.capacity:
            old = next((k for k, rows in self.rows.items() if rows[-1].state in TERMINAL), None)
            if old is None:
                raise RuntimeError("Workflow store full")
            del self.rows[old]
        self.rows.setdefault(key, []).append(step)

    async def history(self, organization_id: UUID, workflow_id: UUID) -> tuple[Step, ...]:
        return tuple(self.rows.get((organization_id, workflow_id), ()))


TERMINAL = {"completed", "blocked", "failed", "cancelled", "timed_out"}


class PostgresWorkflowStore:
    def __init__(self, database: Database):
        self.database = database

    async def append(self, step: Step) -> None:
        async with self.database.transaction(step.context.organization_id) as repo:
            await repo.insert(WorkflowStep(workflow_id=step.workflow_id, request_id=step.context.request_id,
                agent_ref=step.context.agent_ref, evidence_ref=step.context.evidence_ref, sequence=step.sequence,
                state=step.state, role=step.role.value if step.role else None, attempt=step.attempt,
                signal=step.signal.value if step.signal else None, created_at=step.at))

    async def history(self, organization_id: UUID, workflow_id: UUID) -> tuple[Step, ...]:
        async with self.database.sessions.begin() as session:
            await session.execute(text("SELECT set_config('sentinel.organization_id', :id, true)"),
                                  {"id": str(organization_id)})
            rows = await session.scalars(select(WorkflowStep).where(
                WorkflowStep.organization_id == organization_id, WorkflowStep.workflow_id == workflow_id
            ).order_by(WorkflowStep.sequence))
            return tuple(Step(row.workflow_id, WorkflowContext(organization_id=organization_id,
                request_id=row.request_id, agent_ref=row.agent_ref, evidence_ref=row.evidence_ref),
                row.sequence, row.state, Role(row.role) if row.role else None, row.attempt,
                Signal(row.signal) if row.signal else None, row.created_at) for row in rows)
