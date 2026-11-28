from asyncio import FIRST_COMPLETED, create_task, gather, wait
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.contracts.interfaces import Decision, Envelope, Gateway, InferenceRequest, Status
from backend.core.exceptions import ApiError

health = APIRouter(tags=["health"])
api = APIRouter(prefix="/v1", tags=["gateway"])
bearer = HTTPBearer(auto_error=False)


def gateway(request: Request) -> Gateway:
    return request.app.state.gateway


@health.get("/health", response_model=Envelope[Status])
@health.get("/health/live", response_model=Envelope[Status])
async def live(request: Request) -> Envelope[Status]:
    return Envelope(data=Status(status="live"), request_id=request.state.request_id)


@health.get("/health/ready", response_model=Envelope[Status])
async def ready(request: Request) -> Envelope[Status]:
    if not getattr(request.app.state, "ready", False):
        raise ApiError(503, "unavailable", "Gateway foundation is starting or stopping")
    database = request.app.state.database
    if database is None and request.app.state.settings.environment == "production":
        raise ApiError(503, "dependency_unavailable", "Database is required")
    if database is not None and not await database.healthy():
        raise ApiError(503, "dependency_unavailable", "Database unavailable or migration required")
    return Envelope(data=Status(status="ready"), request_id=request.state.request_id)


@api.post("/inference", response_model=Envelope[Decision])
async def inference(body: InferenceRequest, request: Request,
                    service: Annotated[Gateway, Depends(gateway)],
                    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Envelope[Decision]:
    if auth is None:
        raise ApiError(401, "unauthenticated", "Bearer credential required")
    decision = await service.evaluate(body, auth.credentials)
    if decision.outcome != "allow":
        raise ApiError(403, "authorization_denied", "Request denied")
    request.app.state.events.publish(decision.decision_id)
    return Envelope(data=decision, request_id=request.state.request_id)


@api.websocket("/events")
async def dashboard(ws: WebSocket) -> None:
    state = ws.app.state
    token = state.settings.dashboard_token
    supplied = ws.headers.get("authorization", "").encode()
    if (state.settings.environment == "production" or token is None
            or not secrets.compare_digest(supplied, ("Bearer " + token.get_secret_value()).encode())):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        with state.events.subscribe() as queue:
            await ws.send_json({"type": "dashboard.connected", "version": 1})
            receive = create_task(ws.receive())
            try:
                while True:
                    event = create_task(queue.get())
                    try:
                        done, _ = await wait((receive, event), return_when=FIRST_COMPLETED)
                        if receive in done or event.result() is None:
                            break
                        await ws.send_json({"type": "decision.recorded", "decision_id": str(event.result())})
                    finally:
                        event.cancel()
                        await gather(event, return_exceptions=True)
            finally:
                receive.cancel()
                await gather(receive, return_exceptions=True)
        if ws.client_state.name != "DISCONNECTED":
            await ws.close()
    except WebSocketDisconnect:
        pass
