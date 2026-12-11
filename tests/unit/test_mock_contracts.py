"""Mock service contract tests — outcomes, labeling, and honesty guards.

For every mock service: instantiate, exercise the canonical method under
EVERY MockOutcome, and assert uniform behavior — transport outcomes raise
MockServiceError, domain outcomes produce results carrying the outcome.
Also enforces the honesty rules: PRODUCTION_READY=False everywhere and no
production module imports the test doubles.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mocks import contract_check  # noqa: E402
from mocks.outcomes import (  # noqa: E402
    RAISING_OUTCOMES,
    MockOutcome,
    MockServiceError,
)

pytestmark = [pytest.mark.unit, pytest.mark.integration]

ORG = "00000000-0000-0000-0000-0000000000aa"

# Canonical probe call per service class: (service_factory, invoke_fn)
def _probes() -> dict[type, tuple[str, object]]:
    from mocks.mock_approval import MockApprovalService
    from mocks.mock_authorization import MockAuthorizationService
    from mocks.mock_backend import MockBackendServices
    from mocks.mock_behavioral import MockBehavioralService
    from mocks.mock_events import MockEventBus
    from mocks.mock_graph import MockGraphService
    from mocks.mock_identity import MockIdentityService
    from mocks.mock_inference import MockInferenceService
    from mocks.mock_mcp import MockMcpGateway
    from mocks.mock_monitoring import MockMonitoringService
    from mocks.mock_privacy import MockPrivacyService
    from mocks.mock_rag import MockRagService
    from mocks.mock_simulation import MockSimulationService
    from mocks.mock_vector_db import MockVectorStore
    from mocks.mock_xai import MockXaiService

    return {
        MockBackendServices: (
            "gateway",
            lambda s, o: s.gateway_request(
                credential_ref="cred-x", organization_id=ORG,
                subject_ref="agent-x", action="inference.submit", outcome=o,
            ),
        ),
        MockIdentityService: ("verify", lambda s, o: s.verify(credential_ref="cred-x", outcome=o)),
        MockAuthorizationService: (
            "authorize",
            lambda s, o: s.authorize(
                organization_id=ORG, subject_ref="agent-x",
                action="inference.submit", outcome=o,
            ),
        ),
        MockApprovalService: (
            "request",
            lambda s, o: s.request(
                organization_id=ORG, requester_ref="agent-x",
                action="tools.invoke", outcome=o,
            ),
        ),
        MockMcpGateway: (
            "invoke",
            lambda s, o: s.invoke(
                organization_id=ORG, subject_ref="agent-x",
                tool_name="lookup", arguments={}, authorized=True, outcome=o,
            ),
        ),
        MockInferenceService: ("infer", lambda s, o: s.infer({"prompt": "x"}, outcome=o)),
        MockBehavioralService: ("assess", lambda s, o: s.assess(agent_ref="agent-x", outcome=o)),
        MockGraphService: ("assess", lambda s, o: s.assess(organization_id=ORG, outcome=o)),
        MockXaiService: ("explain", lambda s, o: s.explain(prediction_ref="pred-x", outcome=o)),
        MockRagService: (
            "retrieve",
            lambda s, o: s.retrieve(organization_id=ORG, query="q", outcome=o),
        ),
        MockPrivacyService: ("assess", lambda s, o: s.assess(organization_id=ORG, outcome=o)),
        MockVectorStore: (
            "query",
            lambda s, o: s.query(
                organization_id=ORG, vector=[0.1] * 8, outcome=o
            ),
        ),
        MockEventBus: (
            "publish",
            lambda s, o: s.publish(topic="t", event={"event_id": "e"}, outcome=o),
        ),
        MockSimulationService: ("submit", lambda s, o: s.submit(kind="scenario", outcome=o)),
        MockMonitoringService: ("health", lambda s, o: s.health(outcome=o)),
    }


PROBES = _probes()
ALL_OUTCOMES = list(MockOutcome)


class TestServiceInventory:
    def test_all_mock_services_discovered(self) -> None:
        classes = {c.__name__ for c in contract_check.service_classes()}
        expected = {c.__name__ for c in PROBES}
        assert expected <= classes, f"probes missing from discovery: {expected - classes}"

    def test_every_module_declares_not_production(self) -> None:
        assert contract_check.assert_production_not_ready() == []

    def test_no_production_imports_of_mocks(self) -> None:
        assert contract_check.assert_no_production_imports() == []


class TestOutcomeMatrix:
    @pytest.mark.parametrize("service_cls", sorted(PROBES, key=lambda c: c.__name__))
    @pytest.mark.parametrize("outcome", ALL_OUTCOMES)
    def test_outcome_behavior(self, service_cls: type, outcome: MockOutcome) -> None:
        _, invoke = PROBES[service_cls]
        service = service_cls()
        if outcome in RAISING_OUTCOMES:
            with pytest.raises(MockServiceError) as exc_info:
                invoke(service, outcome)
            assert exc_info.value.outcome == outcome
            return
        result = invoke(service, outcome)
        # Collection-returning methods expose outcomes differently.
        if service_cls.__name__ == "MockVectorStore":
            assert isinstance(result, list)
            if outcome == MockOutcome.MISSING_DATA:
                assert result == []
            return
        violations = contract_check.validate_result(result, expected_service=service.service_name)
        assert violations == [], f"{service_cls.__name__}: {violations}"
        assert result.outcome == outcome, (
            f"{service_cls.__name__}({outcome.value}) -> outcome={result.outcome}"
        )


class TestDefaultOutcomeScripting:
    def test_default_outcome_applies_without_override(self) -> None:
        from mocks.mock_inference import MockInferenceService

        svc = MockInferenceService(default_outcome=MockOutcome.UNAVAILABLE_DEPENDENCY)
        with pytest.raises(MockServiceError):
            svc.infer({"prompt": "x"})

    def test_per_call_outcome_overrides_default(self) -> None:
        from mocks.mock_inference import MockInferenceService

        svc = MockInferenceService(default_outcome=MockOutcome.MISSING_DATA)
        result = svc.infer({"prompt": "x"}, outcome=MockOutcome.SUCCESS)
        assert result.outcome == MockOutcome.SUCCESS
        assert result.coverage > 0
