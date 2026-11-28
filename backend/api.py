from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.contracts.interfaces import (
    Decision,
    Envelope,
    Gateway,
    InferenceRequest,
    Status,
)
from backend.core.dashboard import dashboard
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


@api.post("/inference", response_model=Envelope[Decision], responses={202: {"model": Envelope[Decision]}})
async def inference(body: InferenceRequest, request: Request, response: Response,
                    service: Annotated[Gateway, Depends(gateway)],
                    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Envelope[Decision]:
    if auth is None:
        raise ApiError(401, "unauthenticated", "Bearer credential required")
    decision = await service.evaluate(body, auth.credentials, request_id=request.state.request_id)
    if decision.outcome == "approval_required":
        response.status_code = 202
    elif decision.outcome != "allow":
        raise ApiError(403, "authorization_denied", "Request denied")
    return Envelope(data=decision, request_id=request.state.request_id)


api.add_api_websocket_route("/events", dashboard)
