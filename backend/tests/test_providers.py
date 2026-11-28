import asyncio
from dataclasses import replace
from typing import Literal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from backend.config import Settings
from backend.contracts.gateway import Authorization, Check, Context, Identity, Risk
from backend.contracts.interfaces import InferenceRequest
from backend.core.exceptions import ApiError
from backend.core.gateway_mocks import mock_services
from backend.core.security_gateway import SecurityGateway
from backend.llm_providers.base import (
    BeforeDispatchError,
    DispatchRejected,
    ProviderConfig,
    ProviderUnavailable,
    StreamChunk,
)
from backend.llm_providers.local_provider import LocalMockProvider
from backend.llm_providers.provider_registry import CircuitBreaker, ProviderRegistry


def setup(config=None, outcome: Literal["allow", "deny", "approval_required"]="allow", adapter=None):
    registry = ProviderRegistry()
    registry.register("local", adapter or LocalMockProvider(), config or ProviderConfig())
    check = AsyncMock(return_value=Check(permitted=True))
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    services = replace(mock_services(), identify=AsyncMock(return_value=identity),
                       security=check, privacy=check, risk=AsyncMock(return_value=Risk(score=0)),
                       authorize=AsyncMock(return_value=Authorization(outcome=outcome, policy_version="fixture")),
                       process=registry.process, validate_output=check, publish=AsyncMock())
    return registry, SecurityGateway(services)


def request():
    return InferenceRequest.model_validate({"model": "local", "input": [{"content": "synthetic fixture"}]})


def run(gateway):
    return asyncio.run(gateway.evaluate(request(), "fixture", request_id=uuid4()))


@pytest.mark.parametrize("stream", [False, True])
def test_authorized_result(stream):
    registry, gateway = setup(ProviderConfig(use_stream=stream))
    result = run(gateway)
    assert result.output == "Synthetic local response."
    assert result.usage is not None and result.latency_ms is not None
    assert result.usage.input_tokens == 2 and result.usage.source == "estimated"
    assert result.latency_ms >= 0 and registry.status()["local"].last_success


def test_direct_and_denied_calls():
    registry, gateway = setup(outcome="deny")
    context = Context(organization_id=uuid4(), agent_ref=uuid4(), decision_id=uuid4(), request_id=uuid4())
    from backend.llm_providers.base import ProviderRequest
    with pytest.raises(DispatchRejected):
        asyncio.run(LocalMockProvider().generate(ProviderRequest(
            decision_id=context.decision_id, model="local", messages=request().input)))
    with pytest.raises(DispatchRejected):
        asyncio.run(registry.process(context, request()))
    with pytest.raises(ApiError) as exc:
        run(gateway)
    assert exc.value.status == 403 and registry.status()["local"].last_success is None


def test_retry_policy():
    adapter = LocalMockProvider()
    generate = adapter._generate

    async def flaky(req):
        if mock_generate.await_count == 1:
            raise BeforeDispatchError()
        return await generate(req)

    mock_generate = AsyncMock(side_effect=flaky)
    adapter._generate = mock_generate
    _, gateway = setup(ProviderConfig(retries=1), adapter=adapter)
    assert run(gateway).output
    assert adapter._generate.await_count == 2
    adapter._generate = AsyncMock(side_effect=ConnectionError())
    with pytest.raises(ApiError):
        run(gateway)
    adapter._generate.assert_awaited_once()


def test_deadline_opens_circuit():
    async def slow(req):
        await asyncio.sleep(1)
    adapter = LocalMockProvider()
    adapter._generate = AsyncMock(side_effect=slow)
    registry, gateway = setup(ProviderConfig(timeout_seconds=0.01, failure_threshold=1, retries=2), adapter=adapter)
    with pytest.raises(ApiError) as exc:
        run(gateway)
    assert exc.value.code == "timeout"
    assert registry.status()["local"].circuit == "open"
    with pytest.raises(ApiError):
        run(gateway)
    adapter._generate.assert_awaited_once()


def test_half_open_allows_one_probe(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("backend.llm_providers.provider_registry.monotonic", lambda: now[0])
    breaker = CircuitBreaker(ProviderConfig(failure_threshold=1, cooldown_seconds=1))
    old = breaker.admit()
    breaker.finish(old, False)
    now[0] = 2
    probe = breaker.admit()
    with pytest.raises(ProviderUnavailable):
        breaker.admit()
    breaker.finish(old, True)
    assert breaker.probing
    breaker.finish(probe, True)
    assert breaker.state == "closed"


def test_incomplete_stream_withheld():
    class Incomplete(LocalMockProvider):
        async def _stream(self, request):
            yield StreamChunk(content="partial")
    _, gateway = setup(ProviderConfig(use_stream=True), adapter=Incomplete())
    with pytest.raises(ApiError):
        run(gateway)


def test_environment_config(monkeypatch):
    monkeypatch.setenv("SENTINEL_LOCAL_PROVIDER", '{"use_stream":true,"retries":1}')
    assert Settings.from_env().local_provider == ProviderConfig(use_stream=True, retries=1)
