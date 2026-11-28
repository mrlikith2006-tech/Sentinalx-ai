from collections.abc import AsyncGenerator

from backend.llm_providers.base import (
    Capabilities,
    LLMProvider,
    ProviderRequest,
    ProviderResponse,
    StreamChunk,
    TokenUsage,
)


class LocalMockProvider(LLMProvider):
    capabilities = Capabilities(streaming=True, reports_usage=True)

    async def _generate(self, request: ProviderRequest) -> ProviderResponse:
        content = "Synthetic local response."
        return ProviderResponse(content=content, usage=TokenUsage(
            input_tokens=sum(len(m.content.split()) for m in request.messages),
            output_tokens=len(content.split()), source="estimated",
        ))

    async def _stream(self, request: ProviderRequest) -> AsyncGenerator[StreamChunk, None]:
        response = await self._generate(request)
        yield StreamChunk(content=response.content)
        yield StreamChunk(final=True, usage=response.usage)
