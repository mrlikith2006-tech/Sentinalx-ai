"""QA tests for the central security gateway invariants (Phase 1).

Focus: stage ordering, explicit failure/uncertainty states, and the
invariant that risk assessment output can never substitute for
independent authorization.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from backend.contracts.gateway import (
    Approval,
    Authorization,
    Check,
    GatewayServices,
    Identity,
    Output,
    Risk,
    SecurityEvent,
)
from backend.contracts.interfaces import InferenceRequest
from backend.core.exceptions import ApiError
from backend.core.security_gateway import InvalidCredential, SecurityGateway

pytestmark = [pytest.mark.unit]

PERMIT = Check(permitted=True)
DENY_CHECK = Check(permitted=False)


def make_services(**overrides: object) -> GatewayServices:
    fields = {
        "identify": AsyncMock(return_value=Identity(organization_id=uuid4(), agent_ref=uuid4())),
        "security": AsyncMock(return_value=PERMIT),
        "privacy": AsyncMock(return_value=PERMIT),
        "rag": AsyncMock(return_value=PERMIT),
        "risk": AsyncMock(return_value=Risk(score=0.1)),
        "authorize": AsyncMock(return_value=Authorization(outcome="allow", policy_version="qa-v1")),
        "request_approval": AsyncMock(return_value=Approval(approval_ref=uuid4())),
        "process": AsyncMock(return_value=Output(content="synthetic")),
        "validate_output": AsyncMock(return_value=PERMIT),
        "publish": AsyncMock(),
    }
    fields.update(overrides)
    return GatewayServices(**fields)  # type: ignore[arg-type]


def request_body(**fields: object) -> InferenceRequest:
    payload: dict[str, object] = {
        "model": "synthetic",
        "input": [{"content": "synthetic prompt"}],
    }
    payload.update(fields)
    return InferenceRequest.model_validate(payload)


async def evaluate(services: GatewayServices, request: InferenceRequest | None = None,
                   credential: str = "synthetic-token", **kwargs: object):
    gateway = SecurityGateway(services, **kwargs)  # type: ignore[arg-type]
    return await gateway.evaluate(request or request_body(), credential, request_id=uuid4())


class TestStageOrderingAndAudit:
    async def test_allow_records_full_stage_sequence(self) -> None:
        services = make_services()
        decision = await evaluate(services, request_body(retrieval_refs=[uuid4()]))
        assert decision.outcome == "allow" and decision.output == "synthetic"
        event: SecurityEvent = services.publish.await_args.args[0]
        assert event.stages == (
            "validation", "identity", "security", "privacy", "rag",
            "risk", "authorization", "processing", "response_validation",
        )
        assert event.result == "allow"
        assert event.policy_version == "qa-v1"
        assert event.identity is not None

    async def test_rag_stage_skipped_without_retrieval_refs(self) -> None:
        services = make_services()
        await evaluate(services)
        services.rag.assert_not_awaited()
        event: SecurityEvent = services.publish.await_args.args[0]
        assert "rag" not in event.stages

    async def test_deny_records_denial_result(self) -> None:
        services = make_services(
            authorize=AsyncMock(return_value=Authorization(outcome="deny", policy_version="qa-v1")))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 403 and exc.value.code == "authorization_denied"
        services.process.assert_not_awaited()
        event: SecurityEvent = services.publish.await_args.args[0]
        assert event.result == "authorization_denied"
        assert event.stages[-1] == "authorization"

    async def test_approval_short_circuits_processing(self) -> None:
        services = make_services(
            authorize=AsyncMock(return_value=Authorization(outcome="approval_required", policy_version="qa-v1")))
        decision = await evaluate(services)
        assert decision.outcome == "approval_required"
        assert decision.approval_ref is not None
        services.process.assert_not_awaited()
        services.request_approval.assert_awaited_once()

    async def test_identity_mismatch_stops_before_assessments(self) -> None:
        identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
        services = make_services(identify=AsyncMock(return_value=identity))
        request = request_body(agent_ref=uuid4())
        with pytest.raises(ApiError) as exc:
            await evaluate(services, request)
        assert exc.value.code == "identity_mismatch"
        services.security.assert_not_awaited()
        services.authorize.assert_not_awaited()
        event: SecurityEvent = services.publish.await_args.args[0]
        assert event.stages == ("validation", "identity")
        assert event.result == "identity_mismatch"


class TestFailureSemantics:
    @pytest.mark.parametrize(
        "stage",
        ["identify", "security", "privacy", "rag", "risk", "authorize",
         "request_approval", "process", "validate_output"],
    )
    async def test_adapter_exception_fails_closed(self, stage: str) -> None:
        services = make_services()
        request = request_body(retrieval_refs=[uuid4()])
        if stage == "request_approval":
            services.authorize.return_value = Authorization(outcome="approval_required",
                                                            policy_version="qa-v1")
        if stage == "process":
            # force allow path
            pass
        getattr(services, stage).side_effect = RuntimeError("private detail xyz")
        with pytest.raises(ApiError) as exc:
            await evaluate(services, request)
        assert exc.value.status == 503
        assert "private detail" not in exc.value.message
        services.publish.assert_awaited_once()

    async def test_explicit_check_denial_is_403_not_503(self) -> None:
        services = make_services(security=AsyncMock(return_value=DENY_CHECK))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 403 and exc.value.code == "assessment_denied"
        services.process.assert_not_awaited()

    async def test_invalid_request_rejected_before_identity(self) -> None:
        services = make_services()
        malformed = {"model": "", "input": [{"content": "synthetic"}]}
        with pytest.raises(ApiError) as exc:
            await evaluate(services, malformed)  # type: ignore[arg-type]
        assert exc.value.status == 422 and exc.value.code == "invalid_request"
        services.identify.assert_not_awaited()

    async def test_invalid_credential_identity_is_401(self) -> None:
        services = make_services(identify=AsyncMock(side_effect=InvalidCredential()))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 401 and exc.value.code == "unauthenticated"

    async def test_invalid_credential_later_stage_is_503(self) -> None:
        services = make_services(security=AsyncMock(side_effect=InvalidCredential()))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 503

    async def test_malformed_evidence_fails_closed(self) -> None:
        services = make_services(risk=AsyncMock(return_value={"score": "not-a-number"}))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 503
        services.authorize.assert_not_awaited()
        services.process.assert_not_awaited()

    async def test_stage_timeout_is_bounded(self) -> None:
        async def slow(*args: object, **kwargs: object) -> Check:
            await asyncio.sleep(5)
            return PERMIT

        services = make_services(security=slow)
        with pytest.raises(ApiError) as exc:
            await evaluate(services, timeout_seconds=0.05)
        assert exc.value.status == 503 and exc.value.code == "timeout"

    async def test_total_deadline_bounds_all_stages(self) -> None:
        async def slow(*args: object, **kwargs: object) -> Check:
            await asyncio.sleep(0.05)
            return PERMIT

        services = make_services(
            security=slow, privacy=slow, risk=AsyncMock(return_value=Risk(score=0.1)))
        with pytest.raises(ApiError) as exc:
            await evaluate(services, total_seconds=0.08)
        assert exc.value.status == 503 and exc.value.code == "timeout"

    async def test_publish_failure_surfaces_audit_unavailable(self) -> None:
        services = make_services(publish=AsyncMock(side_effect=RuntimeError("sink down")))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 503 and exc.value.code == "audit_unavailable"

    async def test_pre_auth_event_has_no_identity(self) -> None:
        services = make_services(identify=AsyncMock(side_effect=InvalidCredential()))
        with pytest.raises(ApiError):
            await evaluate(services)
        event: SecurityEvent = services.publish.await_args.args[0]
        assert event.identity is None and event.result == "unauthenticated"


class TestRiskCannotAuthorize:
    """Risk output is evidence for the authorization port only — it can
    never grant access by itself."""

    async def test_critical_risk_cannot_override_authorization_deny(self) -> None:
        services = make_services(
            risk=AsyncMock(return_value=Risk(score=1.0, category="CRITICAL")),
            authorize=AsyncMock(return_value=Authorization(outcome="deny",
                                                            policy_version="qa-v1")))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.code == "authorization_denied"
        services.process.assert_not_awaited()

    async def test_zero_risk_cannot_skip_authorization(self) -> None:
        services = make_services(
            risk=AsyncMock(return_value=Risk(score=0.0, category="LOW")),
            authorize=AsyncMock(return_value=Authorization(outcome="deny",
                                                            policy_version="qa-v1")))
        with pytest.raises(ApiError):
            await evaluate(services)
        services.authorize.assert_awaited_once()
        services.process.assert_not_awaited()

    async def test_authorize_receives_risk_evidence(self) -> None:
        risk_value = Risk(score=0.9, category="CRITICAL", assessment_id=uuid4())
        services = make_services(risk=AsyncMock(return_value=risk_value))
        await evaluate(services)
        args = services.authorize.await_args.args
        assert args[2] == risk_value  # (context, request, risk)

    async def test_risk_failure_blocks_before_authorization(self) -> None:
        services = make_services(risk=AsyncMock(side_effect=ConnectionError("no evidence")))
        with pytest.raises(ApiError) as exc:
            await evaluate(services)
        assert exc.value.status == 503
        services.authorize.assert_not_awaited()
        services.process.assert_not_awaited()
