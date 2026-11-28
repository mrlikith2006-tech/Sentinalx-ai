import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from time import monotonic
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from backend.api import api, health
from backend.config import Settings
from backend.contracts.interfaces import ErrorDetail, ErrorEnvelope, Gateway
from backend.contracts.rest import ApiAccess, DomainService
from backend.core.dashboard import DashboardAccess
from backend.core.event_manager import EventManager
from backend.core.event_transport import MemoryTransport, RedisTransport
from backend.core.exceptions import ApiError
from backend.core.gateway_mocks import mock_services
from backend.core.orchestrator import Orchestrator
from backend.core.risk_engine import MockRiskHistory, ReviewVerifier, RiskEngine
from backend.core.security_gateway import SecurityGateway
from backend.core.workflow_store import (
    MockWorkflowStore,
    PostgresWorkflowStore,
    WorkflowStore,
)
from backend.database.cache import RedisHealthCache
from backend.database.connection import Database
from backend.database.event_delivery import MemoryDeliveryStore, PostgresDeliveryStore
from backend.database.risk_history import PostgresRiskHistory
from backend.llm_providers.local_provider import LocalMockProvider
from backend.llm_providers.provider_registry import ProviderRegistry
from backend.rest_api import router as canonical_router
from backend.risk_api import RiskAccess, mock_access, mock_collect
from backend.risk_api import router as risk_router

logger = logging.getLogger("sentinel.gateway")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def error(request: Request, status: int, code: str, message: str) -> JSONResponse:
    body = ErrorEnvelope(error=ErrorDetail(
        code=code, message=message, request_id=request.state.request_id,
        retryable=status in (429, 500, 502, 503, 504),
    ))
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse(body.model_dump(mode="json"), status_code=status, headers=headers)


def create_app(settings: Settings | None = None, gateway: Gateway | None = None, *,
               orchestrator_factory: Callable[[WorkflowStore], Orchestrator] = Orchestrator,
               risk_access: RiskAccess = mock_access, risk_collect=mock_collect,
               risk_reviewer: ReviewVerifier | None = None,
               dashboard_access: DashboardAccess | None = None,
               api_access: ApiAccess | None = None,
               domain_services: dict[str, DomainService] | None = None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        state = application.state
        state.settings = config
        state.api_access = api_access
        state.domain_services = dict(domain_services or {})
        state.database = Database(config.database_url.get_secret_value(), config.pool_size) if config.database_url else None
        redis = Redis.from_url(config.redis_url.get_secret_value(), decode_responses=True,
                               socket_timeout=2, socket_connect_timeout=2) if config.redis_url else None
        state.health_cache = RedisHealthCache(redis, config.cache_ttl_seconds) if redis else None
        registry = ProviderRegistry()
        if config.environment in ("testing", "development"):
            registry.register("local", LocalMockProvider(), config.local_provider)
        state.providers = registry
        state.risk_access = risk_access
        state.risk_engine = None
        services = replace(mock_services(), process=registry.process)
        state.dashboard_access = dashboard_access
        state.events = None
        if state.database is not None or config.environment != "production":
            event_store = PostgresDeliveryStore(state.database) if state.database else MemoryDeliveryStore()
            transport = RedisTransport(redis) if redis is not None else MemoryTransport()
            state.events = EventManager(event_store, transport)
            services = replace(services, publish=state.events.gateway_event)
        if state.database or config.environment != "production":
            history = PostgresRiskHistory(state.database) if state.database else MockRiskHistory()
            state.risk_engine = RiskEngine(history, risk_reviewer)
            services = replace(services, risk=state.risk_engine.gateway_port(risk_collect))
        state.gateway = gateway if gateway is not None else SecurityGateway(services)
        state.window_start = monotonic()
        state.requests = 0
        async with AsyncExitStack() as cleanup:
            if state.database is not None:
                cleanup.push_async_callback(state.database.engine.dispose)
            if redis is not None:
                cleanup.push_async_callback(redis.aclose)
            state.orchestrator = None
            if state.database is not None or config.environment != "production":
                store = PostgresWorkflowStore(state.database) if state.database else MockWorkflowStore()
                state.orchestrator = orchestrator_factory(store)
                await state.orchestrator.start()
                cleanup.push_async_callback(state.orchestrator.close)
            state.ready = True
            try:
                yield
            finally:
                state.ready = False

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
            state = request.app.state
            limited = False
            if request.url.path.startswith(("/v1/", "/api/v1/")) and request.url.path not in (
                "/api/v1/health", "/api/v1/health/ready", "/api/v1/health/live"
            ):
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
        except Exception as exc:  # noqa: BLE001 - return a correlated 500 without exposing internal error text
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
    app.include_router(health, prefix="/api/v1")
    app.include_router(canonical_router)
    app.include_router(api)
    app.include_router(risk_router)
    return app


app = create_app()
