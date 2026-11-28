"""Provider SPI. Implementations run only in the trusted gateway process."""
import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.contracts.interfaces import Message, TokenUsage


class ProviderError(Exception):
    """Sanitized adapter failure."""


class ProviderUnavailable(ProviderError):
    pass


class DispatchRejected(ProviderError):
    pass


class ProviderTimeout(ProviderUnavailable):
    pass


class BeforeDispatchError(ProviderUnavailable):
    """The adapter can prove no request was submitted. Only this failure is retryable."""


class InvalidProviderResponse(ProviderError):
    pass


class Model(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", revalidate_instances="always")


class ProviderConfig(Model):
    timeout_seconds: float = Field(default=2, gt=0, le=120)
    retries: int = Field(default=0, ge=0, le=2)
    failure_threshold: int = Field(default=3, ge=1, le=100)
    cooldown_seconds: float = Field(default=30, gt=0, le=600)
    use_stream: bool = False


class Capabilities(Model):
    streaming: bool = False
    reports_usage: bool = False


class ProviderRequest(Model):
    decision_id: UUID
    model: str
    messages: tuple[Message, ...]


class ProviderResponse(Model):
    content: str = Field(min_length=1, max_length=16384)
    usage: TokenUsage | None = None


class StreamChunk(Model):
    content: str = Field(default="", max_length=16384)
    final: bool = False
    usage: TokenUsage | None = None


_active_call: ContextVar[tuple[object, ProviderRequest, asyncio.Task | None] | None] = ContextVar(
    "active_adapter_call", default=None)


@contextmanager
def _adapter_call(adapter: object, request: ProviderRequest) -> Iterator[None]:
    token = _active_call.set((adapter, request, asyncio.current_task()))
    try:
        yield
    finally:
        _active_call.reset(token)


class LLMProvider(ABC):
    capabilities = Capabilities()

    def _check_scope(self, request: ProviderRequest) -> None:
        call = _active_call.get()
        if call is None or call[0] is not self or call[1] is not request or call[2] is not asyncio.current_task():
            raise DispatchRejected("Adapter invocation requires gateway dispatch")

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self._check_scope(request)
        return await self._generate(request)

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[StreamChunk, None]:
        self._check_scope(request)
        async with aclosing(self._stream(request)) as stream:
            async for chunk in stream:
                yield chunk

    @abstractmethod
    async def _generate(self, request: ProviderRequest) -> ProviderResponse:
        """Implement one attempt. Disable SDK retries and redirects to unapproved hosts."""

    def _stream(self, request: ProviderRequest) -> AsyncGenerator[StreamChunk, None]:
        raise ProviderUnavailable("Streaming unsupported")
