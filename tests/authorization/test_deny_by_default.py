"""Cross-project authorization invariants (mock-boundary level).

Asserts the deny-by-default and tenant-isolation contract that every
consumer relies on. Owner policy internals are covered by
``security/tests/`` — including its known open defects; this file checks
the *shape* of correct behavior, not the implementation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mocks.mock_authorization import MockAuthorizationService, MockGrant  # noqa: E402

pytestmark = [pytest.mark.authorization, pytest.mark.unit]

ORG = "00000000-0000-0000-0000-0000000000aa"
OTHER_ORG = "00000000-0000-0000-0000-0000000000bb"
AGENT = "agent-synthetic-01"


def test_no_grant_means_deny() -> None:
    svc = MockAuthorizationService()
    for action in ("inference.submit", "documents.read", "tools.invoke", "admin.write"):
        assert svc.authorize(
            organization_id=ORG, subject_ref=AGENT, action=action
        ).decision == "deny"


def test_grant_does_not_leak_across_tenants() -> None:
    svc = MockAuthorizationService()
    svc.grant(MockGrant(organization_id=ORG, subject_ref=AGENT, action="inference.submit"))
    # Same subject ref string in another org: no grant exists there.
    assert (
        svc.authorize(
            organization_id=OTHER_ORG, subject_ref=AGENT, action="inference.submit"
        ).decision
        == "deny"
    )


def test_wildcard_resource_still_requires_matching_org() -> None:
    svc = MockAuthorizationService()
    svc.grant(
        MockGrant(
            organization_id=ORG,
            subject_ref=AGENT,
            action="*",
            resource_type="*",
            resource_id="*",
        )
    )
    assert (
        svc.authorize(
            organization_id=ORG, subject_ref=AGENT, action="anything.at.all"
        ).decision
        == "allow"
    )
    assert (
        svc.authorize(
            organization_id=OTHER_ORG, subject_ref=AGENT, action="anything.at.all"
        ).decision
        == "deny"
    )
