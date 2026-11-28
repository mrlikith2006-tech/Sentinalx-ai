"""Canonical REST routes. Domain owners can inject trusted adapters at startup."""
import asyncio
import json
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import DateTime, cast, select
from sqlalchemy.exc import SQLAlchemyError

from backend.api import inference
from backend.contracts import rest as c
from backend.contracts.gateway import Identity
from backend.contracts.interfaces import Decision, Envelope, ErrorEnvelope
from backend.contracts.security_events import Event
from backend.core.dashboard import dashboard
from backend.core.exceptions import ApiError, public_adapter_error
from backend.core.risk_engine import Assessment, MockRiskHistory
from backend.database import models as m
from backend.database.event_delivery import MemoryDeliveryStore
from backend.rest_access import permitted
from backend.risk_api import get as get_risk
from backend.risk_api import submit as submit_risk

router = APIRouter(prefix="/api/v1")
QueryParams = Annotated[c.ListQuery, Query()]
T = TypeVar("T")


def page(items: list[T], query: c.ListQuery) -> c.Page[T]:
    return c.Page(items=items[:query.limit], limit=query.limit, offset=query.offset,
                  has_more=len(items) > query.limit)


async def records(request, org, query, model, identifier, timestamp=None):
    database = request.app.state.database
    if database is None:
        raise ApiError(503, "dependency_unavailable", "Database required")
    stmt = select(model).where(model.organization_id == org)
    timestamp = model.created_at if timestamp is None else timestamp
    if query.id:
        stmt = stmt.where(identifier == query.id)
    if query.since:
        stmt = stmt.where(timestamp >= query.since)
    order = (timestamp, identifier)
    if query.sort.startswith("-"):
        order = tuple(col.desc() for col in order)
    stmt = stmt.order_by(*order).offset(query.offset).limit(query.limit + 1)
    try:
        async with database.sessions.begin() as session:
            await database.scope(session, org)
            return list(await session.scalars(stmt))
    except (SQLAlchemyError, OSError, TimeoutError):
        raise ApiError(503, "dependency_unavailable", "Database unavailable") from None


def reference_route(path, model, schema):
    action = path.replace("/", ".") + ".read"
    async def endpoint(request: Request, query: QueryParams,
                       identity: Annotated[Identity, Depends(permitted(action))]):
        rows = await records(request, identity.organization_id, query, model, model.id)
        return Envelope(data=page([schema.model_validate(row) for row in rows], query),
                        request_id=request.state.request_id)
    router.add_api_route("/" + path, endpoint, methods=["GET"], tags=["metadata"],
                         name="list_" + path.replace("/", "_"), response_model=Envelope[c.Page[schema]],
                         description="Organization-scoped stored metadata. Requires " + action + ".")


for path, model, schema in (
    ("agents", m.AgentReference, c.Agent), ("sessions", m.AgentSession, c.Session),
    ("security/assessments", m.SecurityEvent, c.AssessmentRecord),
    ("approvals", m.ApprovalRequestReference, c.Approval), ("policies", m.PolicyReference, c.Policy),
    ("audit", m.AuditEventReference, c.Audit), ("models", m.ModelMetadata, c.Model),
    ("experiments", m.ResearchExperiment, c.Experiment), ("benchmarks", m.BenchmarkResult, c.Benchmark),
):
    reference_route(path, model, schema)


def local_page(rows, query, identifier, timestamp):
    rows = [row for row in rows if (query.id is None or identifier(row) == query.id)
            and (query.since is None or timestamp(row) >= query.since)]
    rows.sort(key=lambda row: (timestamp(row), identifier(row)), reverse=query.sort.startswith("-"))
    return page(rows[query.offset:query.offset + query.limit + 1], query)


@router.get("/events", response_model=Envelope[c.Page[Event]], tags=["events"])
async def events(request: Request, query: QueryParams,
                 identity: Annotated[Identity, Depends(permitted("events.read"))]):
    org = identity.organization_id
    manager = request.app.state.events
    if manager and isinstance(manager.store, MemoryDeliveryStore):
        items = [event for (tenant, _), (event, _) in manager.store.rows.items() if tenant == org]
        data = local_page(items, query, lambda e: e.event_id, lambda e: e.occurred_at)
    else:
        occurred = cast(m.DeliveryRecord.envelope["occurred_at"].astext, DateTime(timezone=True))
        rows = await records(request, org, query, m.DeliveryRecord, m.DeliveryRecord.event_id, occurred)
        data = page([Event.model_validate(row.envelope) for row in rows], query)
    return Envelope(data=data, request_id=request.state.request_id)


@router.get("/risk/assessments", response_model=Envelope[c.Page[Assessment]], tags=["risk"])
async def risks(request: Request, query: QueryParams,
                identity: Annotated[Identity, Depends(permitted("risk.read"))]):
    org = identity.organization_id
    engine = request.app.state.risk_engine
    if engine and isinstance(engine.history, MockRiskHistory):
        items = [r for r in engine.history.rows if r.context.organization_id == org]
        data = local_page(items, query, lambda r: r.assessment_id, lambda r: r.assessed_at)
    else:
        rows = await records(request, org, query, m.AggregateRiskRecord, m.AggregateRiskRecord.id)
        data = page([Assessment.model_validate_json(json.dumps(row.report)) for row in rows], query)
    return Envelope(data=data, request_id=request.state.request_id)


router.add_api_route("/risk/assessments", submit_risk, methods=["POST"], status_code=201,
                     response_model=Envelope[Assessment], tags=["risk"])
router.add_api_route("/risk/assessments/{assessment_id}", get_risk, methods=["GET"],
                     response_model=Envelope[Assessment], tags=["risk"])
router.add_api_route("/inference", inference, methods=["POST"], response_model=Envelope[Decision],
                     responses={202: {"model": Envelope[Decision]}}, tags=["gateway"])
router.add_api_websocket_route("/events/ws", dashboard)


@router.get("/dashboard", response_model=Envelope[c.Dashboard], tags=["dashboard"])
async def dashboard_info(request: Request, identity: Annotated[Identity, Depends(permitted("dashboard.read"))]):
    return Envelope(data=c.Dashboard(organization_id=identity.organization_id), request_id=request.state.request_id)


@router.get("/settings", response_model=Envelope[c.PublicSettings], tags=["settings"])
async def settings(request: Request, identity: Annotated[Identity, Depends(permitted("settings.read"))]):
    return Envelope(data=c.PublicSettings(requests_per_minute=request.app.state.settings.requests_per_minute),
                    request_id=request.state.request_id)


def service_route(path: str, body_type: type[c.AnalysisRequest]):
    operation = path.replace("/", ".") + ".submit"
    async def submit(body: c.AnalysisRequest, request: Request,
                     identity: Annotated[Identity, Depends(permitted(operation))]):
        service = request.app.state.domain_services.get(operation)
        if service is None:
            raise ApiError(501, "not_implemented", "No service adapter registered for this operation")
        try:
            async with asyncio.timeout(3):
                result = c.ServiceReceipt.model_validate(await service.submit(operation, identity, body,
                                                                              request.state.request_id))
        except ApiError as exc:
            raise public_adapter_error(exc) from None
        except Exception:  # noqa: BLE001 - isolate owner adapter failures
            raise ApiError(503, "dependency_unavailable", "Service adapter unavailable") from None
        return Envelope(data=result, request_id=request.state.request_id)
    # FastAPI needs the concrete owner schema when it registers this route.
    submit.__annotations__["body"] = body_type
    router.add_api_route("/" + path, submit, methods=["POST"], status_code=202, tags=["service contracts"],
                         name="submit_" + path.replace("/", "_"), response_model=Envelope[c.ServiceReceipt],
                         responses={501: {"model": ErrorEnvelope, "description": "Adapter not implemented"}},
                         description="Submit an opaque evidence reference. Requires " + operation +
                         ". Returns 501 until the owning service is connected.")


for path, schema in (
    ("security/assessments", c.AnalysisRequest), ("behavior", c.BehaviorRequest),
    ("graph", c.GraphRequest), ("explainability", c.ExplanationRequest), ("mcp", c.ToolReviewRequest),
    ("rag", c.RetrievalRequest), ("privacy", c.PrivacyRequest), ("digital-twin", c.SimulationRequest),
    ("reports", c.ReportRequest),
):
    service_route(path, schema)
