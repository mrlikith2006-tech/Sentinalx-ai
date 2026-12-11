"""Mock authorization service — deny-by-default, org-scoped.

Mirrors the Zero Trust contract conceptually: a decision is derived from
verified identity + policy inputs, never from caller-supplied claims.
Default policy denies everything unless an explicit grant exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MockGrant:
    organization_id: str
    subject_ref: str
    action: str
    resource_type: str = "*"
    resource_id: str = "*"


@dataclass
class MockAuthorizationDecision:
    decision: str  # "allow" | "deny" | "require_approval"
    reason_code: str
    policy_version: str = "mock-policy-0.0.0"
    matched_rule: str | None = None
    synthetic: bool = True


class MockAuthorizationService:
    """In-memory grant store; default deny; org boundary is a hard check."""

    def __init__(self) -> None:
        self._grants: list[MockGrant] = []
        self.calls: list[dict] = []

    def grant(self, grant: MockGrant) -> None:
        self._grants.append(grant)

    def authorize(
        self,
        *,
        organization_id: str,
        subject_ref: str,
        action: str,
        resource_type: str = "*",
        resource_id: str = "*",
        resource_org_id: str | None = None,
    ) -> MockAuthorizationDecision:
        self.calls.append(
            {
                "organization_id": organization_id,
                "subject_ref": subject_ref,
                "action": action,
            }
        )
        # Hard tenant boundary: a resource in another org is invisible.
        if resource_org_id is not None and resource_org_id != organization_id:
            return MockAuthorizationDecision("deny", "cross_tenant_resource")
        for g in self._grants:
            if (
                g.organization_id == organization_id
                and g.subject_ref == subject_ref
                and (g.action == "*" or g.action == action)
                and (g.resource_type == "*" or g.resource_type == resource_type)
                and (g.resource_id == "*" or g.resource_id == resource_id)
            ):
                return MockAuthorizationDecision("allow", "grant_match", matched_rule="mock-grant")
        return MockAuthorizationDecision("deny", "default_deny")
