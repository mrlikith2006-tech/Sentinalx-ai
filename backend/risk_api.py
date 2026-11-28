import asyncio
from typing import Annotated, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from backend.api import bearer
from backend.contracts.gateway import Context, Identity
from backend.contracts.interfaces import Envelope, InferenceRequest
from backend.core.exceptions import ApiError, public_adapter_error
from backend.core.risk_engine import Assessment, Signals


class RiskAccess(Protocol):
    async def __call__(self, credential: str, action: Literal["risk.submit", "risk.read"],
                       resource_id: UUID | None) -> Identity: ...


async def mock_access(credential: str, action: Literal["risk.submit", "risk.read"],
                      resource_id: UUID | None) -> Identity:
    raise ApiError(503, "dependency_unavailable", "Risk access verifier unavailable")


async def mock_collect(context: Context, request: InferenceRequest) -> Signals:
    return Signals()


router = APIRouter(prefix="/v1/risk-assessments", tags=["risk"])
Credential = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


async def principal(request: Request, auth: HTTPAuthorizationCredentials | None,
                    action: Literal["risk.submit", "risk.read"], resource: UUID | None) -> Identity:
    if auth is None:
        raise ApiError(401, "unauthenticated", "Bearer credential required")
    if request.app.state.risk_engine is None:
        raise ApiError(503, "dependency_unavailable", "Risk history unavailable")
    if request.app.state.api_access is not None:
        from backend.rest_access import verify_access
        return await verify_access(request, auth.credentials, action, resource)
    try:
        async with asyncio.timeout(3):
            return Identity.model_validate(await request.app.state.risk_access(auth.credentials, action, resource))
    except ApiError as exc:
        raise public_adapter_error(exc) from None
    except Exception:  # noqa: BLE001 - independent adapter failures must fail closed
        raise ApiError(503, "dependency_unavailable", "Risk access verifier unavailable") from None


@router.post("", status_code=201, response_model=Envelope[Assessment])
async def submit(body: Signals, request: Request, auth: Credential) -> Envelope[Assessment]:
    identity = await principal(request, auth, "risk.submit", None)
    context = Context(**identity.model_dump(), decision_id=uuid4(), request_id=request.state.request_id)
    report = await request.app.state.risk_engine.assess(context, body)
    return Envelope(data=report, request_id=request.state.request_id)


@router.get("/{assessment_id}", response_model=Envelope[Assessment])
async def get(assessment_id: UUID, request: Request, auth: Credential) -> Envelope[Assessment]:
    identity = await principal(request, auth, "risk.read", assessment_id)
    report = await request.app.state.risk_engine.history.get(identity.organization_id, assessment_id)
    if report is None:
        raise ApiError(404, "not_found", "Assessment not found")
    return Envelope(data=report, request_id=request.state.request_id)
