import json
import logging
from contextlib import asynccontextmanager
from time import monotonic
from typing import AsyncIterator
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response
from starlette.exceptions import HTTPException

from backend.api import api, health
from backend.config import Settings
from backend.database.connection import Database
from backend.database.cache import RedisHealthCache
from redis.asyncio import Redis
from backend.contracts.interfaces import ErrorDetail, ErrorEnvelope, Gateway
from backend.core.event_manager import DashboardEvents
from backend.core.exceptions import ApiError
from backend.core.security_gateway import MockGateway

logger = logging.getLogger("sentinel.gateway")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def error(request: Request, status: int, code: str, message: str) -> JSONResponse:
    body = ErrorEnvelope(error=ErrorDetail(
        code=code, message=message, request_id=request.state.request_id,
        retryable=status == 429 or status >= 500,
    ))
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse(body.model_dump(mode="json"), status_code=status, headers=headers)


def create_app(settings: Settings | None = None, gateway: Gateway | None = None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        state = application.state
        state.settings = config
        state.database = Database(config.database_url.get_secret_value(), config.pool_size) if config.database_url else None
        redis = Redis.from_url(config.redis_url.get_secret_value(), decode_responses=True,
                               socket_timeout=2, socket_connect_timeout=2) if config.redis_url else None
        state.health_cache = RedisHealthCache(redis, config.cache_ttl_seconds) if redis else None
        state.gateway = gateway if gateway is not None else MockGateway()
        state.events = DashboardEvents()
        state.window_start = monotonic()
        state.requests = 0
        state.ready = True
        try:
            yield
        finally:
            state.ready = False
            state.events.publish(None)
            if redis is not None:
                await redis.aclose()
            if state.database is not None:
                await state.database.engine.dispose()

    app = FastAPI(title="SentinelAI X Gateway", version="1.0.0", lifespan=lifespan,
                  responses={s: {"model": ErrorEnvelope} for s in (401, 403, 404, 405, 422, 429, 500, 503)})

    @app.exception_handler(ApiError)
    async def domain_error(request: Request, exc: ApiError) -> JSONResponse:
        return error(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error(request, 422, "invalid_request", "Request failed validation")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        response = error(request, exc.status_code, "http_error", "Request could not be served")
        response.headers.update(exc.headers or {})
        return response

    @app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            correlation = UUID(request.headers.get("x-request-id", ""))
        except ValueError:
            correlation = uuid4()
        request.state.request_id = correlation
        started = monotonic()
        try:
            limited = False
            if request.url.path.startswith("/v1/"):
                state = request.app.state
                if started - state.window_start >= 60:
                    state.window_start, state.requests = started, 0
                limited = state.requests >= config.requests_per_minute
                if not limited:
                    state.requests += 1
            if limited:
                response = error(request, 429, "rate_limited", "Gateway request limit reached")
                response.headers["Retry-After"] = str(max(1, 60 - int(started - state.window_start)))
            else:
                response = await call_next(request)
        except Exception as exc:
            logger.error(json.dumps({"event": "gateway.failure", "request_id": str(correlation),
                                     "exception_type": type(exc).__name__}))
            response = error(request, 500, "internal_error", "Internal gateway error")
        response.headers["X-Request-ID"] = str(correlation)
        logger.info(json.dumps({"event": "http.request", "request_id": str(correlation),
                                "route": getattr(request.scope.get("route"), "path", "unmatched"),
                                "status": response.status_code,
                                "duration_ms": round((monotonic() - started) * 1000, 2)}))
        return response

    app.include_router(health)
    app.include_router(api)
    return app


app = create_app()
