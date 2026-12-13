"""Wired performance workloads — synthetic, offline, mock-only.

Each factory returns a zero-arg callable (sync or async) suitable for
``digital_twin.benchmarks.latency_benchmark.BenchmarkHarness``. All
inputs are deterministic synthetic fixtures; nothing touches external
services, real data, or unauthorized targets.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4


def risk_score():
    """backend.core.risk_engine.score — pure six-signal aggregation."""
    from backend.contracts.gateway import Risk  # noqa: F401  (contract sanity)
    from backend.core.risk_engine import Observation, ScoringConfig, Signals, score

    now = datetime.now(UTC)
    obs = Observation(available=True, value=0.4, confidence=1, observed_at=now)
    signals = Signals(**dict.fromkeys(Signals.model_fields, obs))
    config = ScoringConfig()

    def workload():
        return score(signals, config, now)

    return workload


def gateway_eval():
    """SecurityGateway.evaluate end-to-end with deterministic mock ports."""
    from backend.contracts.gateway import Authorization, Check, Identity, Risk
    from backend.contracts.interfaces import InferenceRequest
    from backend.core.gateway_mocks import mock_services
    from backend.core.security_gateway import SecurityGateway
    from backend.llm_providers.base import ProviderConfig
    from backend.llm_providers.local_provider import LocalMockProvider
    from backend.llm_providers.provider_registry import ProviderRegistry

    org = uuid4()
    identity = Identity(organization_id=org, agent_ref=uuid4())
    request = InferenceRequest.model_validate(
        {"model": "local", "input": [{"content": "synthetic measurement"}]}
    )

    def fixed(value):
        async def _mock(*_):
            return value
        return _mock

    services = replace(
        mock_services(),
        identify=fixed(identity),
        security=fixed(Check(permitted=True)),
        privacy=fixed(Check(permitted=True)),
        risk=fixed(Risk(score=0.4)),
        authorize=fixed(Authorization(outcome="allow", policy_version="synthetic")),
        validate_output=fixed(Check(permitted=True)),
        publish=fixed(None),
    )
    registry = ProviderRegistry()
    registry.register("local", LocalMockProvider(), ProviderConfig())
    services = replace(services, process=registry.process)
    gateway = SecurityGateway(services)

    async def workload():
        result = await gateway.evaluate(request, "synthetic", request_id=uuid4())
        assert result.outcome == "allow"

    return workload


def event_delivery():
    """EventManager publish + receive over in-memory transport."""
    from backend.contracts.security_events import Event, EventFilter, Kind
    from backend.core.event_manager import EventManager
    from backend.core.event_transport import MemoryTransport
    from backend.database.event_delivery import MemoryDeliveryStore

    org = uuid4()
    manager = EventManager(MemoryDeliveryStore(), MemoryTransport())

    async def workload():
        async with manager.subscribe(org, EventFilter()) as receive:
            event = Event(
                kind=Kind.SECURITY_ASSESSED, producer="gateway",
                organization_id=org, correlation_id=uuid4(),
                subject_ref=uuid4(),
            )
            await manager.publish(org, event)
            got = await receive()
            assert got.event_id == event.event_id

    return workload


def policy_evaluate():
    """security PolicyEvaluator.evaluate against the default policy bundle."""
    from security.policies.config import load_bundle_pack
    from security.zero_trust.policy_engine import (
        AuthorizationRequest,
        PolicyEvaluator,
        ResourceRef,
    )

    org = uuid4()
    bundle = load_bundle_pack(
        "security/policies/default_policy.yaml", organization_id=org
    )
    request = AuthorizationRequest(
        organization_id=org,
        subject_ref=uuid4(),
        action="read",
        resource=ResourceRef(type="document", id="synthetic-doc-1",
                             organization_id=org),
    )
    evaluator = PolicyEvaluator()

    def workload():
        return evaluator.evaluate(request, bundle)

    return workload


def mcp_validate():
    """security ToolValidator.validate_arguments — schema check path."""
    from datetime import UTC, datetime

    from security.mcp_gateway.tool_registry import ToolRecord
    from security.mcp_gateway.tool_validator import ToolValidator

    tool = ToolRecord(
        tool_ref=uuid4(),
        organization_id=uuid4(),
        name="synthetic.lookup",
        version="1.0.0",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        registered_by=uuid4(),
        registered_at=datetime.now(UTC),
    )
    validator = ToolValidator()
    args = {"query": "synthetic benchmark input"}

    def workload():
        validator.validate_arguments(tool, args)

    return workload


def load_workload(runner: str):
    """Import ``module:function`` and return the workload callable."""
    module_name, _, func_name = runner.partition(":")
    import importlib

    module = importlib.import_module(module_name)
    factory = getattr(module, func_name)
    return factory()
