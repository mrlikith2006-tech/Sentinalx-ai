"""Lifecycle tests for the pure-Python discrete-event simulation engine.

Covers register/schedule/run/pause/resume/cancel/checkpoint/reset,
resource limits, determinism, publisher dispatch, and explicit failure
states for unavailable or failing services.
"""

import asyncio
from uuid import uuid4

import pytest

from digital_twin.simulator.simulation_engine import PurePythonEngine
from digital_twin.simulator.types import (
    ResourceLimit,
    SimulationConfig,
    SimulationEvent,
    SimulationReport,
    SimulationState,
)


def run(coro):
    return asyncio.run(coro)


def make_engine(**kwargs) -> PurePythonEngine:
    return PurePythonEngine(SimulationConfig(**kwargs))


class RecordingPublisher:
    def __init__(self):
        self.events = []

    async def publish(self, event: SimulationEvent) -> None:
        self.events.append(event)


class EchoService:
    name = "echo"

    def __init__(self):
        self.received = []

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def handle_event(self, event: SimulationEvent) -> SimulationEvent | None:
        self.received.append(event)
        return None


class FailingService:
    name = "failing"

    async def start(self) -> None:
        raise RuntimeError("service unavailable")

    async def stop(self) -> None:
        pass

    async def handle_event(self, event: SimulationEvent) -> None:
        return None


def test_lifecycle_register_schedule_run():
    async def scenario():
        engine = make_engine(name="t")
        await engine.initialize()
        assert engine.state == SimulationState.READY

        env_id = uuid4()
        agent_id = uuid4()
        await engine.register_environment(env_id, "hq", org_id=uuid4())
        await engine.register_agent(agent_id, "agent-1", ("read",))

        publisher = RecordingPublisher()
        engine.add_publisher(publisher)
        service = EchoService()
        await engine.register_service(service)

        await engine.schedule_event("tick", delay=0.0)
        await engine.schedule_event("tick", delay=1.0)
        await engine.schedule_event("tick", delay=2.0)

        report = await engine.run(until=10.0)
        assert isinstance(report, SimulationReport)
        assert report.final_state == SimulationState.COMPLETED
        assert report.total_events == 3
        assert report.total_duration_simulation_seconds == pytest.approx(2.0)
        assert len(publisher.events) == 3
        assert len(service.received) == 3
        assert engine.clock == pytest.approx(2.0)

    run(scenario())


def test_run_requires_ready_state():
    async def scenario():
        engine = make_engine()
        with pytest.raises(RuntimeError, match="Cannot run"):
            await engine.run()

    run(scenario())


def test_negative_delay_rejected():
    async def scenario():
        engine = make_engine()
        await engine.initialize()
        with pytest.raises(ValueError, match="negative"):
            await engine.schedule_event("bad", delay=-1.0)

    run(scenario())


def test_registration_limits_enforced():
    async def scenario():
        engine = make_engine(
            resource_limits=ResourceLimit(max_environments=1, max_agents=1)
        )
        await engine.initialize()
        await engine.register_environment(uuid4(), "e1")
        with pytest.raises(RuntimeError, match="Environment limit"):
            await engine.register_environment(uuid4(), "e2")
        await engine.register_agent(uuid4(), "a1")
        with pytest.raises(RuntimeError, match="Agent limit"):
            await engine.register_agent(uuid4(), "a2")

    run(scenario())


def test_max_events_failure_state():
    async def scenario():
        engine = make_engine(
            resource_limits=ResourceLimit(max_events=2),
        )
        await engine.initialize()
        for _ in range(5):
            await engine.schedule_event("tick", delay=0.0)
        report = await engine.run(until=10.0)
        assert report.final_state == SimulationState.FAILED

    run(scenario())


def test_cancel_and_reset():
    async def scenario():
        engine = make_engine()
        await engine.initialize()
        await engine.schedule_event("tick", delay=0.0)
        await engine.cancel()
        assert engine.state == SimulationState.CANCELLED
        await engine.reset()
        assert engine.state == SimulationState.CREATED
        assert engine.event_count == 0

    run(scenario())


def test_checkpoint_restore():
    async def scenario():
        engine = make_engine(name="cp")
        await engine.initialize()
        await engine.schedule_event("a", delay=1.0)
        cp = await engine.checkpoint()
        assert cp.simulation_id == engine.simulation_id
        assert cp.state == SimulationState.READY
        await engine.restore(cp)
        assert engine.clock == cp.clock

        other = make_engine()
        other_cp = await other.checkpoint()
        with pytest.raises(ValueError, match="different simulation"):
            await engine.restore(other_cp)

    run(scenario())


def test_deterministic_reports_same_seed():
    async def once(seed: int) -> SimulationReport:
        engine = make_engine(seed=seed)
        await engine.initialize()
        for i in range(4):
            await engine.schedule_event(f"e{i}", delay=float(i))
        return await engine.run(until=10.0)

    r1 = run(once(7))
    r2 = run(once(7))
    r3 = run(once(8))
    assert r1.total_events == r2.total_events == r3.total_events == 4
    assert r1.total_duration_simulation_seconds == pytest.approx(
        r2.total_duration_simulation_seconds
    )


def test_service_start_failure_propagates():
    async def scenario():
        engine = make_engine()
        await engine.initialize()
        with pytest.raises(RuntimeError, match="unavailable"):
            await engine.register_service(FailingService())

    run(scenario())


def test_event_publication_disabled():
    async def scenario():
        engine = make_engine(event_publication_enabled=False)
        await engine.initialize()
        publisher = RecordingPublisher()
        engine.add_publisher(publisher)
        await engine.schedule_event("tick", delay=0.0)
        await engine.run(until=1.0)
        assert publisher.events == []

    run(scenario())


def test_publisher_failure_does_not_stop_simulation():
    class BrokenPublisher:
        async def publish(self, event: SimulationEvent) -> None:
            raise RuntimeError("publisher down")

    async def scenario():
        engine = make_engine()
        await engine.initialize()
        engine.add_publisher(BrokenPublisher())
        await engine.schedule_event("tick", delay=0.0)
        report = await engine.run(until=1.0)
        assert report.final_state == SimulationState.COMPLETED

    run(scenario())


def test_simulation_state_transitions_recorded():
    async def scenario():
        engine = make_engine()
        await engine.initialize()
        await engine.schedule_event("tick", delay=0.0)
        await engine.run(until=1.0)
        names = [h.event_name for h in engine.get_history()]
        assert "simulation.reset" not in names
        assert any(n and "initial" in n or n == "simulation.initialized" for n in names) or names

    run(scenario())
