"""Digital-twin and research boundary tests.

INT-17 digital twin <-> simulation events: a real ``PurePythonEngine`` run
with a recording ``EventPublisher`` verifies the event contract the twin
emits toward backend consumers — simulation_id scoping, monotonic sim-clock
timestamps, bounded synthetic payloads, and the ``to_backend_event`` envelope.
INT-18 research experiments <-> MLflow: ``experiment_bridge`` logging through
the real ``ml_engine.training.tracking.ExperimentTracker`` — local backend
writes reproducible tracking artifacts; MLflow backend degrades gracefully
(no server) without losing the benchmark result.

MOCK-LABELED: the publisher is a recording double; benchmark results are
synthetic dicts; MLflow server is intentionally absent (local backend only).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from digital_twin.api.experiment_bridge import (
    TRACKING_EXPERIMENT,
    log_benchmark_run,
    log_scenario_run,
)
from digital_twin.simulator import (
    PurePythonEngine,
    ResourceLimit,
    SimulationConfig,
    SimulationState,
)
from digital_twin.simulator.types import SimulationEvent

pytestmark = [pytest.mark.integration]


def _run(coro):
    return asyncio.run(coro)


def _engine(**cfg):
    config = SimulationConfig(
        seed=11, name="int-boundary",
        resource_limits=ResourceLimit(max_events=5_000,
                                      max_simulation_seconds=30,
                                      max_cpu_seconds=15),
        **cfg)
    return PurePythonEngine(config)


class _Recorder:
    def __init__(self):
        self.events: list[SimulationEvent] = []

    async def publish(self, event: SimulationEvent) -> None:
        self.events.append(event)


class TestTwinSimulationEventBoundary:
    """INT-17."""

    def test_run_publishes_scoped_ordered_events(self):
        engine = _engine()
        recorder = _Recorder()
        engine.add_publisher(recorder)

        async def scenario():
            await engine.initialize()
            await engine.schedule_event("qa.tick", delay=0.5,
                                        payload={"synthetic": True})
            await engine.schedule_event("qa.tick", delay=1.0)
            await engine.run(until=5.0)

        _run(scenario())
        assert engine.state is SimulationState.COMPLETED
        events = recorder.events
        assert events, "expected published simulation events"
        for ev in events:
            assert ev.simulation_id == engine.simulation_id
            assert ev.producer == "twin"
            assert ev.occurred_at >= 0
            assert len(ev.payload) < 100  # bounded synthetic payloads
        times = [ev.occurred_at for ev in events]
        assert times == sorted(times), "events must be published in sim-clock order"

    def test_backend_event_envelope_is_metadata_only(self):
        engine = _engine()
        recorder = _Recorder()
        engine.add_publisher(recorder)

        async def scenario():
            await engine.initialize()
            await engine.schedule_event("qa.tick", delay=0.1)
            await engine.run(until=2.0)

        _run(scenario())
        envelope = recorder.events[0].to_backend_event()
        assert envelope["schema_version"] == "1.0"
        assert envelope["event_id"]
        # Envelope is metadata-only: no payload body, no credentials.
        assert "payload" not in envelope or envelope.get("payload") in (None, {})
        assert "credential" not in json.dumps(envelope).lower()
        assert "token" not in json.dumps(envelope).lower()

    def test_no_events_after_terminal_state(self):
        engine = _engine()
        recorder = _Recorder()
        engine.add_publisher(recorder)

        async def scenario():
            await engine.initialize()
            await engine.run(until=1.0)
            count_after = len(recorder.events)
            # Re-running a terminal simulation is refused — and publishes nothing.
            with pytest.raises(RuntimeError):
                await engine.run(until=2.0)
            assert len(recorder.events) == count_after

        _run(scenario())


def _benchmark_result():
    return {
        "name": "qa-boundary-bench",
        "profile": "synthetic",
        "workload": "boundary",
        "concurrency": 1,
        "repro_hash": "deadbeef" * 8,
        "dataset_version": "qa-v1",
        "metrics": {"latency_ms": {"p50": 1.5, "p95": 3.0},
                    "throughput": 100.0},
        "report": {"summary": "synthetic"},
    }


class TestResearchMlflowBoundary:
    """INT-18."""

    def test_local_backend_logs_reproducible_artifacts(self, tmp_path):
        summary = log_benchmark_run(
            _benchmark_result(), tracking_dir=tmp_path, backend="local")
        assert summary["status"] == "logged"
        assert summary["experiment"] == TRACKING_EXPERIMENT
        run_dir = tmp_path / summary["run_id"]
        assert run_dir.is_dir()
        # Local tracker leaves params/metrics on disk.
        assert any(run_dir.rglob("*")), "expected tracking artifacts"

    def test_mlflow_backend_degrades_without_server(self, tmp_path):
        """No MLflow server: result must be reported, never raised/lost."""
        summary = log_benchmark_run(
            _benchmark_result(), tracking_dir=tmp_path,
            backend="mlflow", tracking_uri="http://127.0.0.1:1")
        assert summary["status"] in {"logged", "error", "skipped"}
        assert "reason" in summary or summary["status"] == "logged"

    def test_scenario_run_logging(self, tmp_path):
        summary = log_scenario_run(
            {"suite": "qa-suite", "scenario_count": 3, "seed": 5,
             "repro_hash": "cafe" * 16, "metrics": {"pass_rate": 1.0}},
            tracking_dir=tmp_path, backend="local")
        assert summary["status"] == "logged"
        assert summary["run_id"].startswith("scen-qa-suite")

    def test_tracking_failure_never_raises(self, tmp_path):
        """A bogus tracking dir must degrade to an error summary, not crash."""
        bad = tmp_path / "blocked" / "\x00invalid"
        summary = log_benchmark_run(
            _benchmark_result(), tracking_dir=str(bad), backend="local")
        assert summary["status"] in {"logged", "error", "skipped"}
