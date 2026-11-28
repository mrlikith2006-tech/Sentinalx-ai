"""Offline microbenchmarks; run as python -m backend.verification.benchmarks."""
import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from statistics import median, quantiles
from time import perf_counter_ns
from uuid import uuid4

from backend.contracts.gateway import Authorization, Check, Identity, Risk
from backend.contracts.interfaces import InferenceRequest
from backend.contracts.security_events import Event, EventFilter, Kind
from backend.core.event_manager import EventManager
from backend.core.event_transport import MemoryTransport
from backend.core.gateway_mocks import mock_services
from backend.core.risk_engine import Observation, ScoringConfig, Signals, score
from backend.core.security_gateway import SecurityGateway
from backend.database.event_delivery import MemoryDeliveryStore
from backend.llm_providers.base import ProviderConfig
from backend.llm_providers.local_provider import LocalMockProvider
from backend.llm_providers.provider_registry import ProviderRegistry


async def measure(operation, samples=1000):
    for _ in range(100):
        await operation()
    durations = []
    for _ in range(samples):
        start = perf_counter_ns()
        await operation()
        durations.append((perf_counter_ns() - start) / 1000)
    return {"samples": samples, "median_us": round(median(durations), 2),
            "p95_us": round(quantiles(durations, n=100, method="inclusive")[94], 2)}


async def main():
    org = uuid4()
    identity = Identity(organization_id=org, agent_ref=uuid4())
    now = datetime.now(UTC)
    observation = Observation(available=True, value=0.4, confidence=1, observed_at=now)
    signals = Signals(**dict.fromkeys(Signals.model_fields, observation))
    config = ScoringConfig()

    async def risk():
        score(signals, config, now)

    manager = EventManager(MemoryDeliveryStore(), MemoryTransport())
    registry = ProviderRegistry()
    registry.register("local", LocalMockProvider(), ProviderConfig())

    def fixed(value):
        async def mock(*_):
            return value
        return mock

    services = replace(mock_services(), identify=fixed(identity), security=fixed(Check(permitted=True)),
        privacy=fixed(Check(permitted=True)), risk=fixed(Risk(score=0.4)),
        authorize=fixed(Authorization(outcome="allow", policy_version="synthetic")),
        process=registry.process, validate_output=fixed(Check(permitted=True)), publish=fixed(None))
    gateway = SecurityGateway(services)
    request = InferenceRequest.model_validate({"model":"local", "input":[{"content":"synthetic measurement"}]})

    async def inference():
        result = await gateway.evaluate(request, "synthetic", request_id=uuid4())
        assert result.outcome == "allow"

    async with manager.subscribe(org, EventFilter()) as receive:
        async def delivery():
            event = Event(kind=Kind.SECURITY_ASSESSED, producer="gateway", organization_id=org,
                          correlation_id=uuid4(), subject_ref=uuid4())
            await manager.publish(org, event)
            assert (await receive()).event_id == event.event_id

        print(json.dumps({"risk_six_signals": await measure(risk), "gateway_mock_allow": await measure(inference),
                          "event_publish_receive_memory": await measure(delivery)}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
