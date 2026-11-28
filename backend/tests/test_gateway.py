import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.contracts.gateway import (
    Approval,
    Authorization,
    Check,
    GatewayServices,
    Identity,
    Output,
    Risk,
)
from backend.contracts.interfaces import InferenceRequest
from backend.core.exceptions import ApiError
from backend.core.security_gateway import SecurityGateway
from backend.main import create_app


@pytest.fixture
def ports():
    check = Check(permitted=True)
    return GatewayServices(
        identify=AsyncMock(return_value=Identity(organization_id=uuid4(), agent_ref=uuid4())),
        security=AsyncMock(return_value=check), privacy=AsyncMock(return_value=check),
        rag=AsyncMock(return_value=check), risk=AsyncMock(return_value=Risk(score=0)),
        authorize=AsyncMock(return_value=Authorization(outcome="allow", policy_version="fixture")),
        request_approval=AsyncMock(return_value=Approval(approval_ref=uuid4())),
        process=AsyncMock(return_value=Output(content="synthetic result")),
        validate_output=AsyncMock(return_value=check), publish=AsyncMock(),
    )


def body():
    return {"model": "synthetic", "input": [{"content": "synthetic prompt"}], "retrieval_refs": [str(uuid4())]}


def run(ports, **fields):
    req = InferenceRequest.model_validate({**body(), **fields})
    return asyncio.run(SecurityGateway(ports).evaluate(req, "fixture-token", request_id=uuid4()))


@pytest.mark.parametrize("stage", ["identify", "security", "privacy", "rag", "risk", "authorize"])
def test_unavailable_mandatory_service_blocks_processing(ports, stage):
    getattr(ports, stage).side_effect = RuntimeError("private service detail")
    with pytest.raises(ApiError) as error:
        run(ports)
    assert error.value.status == 503
    ports.process.assert_not_awaited()
    ports.publish.assert_awaited_once()


@pytest.mark.parametrize("stage", ["security", "privacy", "rag", "validate_output"])
def test_negative_assessment_withholds_result(ports, stage):
    getattr(ports, stage).return_value = Check(permitted=False)
    with pytest.raises(ApiError) as error:
        run(ports)
    assert error.value.status == 403
    assert ports.process.await_count == int(stage == "validate_output")


def test_zero_risk_and_spoofed_agent_never_grant_access(ports):
    ports.authorize.return_value = Authorization(outcome="deny", policy_version="fixture")
    with pytest.raises(ApiError, match="Request denied"):
        run(ports)
    with pytest.raises(ApiError, match="Request denied"):
        run(ports, agent_ref=uuid4())
    ports.authorize.assert_awaited_once()
    ports.process.assert_not_awaited()


def test_malformed_evidence_fails_closed(ports):
    ports.authorize.return_value = {"outcome": "allow"}
    with pytest.raises(ApiError) as error:
        run(ports)
    assert error.value.status == 503
    ports.process.assert_not_awaited()


def test_timeout_and_publication_failure(ports):
    async def slow(*args):
        await asyncio.sleep(1)
    req = InferenceRequest.model_validate(body())
    gw = SecurityGateway(replace(ports, authorize=slow), timeout_seconds=0.02)
    with pytest.raises(ApiError) as error:
        asyncio.run(gw.evaluate(req, "synthetic", request_id=uuid4()))
    assert error.value.code == "timeout"
    ports.process.assert_not_awaited()
    ports.publish.side_effect = ConnectionError()
    with pytest.raises(ApiError) as error:
        run(ports)
    assert error.value.code == "audit_unavailable"


@pytest.mark.parametrize("pending", [True, False])
def test_http_lifecycle(ports, pending):
    if pending:
        ports.authorize.return_value = Authorization(outcome="approval_required", policy_version="v2")
    rid = str(uuid4())
    with TestClient(create_app(Settings(environment="testing"), SecurityGateway(ports))) as client:
        response = client.post("/v1/inference", json=body(), headers={
            "Authorization": "Bearer fixture-token", "X-Request-ID": rid})
    assert response.status_code == (202 if pending else 200)
    data = response.json()["data"]
    event = ports.publish.await_args.args[0]
    assert str(event.request_id) == rid and str(event.decision_id) == data["decision_id"]
    assert event.result == data["outcome"]
    assert event.stages == ("validation", "identity", "security", "privacy", "rag", "risk",
                            "authorization", *(("approval",) if pending else ("processing", "response_validation")))
    assert ports.process.await_count == int(not pending)
    assert data["output"] == (None if pending else "synthetic result")
    assert "synthetic prompt" not in event.model_dump_json()
    assert "fixture-token" not in event.model_dump_json()
