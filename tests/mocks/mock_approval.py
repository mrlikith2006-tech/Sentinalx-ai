"""Mock human-approval service — single-use, bound, optimistic-concurrency
shaped records. No real reviewer workflow; decisions are scripted.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin

_DENY_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
}


@dataclass
class MockApprovalRecord:
    approval_id: str
    organization_id: str
    requester_ref: str
    action: str
    resource_type: str
    request_hash: str
    state: str = "pending"  # pending|approved|rejected|consumed|expired|cancelled
    version: int = 1
    consumed_by: str | None = None


@dataclass(frozen=True)
class MockApprovalResult(MockResult):
    approval: MockApprovalRecord | None = None
    consumed: bool = False
    reason: str | None = None


class MockApprovalService(OutcomeMixin):
    service_name = "mock-approval"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._records: dict[str, MockApprovalRecord] = {}
        self._counter = itertools.count(1)

    def request(
        self,
        *,
        organization_id: str,
        requester_ref: str,
        action: str,
        resource_type: str = "*",
        request_hash: str = "synthetic-hash",
        outcome: MockOutcome | str | None = None,
    ) -> MockApprovalResult:
        resolved = self._resolve(outcome)
        if resolved in _DENY_OUTCOMES:
            return MockApprovalResult(
                service=self.service_name, outcome=resolved,
                reason=resolved.value,
            )
        rec = MockApprovalRecord(
            approval_id=f"appr-mock-{next(self._counter)}",
            organization_id=organization_id,
            requester_ref=requester_ref,
            action=action,
            resource_type=resource_type,
            request_hash=request_hash,
        )
        self._records[rec.approval_id] = rec
        return MockApprovalResult(
            service=self.service_name, outcome=resolved, approval=rec,
        )

    def decide(
        self,
        *,
        approval_id: str,
        reviewer_ref: str,
        approve: bool,
        organization_id: str,
        outcome: MockOutcome | str | None = None,
    ) -> MockApprovalResult:
        resolved = self._resolve(outcome)
        rec = self._records.get(approval_id)
        if rec is None or rec.organization_id != organization_id or rec.state != "pending":
            return MockApprovalResult(
                service=self.service_name, outcome=resolved,
                reason="not_pending_or_cross_tenant",
            )
        if resolved in _DENY_OUTCOMES:
            return MockApprovalResult(
                service=self.service_name, outcome=resolved, approval=rec,
                reason=resolved.value,
            )
        rec.state = "approved" if approve else "rejected"
        rec.version += 1
        return MockApprovalResult(
            service=self.service_name, outcome=resolved, approval=rec,
        )

    def consume(
        self,
        *,
        approval_id: str,
        organization_id: str,
        outcome: MockOutcome | str | None = None,
    ) -> MockApprovalResult:
        resolved = self._resolve(outcome)
        rec = self._records.get(approval_id)
        if rec is None or rec.organization_id != organization_id or rec.state != "approved":
            return MockApprovalResult(
                service=self.service_name, outcome=resolved,
                reason="not_approved_or_cross_tenant",
            )
        if resolved in _DENY_OUTCOMES:
            return MockApprovalResult(
                service=self.service_name, outcome=resolved, approval=rec,
                reason=resolved.value,
            )
        rec.state = "consumed"
        rec.consumed_by = "mock-consumer"
        rec.version += 1
        return MockApprovalResult(
            service=self.service_name, outcome=resolved,
            approval=rec, consumed=True,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
