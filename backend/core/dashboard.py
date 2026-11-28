import asyncio
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from redis.exceptions import RedisError

from backend.contracts.security_events import (
    DashboardConnected,
    DashboardNotification,
    EventFilter,
)
from backend.core.event_transport import SubscriptionClosed


@dataclass(frozen=True)
class DashboardGrant:
    organization_id: UUID
    expires_at: datetime


class DashboardAccess(Protocol):
    async def __call__(self, credential: str) -> DashboardGrant | None: ...


async def dashboard(ws: WebSocket) -> None:
    state = ws.app.state
    config = state.settings
    authorization = ws.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    grant = None
    if scheme.lower() == "bearer" and token:
        if state.dashboard_access is not None:
            try:
                async with asyncio.timeout(3):
                    grant = await state.dashboard_access(token)
            except Exception:  # noqa: BLE001 - deny on any access adapter failure
                grant = None
        elif (config.environment != "production" and config.dashboard_token is not None
              and secrets.compare_digest(token.encode(), config.dashboard_token.get_secret_value().encode())):
            grant = DashboardGrant(config.dashboard_organization_id, datetime.now(UTC) + timedelta(minutes=5))
    try:
        filters = EventFilter.model_validate(dict(ws.query_params))
    except ValidationError:
        await ws.close(code=1008)
        return
    if (not isinstance(grant, DashboardGrant) or not isinstance(grant.organization_id, UUID)
            or not isinstance(grant.expires_at, datetime) or grant.expires_at.utcoffset() is None
            or state.events is None):
        await ws.close(code=1008)
        return
    remaining = min(300, (grant.expires_at - datetime.now(UTC)).total_seconds())
    if remaining <= 0:
        await ws.close(code=1008)
        return
    try:
        async with asyncio.timeout(remaining), state.events.subscribe(grant.organization_id, filters) as receive:
            await ws.accept()
            await ws.send_json(DashboardConnected().model_dump(mode="json"))
            client = asyncio.create_task(ws.receive())
            try:
                while True:
                    next_event = asyncio.create_task(receive())
                    try:
                        done, _ = await asyncio.wait((client, next_event), return_when=asyncio.FIRST_COMPLETED)
                        if client in done:
                            if client.result()["type"] != "websocket.disconnect":
                                await ws.close(code=1008)
                            return
                        event = next_event.result()
                        frame = DashboardNotification(category=event.category, severity=event.severity, event=event)
                        await ws.send_json(frame.model_dump(mode="json"))
                    finally:
                        next_event.cancel()
                        await asyncio.gather(next_event, return_exceptions=True)
            finally:
                client.cancel()
                await asyncio.gather(client, return_exceptions=True)
    except WebSocketDisconnect:
        return
    except TimeoutError:
        await ws.close(code=1008)
    except (SubscriptionClosed, RedisError):
        await ws.close(code=1013)
