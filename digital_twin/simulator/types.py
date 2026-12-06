"""Typed interfaces, data models and enums for the security digital twin simulator.

All models are frozen, strict Pydantic v2 types compatible with Codex
backend contracts (UUIDs, UTC timestamps, opaque references, no secrets).
Only synthetic records and mock service references are used.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Protocol, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class SimulationState(str, Enum):
    """Simulation lifecycle states."""

    CREATED = "created"
    INITIALIZING = "initializing"
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATES = frozenset({
    SimulationState.COMPLETED,
    SimulationState.FAILED,
    SimulationState.CANCELLED,
})

TRANSITIONS: dict[SimulationState, frozenset[SimulationState]] = {
    SimulationState.CREATED: frozenset({SimulationState.INITIALIZING}),
    SimulationState.INITIALIZING: frozenset({SimulationState.READY, SimulationState.FAILED}),
    SimulationState.READY: frozenset({SimulationState.RUNNING, SimulationState.PAUSED, SimulationState.CANCELLED}),
    SimulationState.RUNNING: frozenset({SimulationState.PAUSED, SimulationState.COMPLETED, SimulationState.FAILED, SimulationState.CANCELLED}),
    SimulationState.PAUSED: frozenset({SimulationState.RUNNING, SimulationState.CANCELLED}),
    SimulationState.COMPLETED: frozenset(),
    SimulationState.FAILED: frozenset(),
    SimulationState.CANCELLED: frozenset(),
}


class ResourceLimit(BaseModel):
    """Hard resource consumption limits for a simulation run."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    max_events: int = Field(default=10_000, ge=1, le=1_000_000)
    max_simulation_seconds: float = Field(default=3600.0, gt=0, le=86400.0)
    max_memory_mb: int = Field(default=512, ge=64, le=65536)
    max_cpu_seconds: float = Field(default=300.0, gt=0, le=3600.0)
    max_agents: int = Field(default=100, ge=1, le=10_000)
    max_environments: int = Field(default=10, ge=1, le=100)


class SimulationConfig(BaseModel):
    """Immutable configuration for a simulation run.

    All randomness is derived from `seed` so runs are reproducible.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    name: str = Field(default="simulation", min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)
    resource_limits: ResourceLimit = Field(default_factory=ResourceLimit)
    event_publication_enabled: bool = Field(default=True)
    checkpoint_interval_events: int | None = Field(
        default=None, ge=1, description="Emit checkpoint every N events; None disables"
    )
    failure_injection_enabled: bool = Field(default=False)
    environment_size: str = Field(default="small", pattern=r"^(small|medium|large|multi_org)$")


class SimulationEvent(BaseModel):
    """An abstract, synthetic event within a simulation.

    Never contains real credentials, prompts, or customer data.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    event_id: UUID = Field(default_factory=uuid4)
    simulation_id: UUID
    name: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: float = Field(ge=0, description="Simulation clock time")
    producer: str = Field(default="twin", max_length=64)
    kind: str = Field(default="simulation.event", max_length=128)

    def to_backend_event(self) -> dict[str, Any]:
        """Convert to a backend-compatible event envelope (metadata only)."""
        return {
            "event_id": str(self.event_id),
            "schema_version": "1.0",
            "producer": self.producer,
            "kind": self.kind,
            "payload": self.payload,
        }


class SimulationHistoryEntry(BaseModel):
    """A single entry in the immutable simulation history log."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence: int = Field(ge=0)
    state: SimulationState
    event_name: str | None = None
    occurred_at: float = Field(ge=0, description="Simulation clock time")
    wall_clock_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    detail: dict[str, Any] = Field(default_factory=dict)


class Checkpoint(BaseModel):
    """A serializable simulation checkpoint for failure recovery."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    checkpoint_id: UUID = Field(default_factory=uuid4)
    simulation_id: UUID
    state: SimulationState
    clock: float = Field(ge=0)
    event_count: int = Field(ge=0)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    snapshot: dict[str, Any] = Field(default_factory=dict)


class SimulationReport(BaseModel):
    """Structured, deterministic simulation report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    simulation_id: UUID
    config: SimulationConfig
    initial_state: SimulationState
    final_state: SimulationState
    total_events: int = Field(ge=0)
    total_duration_simulation_seconds: float = Field(ge=0)
    wall_clock_seconds: float = Field(ge=0)
    checkpoints: tuple[Checkpoint, ...] = Field(default_factory=tuple)
    history: tuple[SimulationHistoryEntry, ...] = Field(default_factory=tuple)
    resource_usage: dict[str, float] = Field(default_factory=dict)
    outcomes: dict[str, Any] = Field(default_factory=dict)

T = TypeVar("T")


class SimulationService(Protocol):
    """A service that can participate in a simulation.

    Implementations are harmless mock services only — no real network,
    no external targets, no system commands.
    """

    name: str

    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def handle_event(self, event: SimulationEvent) -> SimulationEvent | None: ...


class EventPublisher(Protocol):
    """Publishes simulation events to subscribers."""

    async def publish(self, event: SimulationEvent) -> None: ...


class SimulationEngine(ABC):
    """Abstract base for discrete-event simulation engines.

    Concrete implementations may use SimPy (preferred) or a pure-Python
    discrete-event scheduler when SimPy is unavailable.
    """

    @property
    @abstractmethod
    def simulation_id(self) -> UUID: ...

    @property
    @abstractmethod
    def state(self) -> SimulationState: ...

    @property
    @abstractmethod
    def clock(self) -> float: ...

    @property
    @abstractmethod
    def event_count(self) -> int: ...

    @abstractmethod
    async def initialize(self) -> None: ...

    @abstractmethod
    async def register_environment(self, environment_id: UUID, name: str, org_id: UUID | None = None) -> None: ...

    @abstractmethod
    async def register_agent(self, agent_id: UUID, name: str, capabilities: tuple[str, ...] = ()) -> None: ...

    @abstractmethod
    async def schedule_event(self, name: str, delay: float, payload: dict[str, Any] | None = None, producer: str = "twin") -> UUID: ...

    @abstractmethod
    async def run(self, until: float | None = None) -> SimulationReport: ...

    @abstractmethod
    async def pause(self) -> None: ...

    @abstractmethod
    async def resume(self) -> None: ...

    @abstractmethod
    async def cancel(self) -> None: ...

    @abstractmethod
    async def reset(self) -> None: ...

    @abstractmethod
    async def checkpoint(self) -> Checkpoint: ...

    @abstractmethod
    async def restore(self, checkpoint: Checkpoint) -> None: ...

    @abstractmethod
    def collect_results(self) -> SimulationReport: ...

    @abstractmethod
    async def publish_event(self, event: SimulationEvent) -> None: ...

    @abstractmethod
    def get_history(self) -> tuple[SimulationHistoryEntry, ...]: ...


    async def publish(self, event: SimulationEvent) -> None: ...


class ResourceTracker(Protocol):
    """Tracks resource consumption during simulation."""

    def record(self, metric: str, value: float, tags: dict[str, str] | None = None) -> None: ...
    def snapshot(self) -> dict[str, float]: ...


class VirtualEnvironmentRef(BaseModel):
    """Reference to a registered virtual environment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    environment_id: UUID
    name: str = Field(min_length=1, max_length=128)
    org_id: UUID | None = None
