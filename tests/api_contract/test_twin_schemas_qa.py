"""Phase 5 digital-twin API-contract QA: request/response schemas and
twin domain DTOs — bounds, closed enums, frozen shapes, error envelope.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from digital_twin.api.schemas import (
    AgentRegistration,
    BenchmarkRequest,
    CreateSimulationRequest,
    DatasetGenerateRequest,
    PolicySimulateRequest,
    SimulationConfigRequest,
    TwinError,
    TwinErrorCode,
    TwinOk,
    VirtualEnterpriseConfig,
)
from digital_twin.simulator.types import (
    Checkpoint,
    ResourceLimit,
    SimulationConfig,
    SimulationEvent,
    SimulationHistoryEntry,
    SimulationReport,
    SimulationState,
)

pytestmark = [pytest.mark.api_contract]


class TestApiRequestSchemas:
    def test_create_simulation_bounds(self):
        CreateSimulationRequest(name="ok")
        with pytest.raises(ValidationError):
            CreateSimulationRequest(name="")
        with pytest.raises(ValidationError):
            CreateSimulationRequest(name="x" * 129)

    def test_config_request_bounds(self):
        SimulationConfigRequest()
        with pytest.raises(ValidationError):
            SimulationConfigRequest(duration_seconds=0)
        with pytest.raises(ValidationError):
            SimulationConfigRequest(duration_seconds=3601)
        with pytest.raises(ValidationError):
            SimulationConfigRequest(max_events=0)

    def test_benchmark_request_closed_literal(self):
        BenchmarkRequest(benchmark="latency")
        with pytest.raises(ValidationError):
            BenchmarkRequest(benchmark="shell_exec")
        with pytest.raises(ValidationError):
            BenchmarkRequest(benchmark="latency", profile="yolo")

    def test_virtual_enterprise_config_bounds(self):
        VirtualEnterpriseConfig(orgs=1)
        with pytest.raises(ValidationError):
            VirtualEnterpriseConfig(orgs=0)
        with pytest.raises(ValidationError):
            VirtualEnterpriseConfig(orgs=51)

    def test_dataset_export_literal(self):
        DatasetGenerateRequest(export_format="jsonl")
        with pytest.raises(ValidationError):
            DatasetGenerateRequest(export_format="exe")

    def test_agent_registration_bounds(self):
        AgentRegistration(name="a")
        with pytest.raises(ValidationError):
            AgentRegistration(name="")
        with pytest.raises(ValidationError):
            AgentRegistration(name="x" * 129)

    def test_policy_simulate_request_bounded(self):
        PolicySimulateRequest(baseline={"name": "b"},
                              candidate={"name": "c"},
                              requests=[{}] * 500)
        with pytest.raises(ValidationError):
            PolicySimulateRequest(baseline={}, candidate={},
                                  requests=[{}] * 501)

    def test_error_envelope_shape(self):
        err = TwinError(code=TwinErrorCode.UNAUTHORIZED, message="no")
        assert err.code.value == "twin.unauthorized"
        ok = TwinOk(ok=True)
        assert ok.ok is True


class TestDomainDtoBounds:
    def test_simulation_config_frozen_and_bounded(self):
        cfg = SimulationConfig(seed=1)
        assert cfg.environment_size == "small"
        with pytest.raises(ValidationError):
            SimulationConfig(environment_size="production")
        with pytest.raises(ValidationError):
            SimulationConfig(seed=-1)
        with pytest.raises(ValidationError):
            cfg.seed = 2  # frozen

    def test_resource_limit_bounds(self):
        ResourceLimit()
        with pytest.raises(ValidationError):
            ResourceLimit(max_simulation_seconds=0)
        with pytest.raises(ValidationError):
            ResourceLimit(max_memory_mb=8)

    def test_simulation_event_schema(self):
        ev = SimulationEvent(simulation_id=uuid4(), name="e",
                             occurred_at=1.0)
        assert ev.producer == "twin" and ev.kind == "simulation.event"
        env = ev.to_backend_event()
        assert env["schema_version"] == "1.0"
        assert "occurred_at" not in env  # envelope carries payload only
        with pytest.raises(ValidationError):
            SimulationEvent(simulation_id=uuid4(), name="", occurred_at=0)

    def test_checkpoint_and_report_shapes(self):
        cp = Checkpoint(simulation_id=uuid4(), state=SimulationState.READY,
                        clock=0.0, event_count=0)
        assert cp.checkpoint_id
        rep = SimulationReport(
            simulation_id=uuid4(), config=SimulationConfig(),
            initial_state=SimulationState.CREATED,
            final_state=SimulationState.COMPLETED, total_events=0,
            total_duration_simulation_seconds=0.0, wall_clock_seconds=0.0)
        assert rep.checkpoints == () and rep.history == ()

    def test_history_entry_bounds(self):
        he = SimulationHistoryEntry(sequence=0,
                                    state=SimulationState.CREATED,
                                    occurred_at=0.0)
        assert he.sequence == 0
        with pytest.raises(ValidationError):
            SimulationHistoryEntry(sequence=-1, state=SimulationState.CREATED,
                                   occurred_at=0.0)

    def test_generated_twin_event_schema_version(self):
        from digital_twin.synthetic_data.event_generator import ACTIVITY_KINDS
        gen = __import__(
            "digital_twin.synthetic_data.event_generator",
            fromlist=["EventGenerator", "EventGenConfig"])
        g = gen.EventGenerator(gen.EventGenConfig(
            seed=1, duration_hours=1, base_rate_per_hour=20)).generate()
        for e in g.events[:5]:
            assert e.schema_version == "1.0"
            assert e.producer == "twin"
            assert e.activity in ACTIVITY_KINDS
            assert e.ground_truth  # separate field, never in payload
