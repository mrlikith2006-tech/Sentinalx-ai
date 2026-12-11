"""Mock identity verification — credential → verified-principal shape.

Mirrors the identity port conceptually: a credential reference resolves to
a verified principal or a typed failure. Never validates real tokens,
never stores credential material — only opaque references.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin

_UNAUTHENTICATED_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
    MockOutcome.UNCERTAIN,
}


@dataclass(frozen=True)
class MockPrincipal(MockResult):
    subject_ref: str = ""
    organization_id: str = ""
    principal_kind: str = "agent"
    scopes: tuple[str, ...] = ()
    authenticated: bool = True
    reason: str | None = None


class MockIdentityService(OutcomeMixin):
    """Deterministic identity verifier for contract-shape tests."""

    service_name = "mock-identity"

    def verify(
        self,
        *,
        credential_ref: str,
        outcome: MockOutcome | str | None = None,
    ) -> MockPrincipal:
        resolved = self._resolve(outcome)
        if resolved in _UNAUTHENTICATED_OUTCOMES:
            return MockPrincipal(
                service=self.service_name, outcome=resolved,
                authenticated=False, reason=resolved.value,
            )
        # Deterministic principal derived from the opaque reference only.
        digest = credential_ref[-12:] if credential_ref else "unknown"
        return MockPrincipal(
            service=self.service_name, outcome=resolved,
            subject_ref=f"agent-{digest}",
            organization_id="00000000-0000-0000-0000-0000000000aa",
            principal_kind="agent",
            scopes=("inference.submit", "events.read"),
            authenticated=True,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
