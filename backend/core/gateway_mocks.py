"""Closed placeholders for unconnected services and a metadata-only local event sink."""
import json
import logging
from typing import Never

from backend.contracts.gateway import GatewayServices, SecurityEvent


async def mock_unavailable(*args: object) -> Never:
    raise ConnectionError("Service adapter unavailable")


async def mock_publish(event: SecurityEvent) -> None:
    logging.getLogger("sentinel.gateway").info(json.dumps({
        "event": "gateway.assessment", **event.model_dump(mode="json")
    }))


def mock_services() -> GatewayServices:
    return GatewayServices(
        identify=mock_unavailable, security=mock_unavailable, privacy=mock_unavailable,
        rag=mock_unavailable, risk=mock_unavailable, authorize=mock_unavailable,
        request_approval=mock_unavailable, process=mock_unavailable,
        validate_output=mock_unavailable, publish=mock_publish,
    )
