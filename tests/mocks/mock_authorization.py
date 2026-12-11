"""Mock authorization service — deny-by-default, org-scoped.

Mirrors the Zero Trust contract conceptually: a decision is derived from
verified identity + policy inputs, never from caller-supplied claims.
Default policy denies everything unless an explicit grant exists.
Denial-family outcomes produce ``decision="deny"`` results; transport
outcomes raise ``MockServiceError``.
"""

from __future__ import annotations

from dataclasses import dataclass

from .outcomes import MockOutcome, MockResult, OutcomeMixin

_DENY_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
    MockOutcome.UNCERTAIN,
}


@dataclass(frozen=True)
class MockGrant:
    organization_id: str
    subject_ref: str
    action: str
    resource_type: str = "*"
    resource_id: str = "*"


@dataclass(frozen=True)
class MockAuthorizationDecision(MockResult):
    decision: str = "deny"  # "allow" | "deny" | "require_approval"
    reason_code: str = "default_deny"
    policy_version: str = "mock-policy-0.0.0"
    matched_rule: str | None = None


class MockAuthorizationService(OutcomeMixin):
    """In-memory grant store; default deny; org boundary is a hard check."""

    service_name = "mock-authorization"

    def authorize(
        self,
        *,
        organization_id: str,
        subject_ref: str,
        action: str,
        resource_type: str = "*",
        resource_id: str = "*",
        resource_org_id: str | None = None,
        outcome: MockOutcome | str | None = None,
    ) -> MockAuthorizationDecision:
        resolved = self._resolve(outcome)
        self.calls.append(
            {
                "organization_id": organization_id,
                "subject_ref": subject_ref,
                "action": action,
            }
        )
        if resolved in _DENY_OUTCOMES:
            return MockAuthorizationDecision(
                service=self.service_name,
                outcome=resolved,
                decision="deny",
                reason_code=resolved.value,
            )
        # Hard tenant boundary: a resource in another org is invisible.
        if resource_org_id is not None and resource_org_id != organization_id:
            return MockAuthorizationDecision(
                service=self.service_name, outcome=resolved,
                decision="deny", reason_code="cross_tenant_resource",
            )
        for g in self._grants:
            if (
                g.organization_id == organization_id
                and g.subject_ref == subject_ref
                and (g.action == "*" or g.action == action)
                and (g.resource_type == "*" or g.resource_type == resource_type)
                and (g.resource_id == "*" or g.resource_id == resource_id)
            ):
                return MockAuthorizationDecision(
                    service=self.service_name, outcome=resolved,
                    decision="allow", reason_code="grant_match",
                    matched_rule="mock-grant",
                )
        return MockAuthorizationDecision(
            service=self.service_name, outcome=resolved,
            decision="deny", reason_code="default_deny",
        )

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._grants: list[MockGrant] = []
        self.calls: list[dict] = []

    def grant(self, grant: MockGrant) -> None:
        self._grants.append(grant)


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
