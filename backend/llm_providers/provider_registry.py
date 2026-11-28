import asyncio
from contextlib import aclosing
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from pydantic import ValidationError

from backend.contracts.gateway import Context, Output
from backend.contracts.interfaces import InferenceRequest
from backend.llm_providers import dispatch
from backend.llm_providers.base import (
    BeforeDispatchError,
    Capabilities,
    InvalidProviderResponse,
    LLMProvider,
    ProviderConfig,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ProviderTimeout,
    ProviderUnavailable,
    StreamChunk,
    _adapter_call,
)


class CircuitBreaker:
    """Per event loop. Generation numbers discard stale concurrent completions."""

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.failures = 0
        self.generation = 0
        self.reopen_at: float | None = None
        self.probing = False

    @property
    def state(self) -> Literal["closed", "open", "half_open"]:
        if self.reopen_at is None:
            return "closed"
        return "open" if monotonic() < self.reopen_at else "half_open"

    def admit(self) -> int:
        if self.state == "open" or self.probing:
            raise ProviderUnavailable("Provider circuit open")
        self.probing = self.state == "half_open"
        return self.generation

    def finish(self, generation: int, success: bool) -> None:
        if generation != self.generation:
            return
        probe = self.probing
        self.probing = False
        if success:
            self.failures = 0
            self.reopen_at = None
            if probe:
                self.generation += 1
        else:
            self.failures += 1
            if probe or self.failures >= self.config.failure_threshold:
                self.reopen_at = monotonic() + self.config.cooldown_seconds
                self.generation += 1


@dataclass
class _Entry:
    adapter: LLMProvider
    config: ProviderConfig
    breaker: CircuitBreaker
    last_latency_ms: float | None = None
    last_success: bool | None = None


@dataclass(frozen=True)
class ProviderStatus:
    capabilities: Capabilities
    circuit: str
    last_success: bool | None
    last_latency_ms: float | None


async def _collect(adapter: LLMProvider, request: ProviderRequest) -> ProviderResponse:
    parts: list[str] = []
    size = 0
    final = False
    usage = None
    # Adapter streams are async generators and must release their transport on close.
    async with aclosing(adapter.stream(request)) as stream:
        async for raw in stream:
            chunk = StreamChunk.model_validate(raw)
            if final or (chunk.usage is not None and not chunk.final):
                raise InvalidProviderResponse("Invalid stream framing")
            size += len(chunk.content)
            if size > 16384 or (not chunk.content and not chunk.final):
                raise InvalidProviderResponse("Invalid stream content")
            parts.append(chunk.content)
            final, usage = chunk.final, chunk.usage
    if not final:
        raise InvalidProviderResponse("Incomplete stream")
    return ProviderResponse(content="".join(parts), usage=usage)


class ProviderRegistry:
    """Construct once at application startup. Status inspection performs no network I/O."""

    def __init__(self):
        self._entries: dict[str, _Entry] = {}

    def register(self, alias: str, adapter: LLMProvider, config: ProviderConfig) -> None:
        if not alias.strip() or len(alias) > 64 or alias in self._entries:
            raise ValueError("Invalid or duplicate model alias")
        if config.use_stream and not adapter.capabilities.streaming:
            raise ValueError("Adapter does not support streaming")
        self._entries[alias] = _Entry(adapter, config, CircuitBreaker(config))

    def status(self) -> dict[str, ProviderStatus]:
        return {alias: ProviderStatus(entry.adapter.capabilities, entry.breaker.state,
                                     entry.last_success, entry.last_latency_ms)
                for alias, entry in self._entries.items()}

    async def process(self, context: Context, request: InferenceRequest) -> Output:
        dispatch.consume(context, request)
        entry = self._entries.get(request.model)
        if entry is None or request.retrieval_refs:
            raise ProviderUnavailable("Unsupported alias or retrieval request")
        payload = ProviderRequest(decision_id=context.decision_id, model=request.model, messages=request.input)
        generation = entry.breaker.admit()
        started = monotonic()
        success = False
        try:
            async with asyncio.timeout(entry.config.timeout_seconds):
                for attempt in range(entry.config.retries + 1):
                    try:
                        with _adapter_call(entry.adapter, payload):
                            if entry.config.use_stream:
                                response = await _collect(entry.adapter, payload)
                            else:
                                response = ProviderResponse.model_validate(await entry.adapter.generate(payload))
                        result = Output(content=response.content, usage=response.usage,
                                        latency_ms=(monotonic() - started) * 1000)
                        success = True
                        return result
                    except BeforeDispatchError:
                        if entry.config.use_stream or attempt >= entry.config.retries:
                            raise
                        await asyncio.sleep(0.05 * 2 ** attempt)
        except TimeoutError:
            raise ProviderTimeout("Provider deadline exceeded") from None
        except ValidationError:
            raise InvalidProviderResponse("Invalid provider result") from None
        except ProviderError:
            raise
        except Exception:  # noqa: BLE001 - normalize unknown vendor errors without replaying a call
            raise ProviderUnavailable("Provider call failed") from None
        finally:
            entry.last_latency_ms = (monotonic() - started) * 1000
            entry.last_success = success
            entry.breaker.finish(generation, success)
        raise ProviderUnavailable("Provider attempts exhausted")
