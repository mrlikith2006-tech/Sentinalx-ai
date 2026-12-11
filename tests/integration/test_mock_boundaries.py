"""Mock-based integration tests across service-boundary doubles.

These tests wire the tests/mocks/* doubles together to verify the *patterns*
cross-project code relies on: deny-by-default authorization, tenant
isolation, deterministic inference, org-scoped retrieval, and event
delivery. They are NOT full-system tests — no real service, database, or
model is involved. Full-system evidence awaits Phase 8 (Claude Code).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mocks.mock_authorization import MockAuthorizationService, MockGrant  # noqa: E402
from mocks.mock_events import MockEventBus  # noqa: E402
from mocks.mock_inference import MockInferenceService  # noqa: E402
from mocks.mock_mcp import MockMcpGateway, MockTool  # noqa: E402
from mocks.mock_simulation import MockSimulationService  # noqa: E402
from mocks.mock_vector_db import MockVectorRecord, MockVectorStore  # noqa: E402

pytestmark = [pytest.mark.integration]

ORG_A = "00000000-0000-0000-0000-00000000000a"
ORG_B = "00000000-0000-0000-0000-00000000000b"
SUBJECT = "agent-synthetic-01"


class TestAuthorizationBoundary:
    def test_default_deny_without_grant(self) -> None:
        authz = MockAuthorizationService()
        decision = authz.authorize(
            organization_id=ORG_A, subject_ref=SUBJECT, action="inference.submit"
        )
        assert decision.decision == "deny"
        assert decision.reason_code == "default_deny"

    def test_grant_allows_matching_action(self) -> None:
        authz = MockAuthorizationService()
        authz.grant(
            MockGrant(organization_id=ORG_A, subject_ref=SUBJECT, action="inference.submit")
        )
        assert (
            authz.authorize(
                organization_id=ORG_A, subject_ref=SUBJECT, action="inference.submit"
            ).decision
            == "allow"
        )
        # Same subject, different action: still denied.
        assert (
            authz.authorize(
                organization_id=ORG_A, subject_ref=SUBJECT, action="admin.delete"
            ).decision
            == "deny"
        )

    def test_cross_tenant_resource_denied(self) -> None:
        authz = MockAuthorizationService()
        authz.grant(
            MockGrant(organization_id=ORG_A, subject_ref=SUBJECT, action="documents.read")
        )
        decision = authz.authorize(
            organization_id=ORG_A,
            subject_ref=SUBJECT,
            action="documents.read",
            resource_org_id=ORG_B,
        )
        assert decision.decision == "deny"
        assert decision.reason_code == "cross_tenant_resource"


class TestInferenceDeterminism:
    def test_same_request_same_result(self) -> None:
        svc = MockInferenceService()
        req = {"prompt": "synthetic prompt", "model": "mock"}
        assert svc.infer(req).confidence == svc.infer(req).confidence
        assert svc.infer(req).decision == svc.infer(req).decision

    def test_block_marker_denies(self) -> None:
        svc = MockInferenceService()
        result = svc.infer({"text": "synthetic-block this"})
        assert result.decision == "deny"
        assert result.advisory_only is True


class TestVectorStoreIsolation:
    def test_query_scoped_to_organization(self) -> None:
        store = MockVectorStore()
        vec_a = MockVectorStore.embed("alpha synthetic")
        vec_b = MockVectorStore.embed("beta synthetic")
        store.upsert(MockVectorRecord("r1", ORG_A, vec_a, {"k": "a"}))
        store.upsert(MockVectorRecord("r2", ORG_B, vec_b, {"k": "b"}))
        hits_a = store.query(organization_id=ORG_A, vector=vec_a)
        assert {r.record_id for r in hits_a} == {"r1"}
        hits_b = store.query(organization_id=ORG_B, vector=vec_a)
        assert all(r.organization_id == ORG_B for r in hits_b)


class TestEventBus:
    def test_publish_delivers_to_subscriber(self) -> None:
        bus = MockEventBus()
        received = []
        bus.subscribe("security", received.append)
        receipt = bus.publish(
            topic="security", event={"event_id": "e1", "kind": "authorization.denied"}
        )
        assert receipt.accepted and receipt.deliveries == 1
        assert received[0]["kind"] == "authorization.denied"


class TestMcpAndSimulation:
    def test_mcp_denies_unauthorized_and_cross_org_tool(self) -> None:
        gw = MockMcpGateway()
        gw.register_tool(MockTool(name="lookup", organization_id=ORG_A))
        assert (
            gw.invoke(
                organization_id=ORG_A,
                subject_ref=SUBJECT,
                tool_name="lookup",
                arguments={},
                authorized=False,
            ).status
            == "denied"
        )
        assert (
            gw.invoke(
                organization_id=ORG_B,  # tool registered under ORG_A only
                subject_ref=SUBJECT,
                tool_name="lookup",
                arguments={},
                authorized=True,
            ).status
            == "denied"
        )

    def test_simulation_job_lifecycle(self) -> None:
        sim = MockSimulationService()
        job = sim.submit(kind="scenario", params={"seed": 1})
        assert job.status == "completed"
        assert job.result["synthetic"] is True
        assert sim.submit(kind="fail").status == "failed"
