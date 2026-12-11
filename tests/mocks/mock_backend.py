"""Mock backend API dependencies — gateway port facade.

Aggregates the dependency ports a backend gateway call needs
(identify → authorize → approval → inference → publish) into one
scriptable facade for contract-shape tests. Each port is an existing
mock service; this class only wires and forwards outcomes. It is NOT a
backend implementation and performs no orchestration logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .mock_approval import MockApprovalService
from .mock_authorization import MockAuthorizationService
from .mock_events import MockEventBus
from .mock_identity import MockIdentityService
from .mock_inference import MockInferenceService
from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockGatewayResult(MockResult):
    stage: str = ""
    authorized: bool = False
    inference_decision: str | None = None
    approval_id: str | None = None
    events_published: int = 0
    detail: dict = field(default_factory=dict)


class MockBackendServices(OutcomeMixin):
    """Facade over the dependency-port mocks used by gateway tests."""

    service_name = "mock-backend-services"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.identity = MockIdentityService()
        self.authorization = MockAuthorizationService()
        self.approvals = MockApprovalService()
        self.inference = MockInferenceService()
        self.events = MockEventBus()

    def gateway_request(
        self,
        *,
        credential_ref: str,
        organization_id: str,
        subject_ref: str,
        action: str,
        prompt: str = "synthetic prompt",
        outcome: MockOutcome | str | None = None,
    ) -> MockGatewayResult:
        """Scripted gateway flow: identify → authorize → infer → publish.

        Any non-success outcome aborts at the appropriate stage with a
        typed result; transport outcomes propagate as MockServiceError.
        """
        resolved = self._resolve(outcome)
        principal = self.identity.verify(
            credential_ref=credential_ref, outcome=resolved
        )
        if not principal.authenticated:
            return MockGatewayResult(
                service=self.service_name, outcome=principal.outcome,
                stage="identify", detail={"reason": principal.reason},
            )
        decision = self.authorization.authorize(
            organization_id=organization_id,
            subject_ref=subject_ref,
            action=action,
        )
        if decision.decision != "allow":
            return MockGatewayResult(
                service=self.service_name, outcome=decision.outcome,
                stage="authorize", detail={"reason_code": decision.reason_code},
            )
        inference = self.inference.infer({"prompt": prompt})
        receipt = self.events.publish(
            topic="security",
            event={
                "event_id": f"gw-{subject_ref}",
                "kind": "inference.completed",
                "organization_id": organization_id,
            },
        )
        return MockGatewayResult(
            service=self.service_name, outcome=resolved,
            stage="complete",
            authorized=True,
            inference_decision=inference.decision,
            events_published=receipt.deliveries,
            detail={"confidence": inference.confidence},
        )

    def health(self) -> dict[str, str]:
        """Monitoring-style summary: each port reports ok/degraded."""
        return {
            "identity": "ok",
            "authorization": "ok",
            "approvals": "ok",
            "inference": "ok",
            "events": "ok",
        }


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
