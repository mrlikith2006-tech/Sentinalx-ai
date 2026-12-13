"""Phase 5 digital-twin QA: simulation engine lifecycle, scheduling,
clock, pause/resume/cancel/reset, checkpoint/restore, and resource
limits. SimPy is not installed in this environment, so the deterministic
PurePythonEngine is exercised; the SimPyEngine surface is verified
statically (it fails closed when SimPy is absent).
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from digital_twin.simulator.simulation_engine import (
    HAS_SIMPY,
    PurePythonEngine,
    SimPyEngine,
)
from digital_twin.simulator.types import (
    TERMINAL_STATES,
    TRANSITIONS,
    Checkpoint,
    ResourceLimit,
    SimulationConfig,
    SimulationService,
    SimulationState,
)

pytestmark = [pytest.mark.unit]


def _run(coro):
    return asyncio.run(coro)


def make_engine(**cfg_kw):
    limits = cfg_kw.pop("resource_limits", None)
    config = SimulationConfig(
        seed=7, name="qa-sim",
        resource_limits=limits or ResourceLimit(max_events=10_000,
                                                max_simulation_seconds=60,
                                                max_cpu_seconds=30),
        **cfg_kw)
    return PurePythonEngine(config)


def init(e):
    _run(e.initialize())
    return e


class RecordingPublisher:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)


class EchoService(SimulationService):
    name = "echo"

    def __init__(self):
        self.seen = []
        self.started = False
        self.stopped = False

    async def start(self):
        self.started = True

    async def stop(self):
        self.stopped = True

    async def handle_event(self, event):
        self.seen.append(event.name)


class FailingService(SimulationService):
    name = "failer"

    async def start(self):
        pass

    async def stop(self):
        pass

    async def handle_event(self, event):
        raise RuntimeError("service boom")


class TestLifecycle:
    def test_initial_state_created(self):
        e = make_engine()
        assert e.state == SimulationState.CREATED
        assert e.clock == 0.0 and e.event_count == 0

    def test_initialize_transitions_to_ready(self):
        e = init(make_engine())
        assert e.state == SimulationState.READY

    def test_transition_table_is_closed(self):
        # Terminal states have no outgoing transitions.
        for s in TERMINAL_STATES:
            assert TRANSITIONS[s] == frozenset()
        # CREATED cannot jump straight to RUNNING.
        assert SimulationState.RUNNING not in TRANSITIONS[SimulationState.CREATED]

    def test_invalid_transition_rejected(self):
        e = make_engine()
        with pytest.raises(RuntimeError, match="Invalid state transition"):
            e._transition(SimulationState.RUNNING)

    def test_double_initialize_rejected(self):
        e = init(make_engine())
        with pytest.raises(RuntimeError, match="Invalid state transition"):
            _run(e.initialize())

    def test_run_before_initialize_rejected(self):
        e = make_engine()
        with pytest.raises(RuntimeError, match="Cannot run"):
            _run(e.run())

    def test_history_records_transitions(self):
        e = init(make_engine())
        names = [h.event_name for h in e.get_history()]
        assert "transition:created->initializing" in names
        assert "transition:initializing->ready" in names


class TestSchedulingAndClock:
    def test_events_processed_in_time_order(self):
        e = init(make_engine())
        pub = RecordingPublisher()
        e.add_publisher(pub)
        _run(e.schedule_event("late", 10.0))
        _run(e.schedule_event("early", 1.0))
        _run(e.schedule_event("mid", 5.0))
        rep = _run(e.run())
        assert [ev.name for ev in pub.events] == ["early", "mid", "late"]
        assert rep.total_events == 3
        assert rep.final_state == SimulationState.COMPLETED
        # Clock advanced to latest scheduled time.
        assert e.clock == 10.0

    def test_same_time_events_fifo_by_sequence(self):
        e = init(make_engine())
        pub = RecordingPublisher()
        e.add_publisher(pub)
        for n in ("a", "b", "c"):
            _run(e.schedule_event(n, 1.0))
        _run(e.run())
        assert [ev.name for ev in pub.events] == ["a", "b", "c"]

    def test_negative_delay_rejected(self):
        e = init(make_engine())
        with pytest.raises(ValueError, match="negative"):
            _run(e.schedule_event("bad", -1.0))

    def test_event_payload_and_producer(self):
        e = init(make_engine())
        pub = RecordingPublisher()
        e.add_publisher(pub)
        _run(e.schedule_event("evt", 0.5, {"k": "v"}, producer="qa"))
        _run(e.run())
        ev = pub.events[0]
        assert ev.payload == {"k": "v"} and ev.producer == "qa"
        assert ev.simulation_id == e.simulation_id
        assert ev.occurred_at == pytest.approx(0.5)

    def test_empty_queue_completes_immediately(self):
        e = init(make_engine())
        rep = _run(e.run())
        assert rep.final_state == SimulationState.COMPLETED
        assert rep.total_events == 0

    def test_run_until_bounds_clock(self):
        e = init(make_engine())
        pub = RecordingPublisher()
        e.add_publisher(pub)
        for i in range(5):
            _run(e.schedule_event(f"e{i}", float(i + 1)))
        rep = _run(e.run(until=2.5))
        # Deadline is checked against the *current* clock before popping, so
        # the event that crosses the deadline still executes (t=3 > 2.5).
        # Pinned actual semantics; see multimodal/twin evidence notes.
        assert rep.total_events == 3
        assert e.clock == 3.0


class TestPauseResumeCancel:
    @pytest.mark.xfail(strict=True, reason="D-TWIN-1: pause mid-run crashes run() "
                       "(paused->completed invalid transition); owner: Cline")
    def test_pause_during_run_then_resume_completes(self):
        """D-TWIN-1 (strict xfail, owner: Cline): pausing mid-run exits the
        run loop with state PAUSED, then _transition(COMPLETED) raises
        'paused -> completed' and the engine is unrecoverable."""
        e = init(make_engine())

        class Pauser(SimulationService):
            name = "pauser"

            def __init__(self, eng):
                self.eng = eng
                self.done = False

            async def start(self):
                pass

            async def stop(self):
                pass

            async def handle_event(self, event):
                if not self.done:
                    self.done = True
                    await self.eng.pause()

        _run(e.register_service(Pauser(e)))
        _run(e.schedule_event("x", 0.1))
        _run(e.schedule_event("y", 0.2))

        async def drive():
            task = asyncio.create_task(e.run())
            await asyncio.sleep(0.2)
            assert e.state == SimulationState.PAUSED
            await e.resume()
            return await asyncio.wait_for(task, timeout=2.0)

        rep = _run(drive())
        assert rep.final_state == SimulationState.COMPLETED
        assert rep.total_events == 2

    @pytest.mark.xfail(strict=True, reason="D-TWIN-2: cancel mid-run double-"
                       "transitions (cancelled->cancelled invalid); owner: Cline")
    def test_cancel_during_run_reaches_cancelled(self):
        """D-TWIN-2 (strict xfail, owner: Cline): cancel() transitions to
        CANCELLED, then the run loop re-transitions CANCELLED -> CANCELLED
        which is invalid and crashes run() instead of returning a report."""
        e = init(make_engine())

        class Canceller(SimulationService):
            name = "canceller"

            def __init__(self, eng):
                self.eng = eng
                self.done = False

            async def start(self):
                pass

            async def stop(self):
                pass

            async def handle_event(self, event):
                if not self.done:
                    self.done = True
                    await self.eng.cancel()

        _run(e.register_service(Canceller(e)))
        for i in range(5):
            _run(e.schedule_event(f"e{i}", float(i)))
        rep = _run(asyncio.wait_for(e.run(), timeout=5.0))
        assert rep.final_state == SimulationState.CANCELLED

    def test_pause_from_non_running_rejected(self):
        e = init(make_engine())
        with pytest.raises(RuntimeError, match="Cannot pause"):
            _run(e.pause())

    def test_resume_from_non_paused_rejected(self):
        e = init(make_engine())
        with pytest.raises(RuntimeError, match="Cannot resume"):
            _run(e.resume())

    def test_cancel_from_ready(self):
        e = init(make_engine())
        _run(e.cancel())
        assert e.state == SimulationState.CANCELLED
        assert e.state in TERMINAL_STATES

    def test_cancel_terminal_rejected(self):
        e = init(make_engine())
        _run(e.cancel())
        with pytest.raises(RuntimeError, match="Cannot cancel"):
            _run(e.cancel())


class TestResetAndCheckpoint:
    def test_reset_only_from_terminal(self):
        e = init(make_engine())
        with pytest.raises(RuntimeError, match="terminal"):
            _run(e.reset())
        _run(e.cancel())
        _run(e.reset())
        assert e.state == SimulationState.CREATED
        assert e.clock == 0.0 and e.event_count == 0
        assert e.get_history()  # reset entry recorded

    def test_checkpoint_roundtrip(self):
        e = init(make_engine())
        _run(e.register_environment(uuid4(), "env-1"))
        _run(e.register_agent(uuid4(), "agent-1", ("read",)))
        _run(e.schedule_event("x", 1.0))
        cp = _run(e.checkpoint())
        assert isinstance(cp, Checkpoint)
        assert cp.clock == 0.0 and cp.state == SimulationState.READY
        # Tampered checkpoint from another sim rejected.
        other = make_engine()
        other._simulation_id = uuid4()
        with pytest.raises(ValueError, match="different simulation"):
            _run(e.restore(Checkpoint(
                simulation_id=other._simulation_id, state=e.state,
                clock=5.0, event_count=9)))
        # Restore own checkpoint works.
        _run(e.restore(cp))
        assert e.clock == cp.clock

    def test_checkpoint_interval_auto(self):
        e = init(make_engine(checkpoint_interval_events=2))
        for i in range(5):
            _run(e.schedule_event(f"e{i}", 0.1))
        rep = _run(e.run())
        assert len(rep.checkpoints) == 2  # at events 2 and 4


class TestResourceLimits:
    def test_max_events_fails_simulation(self):
        e = init(make_engine(resource_limits=ResourceLimit(
            max_events=3, max_simulation_seconds=60, max_cpu_seconds=30)))
        pub = RecordingPublisher()
        e.add_publisher(pub)
        for i in range(10):
            _run(e.schedule_event(f"e{i}", 0.1))
        rep = _run(e.run())
        assert rep.final_state == SimulationState.FAILED
        assert rep.total_events == 3  # stopped at limit

    def test_max_agents_enforced(self):
        e = init(make_engine(resource_limits=ResourceLimit(
            max_agents=2, max_events=100, max_simulation_seconds=60,
            max_cpu_seconds=30)))
        _run(e.register_agent(uuid4(), "a1"))
        _run(e.register_agent(uuid4(), "a2"))
        with pytest.raises(RuntimeError, match="Agent limit"):
            _run(e.register_agent(uuid4(), "a3"))

    def test_max_environments_enforced(self):
        e = init(make_engine(resource_limits=ResourceLimit(
            max_environments=1, max_events=100, max_simulation_seconds=60,
            max_cpu_seconds=30)))
        _run(e.register_environment(uuid4(), "env1"))
        with pytest.raises(RuntimeError, match="Environment limit"):
            _run(e.register_environment(uuid4(), "env2"))

    def test_registration_blocked_in_terminal_state(self):
        e = init(make_engine())
        _run(e.cancel())
        with pytest.raises(RuntimeError, match="terminal"):
            _run(e.register_agent(uuid4(), "late"))


class TestServicesAndPublishing:
    def test_service_receives_events(self):
        e = init(make_engine())
        svc = EchoService()
        _run(e.register_service(svc))
        assert svc.started is True
        _run(e.schedule_event("hello", 0.1))
        _run(e.run())
        assert svc.seen == ["hello"]

    def test_failing_service_does_not_crash_simulation(self):
        e = init(make_engine())
        _run(e.register_service(FailingService()))
        _run(e.schedule_event("x", 0.1))
        rep = _run(e.run())
        assert rep.final_state == SimulationState.COMPLETED

    def test_publisher_failure_isolated(self):
        e = init(make_engine())

        class BadPublisher:
            async def publish(self, event):
                raise RuntimeError("sink down")

        e.add_publisher(BadPublisher())
        _run(e.schedule_event("x", 0.1))
        rep = _run(e.run())
        assert rep.final_state == SimulationState.COMPLETED

    def test_event_publication_disabled(self):
        e = init(make_engine(event_publication_enabled=False))
        pub = RecordingPublisher()
        e.add_publisher(pub)
        _run(e.schedule_event("x", 0.1))
        _run(e.run())
        assert pub.events == []
        assert e.event_count == 1

    def test_report_contents(self):
        e = init(make_engine())
        _run(e.schedule_event("x", 1.0))
        rep = _run(e.run())
        assert rep.simulation_id == e.simulation_id
        assert rep.initial_state == SimulationState.CREATED
        assert rep.final_state == SimulationState.COMPLETED
        assert rep.total_duration_simulation_seconds == pytest.approx(1.0)
        assert rep.wall_clock_seconds >= 0
        assert rep.resource_usage["events_processed"] == 1.0


class TestReproducibility:
    def test_same_seed_same_event_sequence(self):
        def run_once():
            e = init(make_engine())
            pub = RecordingPublisher()
            e.add_publisher(pub)
            for i in range(5):
                _run(e.schedule_event(f"e{i}", float(i)))
            _run(e.run())
            return [(ev.name, ev.occurred_at) for ev in pub.events]

        assert run_once() == run_once()

    def test_rng_deterministic(self):
        e1, e2 = make_engine(), make_engine()
        assert [e1._next_random() for _ in range(5)] == \
               [e2._next_random() for _ in range(5)]


class TestSimPySurface:
    def test_simpy_engine_fails_closed_without_simpy(self):
        if HAS_SIMPY:
            pytest.skip("SimPy installed; failure path not exercised")
        e = SimPyEngine(SimulationConfig(seed=1))
        with pytest.raises(RuntimeError, match="SimPy is not installed"):
            _run(e.initialize())
