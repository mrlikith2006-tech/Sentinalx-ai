"""Coordination only. Each call has isolated lifecycle state and a bounded deadline."""
import asyncio
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import TypeVar
from uuid import UUID, uuid4

from pydantic import ValidationError

from backend.contracts.gateway import (
    Approval,
    Authorization,
    Check,
    Context,
    Evidence,
    GatewayServices,
    Identity,
    Output,
    Risk,
    SecurityEvent,
)
from backend.contracts.interfaces import Decision, InferenceRequest
from backend.core.exceptions import ApiError
from backend.llm_providers.base import ProviderTimeout
from backend.llm_providers.dispatch import _authorized_dispatch

E = TypeVar("E", bound=Evidence)


class InvalidCredential(Exception):
    """An identity adapter explicitly rejected the presented credential."""


class SecurityGateway:
    def __init__(self, services: GatewayServices, timeout_seconds: float = 3.0,
                 total_seconds: float = 15.0):
        self.services = services
        self.timeout = timeout_seconds
        self.total = total_seconds

    async def evaluate(self, request: InferenceRequest, credential: str, *, request_id: UUID) -> Decision:
        services = self.services
        decision_id = uuid4()
        stages = ["validation"]
        identity = None
        version = None
        result = "interrupted"

        async def checked(stage: str, response: Awaitable[E], schema: type[E]) -> E:
            stages.append(stage)
            try:
                async with asyncio.timeout(self.timeout):
                    value = await response
                return schema.model_validate(value)
            except TimeoutError:
                raise
            except ProviderTimeout:
                raise TimeoutError from None
            except InvalidCredential:
                if stage == "identity":
                    raise
                raise ConnectionError from None
            except Exception:  # noqa: BLE001 - sanitize untrusted adapter errors and withhold output
                raise ConnectionError from None

        def require(check: Check) -> None:
            if not check.permitted:
                raise ApiError(403, "assessment_denied", "Request did not pass assessment")

        try:
            async with asyncio.timeout(self.total):
                try:
                    request = InferenceRequest.model_validate(request)
                except ValidationError:
                    raise ApiError(422, "invalid_request", "Request failed validation") from None
                identity = await checked("identity", services.identify(credential), Identity)
                if request.agent_ref is not None and request.agent_ref != identity.agent_ref:
                    raise ApiError(403, "identity_mismatch", "Request denied")
                ctx = Context(**identity.model_dump(), request_id=request_id, decision_id=decision_id)
                require(await checked("security", services.security(ctx, request), Check))
                require(await checked("privacy", services.privacy(ctx, request), Check))
                if request.retrieval_refs:
                    require(await checked("rag", services.rag(ctx, request.retrieval_refs), Check))
                risk = await checked("risk", services.risk(ctx, request), Risk)
                auth = await checked("authorization", services.authorize(ctx, request, risk), Authorization)
                version = auth.policy_version
                if auth.outcome == "deny":
                    raise ApiError(403, "authorization_denied", "Request denied")
                if auth.outcome == "approval_required":
                    approval = await checked("approval", services.request_approval(ctx, request, auth), Approval)
                    result = "approval_required"
                    return Decision(decision_id=decision_id, outcome="approval_required", approval_ref=approval.approval_ref)
                with _authorized_dispatch(ctx, request):
                    output = await checked("processing", services.process(ctx, request), Output)
                require(await checked("response_validation", services.validate_output(ctx, output), Check))
                result = "allow"
                return Decision(decision_id=decision_id, outcome="allow", output=output.content,
                                usage=output.usage, latency_ms=output.latency_ms)
        except ApiError as exc:
            result = exc.code
            raise
        except InvalidCredential:
            result = "unauthenticated"
            raise ApiError(401, result, "Credential rejected") from None
        except TimeoutError:
            result = "timeout"
            raise ApiError(503, result, "Gateway service timed out") from None
        except Exception:  # noqa: BLE001 - sanitize untrusted adapter errors and withhold output
            result = "dependency_unavailable"
            raise ApiError(503, result, "Required gateway service unavailable") from None
        finally:
            event = SecurityEvent(request_id=request_id, decision_id=decision_id, identity=identity,
                                  occurred_at=datetime.now(UTC), stages=tuple(stages),
                                  result=result, policy_version=version)
            try:
                async with asyncio.timeout(self.timeout):
                    await services.publish(event)
            except Exception:  # noqa: BLE001 - sanitize untrusted adapter errors and withhold output
                raise ApiError(503, "audit_unavailable", "Decision recording unavailable") from None
