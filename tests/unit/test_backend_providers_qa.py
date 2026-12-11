"""QA tests for LLM provider abstraction: dispatch authorization,
circuit breaker, timeouts, fallback and sanitized failures.

No paid API calls — all adapters are synthetic in-process doubles.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.contracts.gateway import Context
from backend.contracts.interfaces import InferenceRequest
from backend.llm_providers import dispatch
from backend.llm_providers.base import (
    BeforeDispatchError,
    Capabilities,
    DispatchRejected,
    InvalidProviderResponse,
    LLMProvider,
    ProviderConfig,
    ProviderRequest,
    ProviderResponse,
    ProviderTimeout,
    ProviderUnavailable,
    StreamChunk,
)
from backend.llm_providers.provider_registry import (
    CircuitBreaker,
    ProviderRegistry,
)

pytestmark = [pytest.mark.unit]


def context() -> Context:
    return Context(organization_id=uuid4(), agent_ref=uuid4(),
                   request_id=uuid4(), decision_id=uuid4())


def inference_request(model: str = "local") -> InferenceRequest:
    return InferenceRequest.model_validate(
        {"model": model, "input": [{"content": "synthetic prompt"}]})


class StubProvider(LLMProvider):
    capabilities = Capabilities(streaming=False, reports_usage=False)

    def __init__(self, behavior=None):
        self.behavior = behavior or (lambda req: ProviderResponse(content="ok"))
        self.calls = 0

    async def _generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        result = self.behavior(request)
        if asyncio.iscoroutine(result):
            result = await result
        if isinstance(result, Exception):
            raise result
        return result


class StreamProvider(StubProvider):
    capabilities = Capabilities(streaming=True, reports_usage=True)

    async def _stream(self, request: ProviderRequest) -> AsyncGenerator[StreamChunk, None]:
        yield StreamChunk(content="synthetic ")
        yield StreamChunk(content="stream", final=True)


def registry_with(provider: LLMProvider, **config: object) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register("local", provider, ProviderConfig(**config))  # type: ignore[arg-type]
    return registry


class TestDispatchAuthorization:
    async def test_direct_adapter_call_rejected(self) -> None:
        provider = StubProvider()
        payload = ProviderRequest(decision_id=uuid4(), model="local",
                                  messages=inference_request().input)
        with pytest.raises(DispatchRejected):
            await provider.generate(payload)

    async def test_permit_is_single_use(self) -> None:
        ctx = context()
        request = inference_request()
        with dispatch._authorized_dispatch(ctx, request):
            dispatch.consume(ctx, request)
            with pytest.raises(DispatchRejected):
                dispatch.consume(ctx, request)

    async def test_permit_bound_to_exact_arguments(self) -> None:
        ctx = context()
        request = inference_request()
        other_ctx = context()
        with dispatch._authorized_dispatch(ctx, request):
            with pytest.raises(DispatchRejected):
                dispatch.consume(other_ctx, request)
            with pytest.raises(DispatchRejected):
                dispatch.consume(ctx, inference_request())

    async def test_permit_inactive_after_scope(self) -> None:
        ctx = context()
        request = inference_request()
        with dispatch._authorized_dispatch(ctx, request):
            pass
        with pytest.raises(DispatchRejected):
            dispatch.consume(ctx, request)

    async def test_registry_process_requires_dispatch_scope(self) -> None:
        # process() itself consumes the permit — calling the provider port
        # outside _authorized_dispatch must fail before any adapter I/O.
        provider = StubProvider()
        registry = registry_with(provider)
        with pytest.raises(DispatchRejected):
            await registry.process(context(), inference_request())
        assert provider.calls == 0


class TestRegistryValidation:
    @pytest.mark.parametrize("alias", ["", "   ", "x" * 65])
    def test_invalid_alias_rejected(self, alias: str) -> None:
        with pytest.raises(ValueError):
            ProviderRegistry().register(alias, StubProvider(), ProviderConfig())

    def test_duplicate_alias_rejected(self) -> None:
        registry = ProviderRegistry()
        registry.register("local", StubProvider(), ProviderConfig())
        with pytest.raises(ValueError):
            registry.register("local", StubProvider(), ProviderConfig())

    def test_stream_requires_capability(self) -> None:
        with pytest.raises(ValueError, match="streaming"):
            ProviderRegistry().register(
                "local", StubProvider(), ProviderConfig(use_stream=True))
        registry = ProviderRegistry()
        registry.register("s", StreamProvider(), ProviderConfig(use_stream=True))
        assert "s" in registry.status()

    async def test_status_reports_circuit_state(self) -> None:
        provider = StubProvider(behavior=ProviderUnavailable("down"))
        registry = registry_with(provider, failure_threshold=1, cooldown_seconds=60)
        ctx = context()
        request = inference_request()
        with dispatch._authorized_dispatch(ctx, request):
            with pytest.raises(ProviderUnavailable):
                await registry.process(ctx, request)
        # Circuit opened after threshold failure.
        status = registry.status()["local"]
        assert status.circuit == "open" and status.last_success is False


class TestProcessOutcomes:
    async def _process(self, registry: ProviderRegistry, model: str = "local"):
        ctx = context()
        request = inference_request(model)
        with dispatch._authorized_dispatch(ctx, request):
            return await registry.process(ctx, request)

    async def test_unknown_alias_unavailable(self) -> None:
        registry = registry_with(StubProvider())
        with pytest.raises(ProviderUnavailable):
            await self._process(registry, model="missing")

    async def test_retrieval_request_never_reaches_provider(self) -> None:
        provider = StubProvider()
        registry = registry_with(provider)
        ctx = context()
        request = InferenceRequest.model_validate(
            {"model": "local", "input": [{"content": "synthetic"}],
             "retrieval_refs": [str(uuid4())]})
        with dispatch._authorized_dispatch(ctx, request):
            with pytest.raises(ProviderUnavailable):
                await registry.process(ctx, request)
        assert provider.calls == 0

    async def test_success_returns_output_with_latency(self) -> None:
        registry = registry_with(StubProvider())
        output = await self._process(registry)
        assert output.content == "ok" and output.latency_ms is not None
        assert output.latency_ms >= 0

    async def test_timeout_raises_provider_timeout(self) -> None:
        async def hang(request: ProviderRequest):
            await asyncio.sleep(5)
            return ProviderResponse(content="late")

        registry = registry_with(StubProvider(hang), timeout_seconds=0.05)
        with pytest.raises(ProviderTimeout):
            await self._process(registry)

    async def test_before_dispatch_error_retries(self) -> None:
        calls = {"n": 0}

        def flaky(request: ProviderRequest):
            calls["n"] += 1
            if calls["n"] == 1:
                return BeforeDispatchError("not submitted")
            return ProviderResponse(content="recovered")

        registry = registry_with(StubProvider(flaky), retries=1)
        output = await self._process(registry)
        assert output.content == "recovered" and calls["n"] == 2

    async def test_unknown_vendor_error_sanitized(self) -> None:
        def boom(request: ProviderRequest):
            raise RuntimeError("vendor secret detail")

        registry = registry_with(StubProvider(boom))
        with pytest.raises(ProviderUnavailable) as exc:
            await self._process(registry)
        assert "vendor secret" not in str(exc.value)

    async def test_invalid_provider_response_rejected(self) -> None:
        def bad(request: ProviderRequest):
            return {"content": ""}  # fails ProviderResponse validation

        registry = registry_with(StubProvider(bad))
        with pytest.raises((InvalidProviderResponse, ProviderUnavailable)):
            await self._process(registry)

    async def test_stream_path_collects_chunks(self) -> None:
        registry = registry_with(StreamProvider(), use_stream=True)
        output = await self._process(registry)
        assert output.content == "synthetic stream"

    async def test_incomplete_stream_withheld(self) -> None:
        class Truncated(StreamProvider):
            async def _stream(self, request: ProviderRequest):
                yield StreamChunk(content="partial")

        registry = registry_with(Truncated(), use_stream=True)
        with pytest.raises((InvalidProviderResponse, ProviderUnavailable)):
            await self._process(registry)

    async def test_stream_framing_violation_rejected(self) -> None:
        class BadFrame(StreamProvider):
            async def _stream(self, request: ProviderRequest):
                yield StreamChunk(content="x", final=True)
                yield StreamChunk(content="late")

        registry = registry_with(BadFrame(), use_stream=True)
        with pytest.raises((InvalidProviderResponse, ProviderUnavailable)):
            await self._process(registry)


class TestCircuitBreaker:
    def test_open_rejects_until_cooldown(self, monkeypatch: pytest.MonkeyPatch) -> None:
        config = ProviderConfig(failure_threshold=1, cooldown_seconds=30)
        breaker = CircuitBreaker(config)
        gen = breaker.admit()
        breaker.finish(gen, success=False)
        assert breaker.state == "open"
        with pytest.raises(ProviderUnavailable):
            breaker.admit()
        # Simulate cooldown expiry.
        breaker.reopen_at = 0.0
        assert breaker.state == "half_open"
        probe = breaker.admit()
        assert breaker.probing is True
        breaker.finish(probe, success=True)
        assert breaker.state == "closed" and breaker.failures == 0

    def test_stale_generation_finish_ignored(self) -> None:
        config = ProviderConfig(failure_threshold=1, cooldown_seconds=30)
        breaker = CircuitBreaker(config)
        gen = breaker.admit()
        breaker.finish(gen, success=False)  # opens, bumps generation
        # A late completion from the old generation must not corrupt state.
        breaker.finish(gen, success=True)
        assert breaker.state == "open"
