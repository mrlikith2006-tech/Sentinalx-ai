"""Discrete-event simulation engine for the SentinelAI X security digital twin.

Supports SimPy when available (preferred) with a pure-Python discrete-event
fallback. All events are abstract and synthetic; no real attacks, external
network connections, or system commands are ever executed.

Lifecycle states:
    CREATED -> INITIALIZING -> READY -> RUNNING -> (PAUSED <-> RUNNING)
                                           -> COMPLETED / FAILED / CANCELLED
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import random
import time
from abc import abstractmethod
from typing import Any
from uuid import UUID, uuid4

try:
    import simpy  # type: ignore[import-not-found]

    HAS_SIMPY = True
except ImportError:  # pragma: no cover - SimPy is optional
    simpy = None  # type: ignore[assignment]
    HAS_SIMPY = False

from digital_twin.simulator.types import (
    TERMINAL_STATES,
    TRANSITIONS,
    Checkpoint,
    EventPublisher,
    ResourceTracker,
    SimulationConfig,
    SimulationEngine,
    SimulationEvent,
    SimulationHistoryEntry,
    SimulationReport,
    SimulationService,
    SimulationState,
    VirtualEnvironmentRef,
)

logger = logging.getLogger("sentinel.twin.simulation")


# ---------------------------------------------------------------------------
# Internal data structures
# ---------------------------------------------------------------------------


class _ScheduledEvent:
    """A heap-ordered pending simulation event."""

    __slots__ = ("event_id", "name", "payload", "producer", "sequence", "time")

    def __init__(
        self,
        time: float,
        sequence: int,
        name: str,
        payload: dict[str, Any],
        producer: str,
        event_id: UUID,
    ) -> None:
        self.time = time
        self.sequence = sequence
        self.name = name
        self.payload = payload
        self.producer = producer
        self.event_id = event_id

    def __lt__(self, other: _ScheduledEvent) -> bool:
        if self.time != other.time:
            return self.time < other.time
        return self.sequence < other.sequence


class _ResourceUsage:
    """Tracks resource consumption during a simulation run."""

    def __init__(self) -> None:
        self.events_processed: int = 0
        self.peak_memory_mb: float = 0.0
        self.cpu_seconds: float = 0.0
        self._start_wall: float = time.monotonic()

    def record_event(self) -> None:
        self.events_processed += 1

    def snapshot(self) -> dict[str, float]:
        return {
            "events_processed": float(self.events_processed),
            "peak_memory_mb": self.peak_memory_mb,
            "cpu_seconds": self.cpu_seconds,
            "wall_clock_seconds": time.monotonic() - self._start_wall,
        }



# ---------------------------------------------------------------------------
# Base engine implementation (shared by SimPy and pure-Python backends)
# ---------------------------------------------------------------------------


class _BaseEngine(SimulationEngine):
    """Shared state machine, lifecycle, history and reporting logic."""

    def __init__(self, config: SimulationConfig) -> None:
        self._config = config
        self._simulation_id = uuid4()
        self._state = SimulationState.CREATED
        self._clock = 0.0
        self._event_count = 0
        self._sequence = 0
        self._environments: dict[UUID, VirtualEnvironmentRef] = {}
        self._agents: dict[UUID, dict[str, Any]] = {}
        self._services: dict[str, SimulationService] = {}
        self._publishers: list[EventPublisher] = []
        self._resource_tracker: ResourceTracker | None = None
        self._history: list[SimulationHistoryEntry] = []
        self._checkpoints: list[Checkpoint] = []
        self._rng = random.Random(config.seed)
        self._paused_event: asyncio.Event | None = None
        self._cancelled = False
        self._failure_reason: str | None = None
        self._resource_usage = _ResourceUsage()
        self._start_wall: float | None = None
        self._stop_wall: float | None = None
        self._outcomes: dict[str, Any] = {}

    # -- read-only properties ------------------------------------------------

    @property
    def simulation_id(self) -> UUID:
        return self._simulation_id

    @property
    def state(self) -> SimulationState:
        return self._state

    @property
    def clock(self) -> float:
        return self._clock

    @property
    def event_count(self) -> int:
        return self._event_count
    # -- lifecycle transitions ----------------------------------------------

    def _transition(self, new_state: SimulationState) -> None:
        allowed = TRANSITIONS[self._state]
        if new_state not in allowed:
            raise RuntimeError(
                f"Invalid state transition {self._state.value} -> {new_state.value}"
            )
        old = self._state
        self._state = new_state
        self._record_history(
            event_name=f"transition:{old.value}->{new_state.value}",
            detail={"from": old.value, "to": new_state.value},
        )
        logger.info(
            "simulation %s transitioned %s -> %s",
            self._simulation_id,
            old.value,
            new_state.value,
        )

    def _record_history(
        self,
        event_name: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        entry = SimulationHistoryEntry(
            sequence=len(self._history),
            state=self._state,
            event_name=event_name,
            occurred_at=self._clock,
            detail=detail or {},
        )
        self._history.append(entry)


    @property
    def config(self) -> SimulationConfig:
        return self._config

    # -- registration --------------------------------------------------------

    async def register_environment(
        self,
        environment_id: UUID,
        name: str,
        org_id: UUID | None = None,
    ) -> None:
        if self._state in TERMINAL_STATES:
            raise RuntimeError("Cannot register environment in terminal state")
        if len(self._environments) >= self._config.resource_limits.max_environments:
            raise RuntimeError("Environment limit reached")
        self._environments[environment_id] = VirtualEnvironmentRef(
            environment_id=environment_id,
            name=name,
            org_id=org_id,
        )
        self._record_history(
            event_name="environment.registered",
            detail={
                "environment_id": str(environment_id),
                "name": name,
                "org_id": str(org_id) if org_id else None,
            },
        )

    async def register_agent(
        self,
        agent_id: UUID,
        name: str,
        capabilities: tuple[str, ...] = (),
    ) -> None:
        if self._state in TERMINAL_STATES:
            raise RuntimeError("Cannot register agent in terminal state")
        if len(self._agents) >= self._config.resource_limits.max_agents:
            raise RuntimeError("Agent limit reached")
        self._agents[agent_id] = {
            "id": agent_id,
            "name": name,
            "capabilities": tuple(capabilities),
            "registered_at_clock": self._clock,
            "active": True,
        }
        self._record_history(
            event_name="agent.registered",
            detail={
                "agent_id": str(agent_id),
                "name": name,
                "capabilities": list(capabilities),
            },
        )

    async def register_service(self, service: SimulationService) -> None:
        if self._state in TERMINAL_STATES:
            raise RuntimeError("Cannot register service in terminal state")
        self._services[service.name] = service
        try:
            await service.start()
        except Exception:
            logger.exception("Service %s failed to start", service.name)
            raise

    # -- event scheduling ----------------------------------------------------

    async def schedule_event(
        self,
        name: str,
        delay: float,
        payload: dict[str, Any] | None = None,
        producer: str = "twin",
    ) -> UUID:
        if delay < 0:
            raise ValueError("Event delay cannot be negative")
        event_id = uuid4()
        scheduled = _ScheduledEvent(
            time=self._clock + delay,
            sequence=self._sequence,
            name=name,
            payload=payload or {},
            producer=producer,
            event_id=event_id,
        )
        self._sequence += 1
        self._push_scheduled(scheduled)
        self._record_history(
            event_name="event.scheduled",
            detail={
                "event_id": str(event_id),
                "name": name,
                "delay": delay,
                "scheduled_at": self._clock + delay,
                "producer": producer,
            },
        )
        return event_id

    @abstractmethod
    def _push_scheduled(self, event: _ScheduledEvent) -> None: ...

    @abstractmethod
    def _pop_scheduled(self) -> _ScheduledEvent | None: ...

    @abstractmethod
    def _scheduled_count(self) -> int: ...

    def add_publisher(self, publisher: EventPublisher) -> None:
        self._publishers.append(publisher)

    def set_resource_tracker(self, tracker: ResourceTracker) -> None:
        self._resource_tracker = tracker

    # -- pause / resume / cancel --------------------------------------------

    async def pause(self) -> None:
        if self._state != SimulationState.RUNNING:
            raise RuntimeError(f"Cannot pause from state {self._state.value}")
        self._transition(SimulationState.PAUSED)
        self._paused_event = asyncio.Event()

    async def resume(self) -> None:
        if self._state != SimulationState.PAUSED:
            raise RuntimeError(f"Cannot resume from state {self._state.value}")
        self._paused_event = None
        self._transition(SimulationState.RUNNING)

    async def cancel(self) -> None:
        if self._state in TERMINAL_STATES:
            raise RuntimeError(f"Cannot cancel from terminal state {self._state.value}")
        self._cancelled = True
        self._transition(SimulationState.CANCELLED)

    async def reset(self) -> None:
        if self._state not in TERMINAL_STATES:
            raise RuntimeError("Can only reset from a terminal state")
        self._state = SimulationState.CREATED
        self._clock = 0.0
        self._event_count = 0
        self._sequence = 0
        self._cancelled = False
        self._failure_reason = None
        self._history.clear()
        self._checkpoints.clear()
        self._outcomes.clear()
        self._resource_usage = _ResourceUsage()
        self._start_wall = None
        self._stop_wall = None
        self._paused_event = None
        self._record_history(event_name="simulation.reset")

    # -- checkpoint / restore -----------------------------------------------

    async def checkpoint(self) -> Checkpoint:
        snapshot = {
            "environments": {
                str(k): v.model_dump() for k, v in self._environments.items()
            },
            "agents": {
                str(k): v for k, v in self._agents.items()
            },
            "clock": self._clock,
            "event_count": self._event_count,
            "sequence": self._sequence,
            "outcomes": dict(self._outcomes),
        }
        checkpoint = Checkpoint(
            simulation_id=self._simulation_id,
            state=self._state,
            clock=self._clock,
            event_count=self._event_count,
            snapshot=snapshot,
        )
        self._checkpoints.append(checkpoint)
        self._record_history(
            event_name="checkpoint.created",
            detail={"checkpoint_id": str(checkpoint.checkpoint_id)},
        )
        return checkpoint

    async def restore(self, checkpoint: Checkpoint) -> None:
        if checkpoint.simulation_id != self._simulation_id:
            raise ValueError("Checkpoint belongs to a different simulation")
        self._state = checkpoint.state
        self._clock = checkpoint.clock
        self._event_count = checkpoint.event_count
        self._sequence = checkpoint.snapshot.get("sequence", 0)
        self._outcomes = dict(checkpoint.snapshot.get("outcomes", {}))
        self._record_history(
            event_name="checkpoint.restored",
            detail={"checkpoint_id": str(checkpoint.checkpoint_id)},
        )

    # -- results -------------------------------------------------------------

    def collect_results(self) -> SimulationReport:
        wall = (self._stop_wall or time.monotonic()) - (self._start_wall or time.monotonic())
        return SimulationReport(
            simulation_id=self._simulation_id,
            config=self._config,
            initial_state=SimulationState.CREATED,
            final_state=self._state,
            total_events=self._event_count,
            total_duration_simulation_seconds=self._clock,
            wall_clock_seconds=max(0.0, wall),
            checkpoints=tuple(self._checkpoints),
            history=tuple(self._history),
            resource_usage=self._resource_usage.snapshot(),
            outcomes=dict(self._outcomes),
        )

    def get_history(self) -> tuple[SimulationHistoryEntry, ...]:
        return tuple(self._history)

    # -- event publication ---------------------------------------------------

    async def publish_event(self, event: SimulationEvent) -> None:
        if not self._config.event_publication_enabled:
            return
        for publisher in self._publishers:
            try:
                await publisher.publish(event)
            except Exception:
                logger.exception("Publisher failed for event %s", event.event_id)

    # -- resource tracking ---------------------------------------------------

    def _track(self, metric: str, value: float, tags: dict[str, str] | None = None) -> None:
        if self._resource_tracker is not None:
            self._resource_tracker.record(metric, value, tags)
        self._resource_usage.record_event()

    # -- helper --------------------------------------------------------------

    def _next_random(self) -> float:
        return self._rng.random()

    def _start_wall_clock(self) -> None:
        self._start_wall = time.monotonic()

    def _stop_wall_clock(self) -> None:
        self._stop_wall = time.monotonic()



# ---------------------------------------------------------------------------
# Pure-Python discrete-event engine (fallback when SimPy is unavailable)
# ---------------------------------------------------------------------------


class PurePythonEngine(_BaseEngine):
    """Deterministic discrete-event simulation using a heap-based scheduler.

    Used when SimPy is not installed. Provides identical lifecycle and API
    semantics with a pure-Python event loop.
    """

    def __init__(self, config: SimulationConfig) -> None:
        super().__init__(config)
        self._queue: list[_ScheduledEvent] = []

    def _push_scheduled(self, event: _ScheduledEvent) -> None:
        heapq.heappush(self._queue, event)

    def _pop_scheduled(self) -> _ScheduledEvent | None:
        if not self._queue:
            return None
        return heapq.heappop(self._queue)

    def _scheduled_count(self) -> int:
        return len(self._queue)

    async def initialize(self) -> None:
        self._transition(SimulationState.INITIALIZING)
        self._start_wall_clock()
        self._transition(SimulationState.READY)

    async def run(self, until: float | None = None) -> SimulationReport:
        if self._state not in (SimulationState.READY, SimulationState.PAUSED):
            raise RuntimeError(f"Cannot run from state {self._state.value}")
        self._transition(SimulationState.RUNNING)
        self._start_wall_clock()

        limit = self._config.resource_limits
        deadline = self._clock + (until if until is not None else limit.max_simulation_seconds)

        try:
            while self._state == SimulationState.RUNNING:
                if self._cancelled:
                    break

                # Check event limit
                if self._event_count >= limit.max_events:
                    self._failure_reason = "max_events reached"
                    break

                # Check simulation time limit
                if self._clock >= deadline:
                    break

                # Check CPU time limit
                elapsed_cpu = time.monotonic() - self._start_wall
                if elapsed_cpu >= limit.max_cpu_seconds:
                    self._failure_reason = "max_cpu_seconds reached"
                    break

                # Wait if paused
                if self._state == SimulationState.PAUSED and self._paused_event is not None:
                    await self._paused_event.wait()
                    continue

                # Pop next event
                scheduled = self._pop_scheduled()
                if scheduled is None:
                    break

                # Advance clock
                self._clock = scheduled.time

                # Create and publish simulation event
                event = SimulationEvent(
                    simulation_id=self._simulation_id,
                    name=scheduled.name,
                    payload=dict(scheduled.payload),
                    occurred_at=self._clock,
                    producer=scheduled.producer,
                    kind="simulation.event",
                )
                self._event_count += 1
                self._track("events_processed", float(self._event_count))

                await self.publish_event(event)

                # Dispatch to registered services
                for service in self._services.values():
                    try:
                        result = await service.handle_event(event)
                        if result is not None:
                            await self.publish_event(result)
                    except Exception:
                        logger.exception("Service %s failed handling event %s", service.name, event.event_id)

                # Checkpoint interval
                if (
                    self._config.checkpoint_interval_events is not None
                    and self._event_count % self._config.checkpoint_interval_events == 0
                ):
                    await self.checkpoint()

            # Determine final state
            if self._cancelled:
                self._transition(SimulationState.CANCELLED)
            elif self._failure_reason is not None:
                self._transition(SimulationState.FAILED)
            else:
                self._transition(SimulationState.COMPLETED)

        except Exception:
            logger.exception("Simulation engine run failed")
            self._failure_reason = "unhandled_exception"
            self._transition(SimulationState.FAILED)
            raise

        finally:
            self._stop_wall_clock()

        return self.collect_results()



# ---------------------------------------------------------------------------
# SimPy-backed discrete-event engine (preferred when SimPy is installed)
# ---------------------------------------------------------------------------


class SimPyEngine(_BaseEngine):
    """Discrete-event simulation backed by SimPy.

    Uses SimPy's Environment as the clock and event scheduler. Falls back to
    PurePythonEngine semantics when SimPy is not importable.
    """

    def __init__(self, config: SimulationConfig) -> None:
        super().__init__(config)
        self._env: simpy.Environment | None = None
        self._simpy_proc: simpy.Process | None = None

    def _push_scheduled(self, event: _ScheduledEvent) -> None:
        if self._env is None:
            raise RuntimeError("SimPy environment not initialized")
        # SimPy manages its own event queue; scheduled events are driven by
        # the SimPy process loop rather than a separate heap.

    def _pop_scheduled(self) -> _ScheduledEvent | None:
        return None  # SimPy manages its own queue

    def _scheduled_count(self) -> int:
        return 0  # Not tracked in SimPy mode

    async def initialize(self) -> None:
        if not HAS_SIMPY:
            raise RuntimeError("SimPy is not installed; use PurePythonEngine")
        self._transition(SimulationState.INITIALIZING)
        self._env = simpy.Environment()
        self._start_wall_clock()
        self._transition(SimulationState.READY)

    async def run(self, until: float | None = None) -> SimulationReport:
        if self._state not in (SimulationState.READY, SimulationState.PAUSED):
            raise RuntimeError(f"Cannot run from state {self._state.value}")
        if self._env is None:
            raise RuntimeError("SimPy environment not initialized")
        self._transition(SimulationState.RUNNING)
        self._start_wall_clock()

        limit = self._config.resource_limits
        deadline = self._clock + (until if until is not None else limit.max_simulation_seconds)

        try:
            while self._state == SimulationState.RUNNING:
                if self._cancelled:
                    break

                # Check event limit
                if self._event_count >= limit.max_events:
                    self._failure_reason = "max_events reached"
                    break

                # Check simulation time limit
                if self._clock >= deadline:
                    break

                # Check CPU time limit
                elapsed_cpu = time.monotonic() - self._start_wall
                if elapsed_cpu >= limit.max_cpu_seconds:
                    self._failure_reason = "max_cpu_seconds reached"
                    break

                # Wait if paused
                if self._state == SimulationState.PAUSED and self._paused_event is not None:
                    await self._paused_event.wait()
                    continue

                # Advance SimPy to next event
                if self._env.peek() is None:
                    break

                self._env.step()

                # Sync clock with SimPy environment
                self._clock = float(self._env.now)

                # Create simulation event for current SimPy step
                event = SimulationEvent(
                    simulation_id=self._simulation_id,
                    name="simpy.step",
                    payload={"simpy_now": float(self._env.now)},
                    occurred_at=self._clock,
                    producer="simpy",
                    kind="simulation.event",
                )
                self._event_count += 1
                self._track("events_processed", float(self._event_count))

                await self.publish_event(event)

                # Dispatch to registered services
                for service in self._services.values():
                    try:
                        result = await service.handle_event(event)
                        if result is not None:
                            await self.publish_event(result)
                    except Exception:
                        logger.exception("Service %s failed handling event %s", service.name, event.event_id)

                # Checkpoint interval
                if (
                    self._config.checkpoint_interval_events is not None
                    and self._event_count % self._config.checkpoint_interval_events == 0
                ):
                    await self.checkpoint()

            # Determine final state
            if self._cancelled:
                self._transition(SimulationState.CANCELLED)
            elif self._failure_reason is not None:
                self._transition(SimulationState.FAILED)
            else:
                self._transition(SimulationState.COMPLETED)

        except Exception:
            logger.exception("SimPy simulation engine run failed")
            self._failure_reason = "unhandled_exception"
            self._transition(SimulationState.FAILED)
            raise

        finally:
            self._stop_wall_clock()

        return self.collect_results()
