"""Shared outcome model for all mock services.

Every mock service supports the same configurable outcome set so tests can
exercise success and every documented failure mode uniformly:

- ``success`` — normal deterministic behavior.
- ``validation_failure`` — request failed boundary validation (raises).
- ``authorization_denied`` — domain-level denial result.
- ``missing_data`` — prerequisite data absent (empty/abstain result).
- ``unavailable_dependency`` — downstream dependency down (raises).
- ``timeout`` — call exceeded its deadline (raises).
- ``expired_session`` — credential/session past expiry (denial result).
- ``revoked_permission`` — grant withdrawn (denial result).
- ``uncertain`` — model produced an uncertain/low-confidence assessment.

Transport-level failures (validation, unavailable, timeout) raise
``MockServiceError``. Domain outcomes produce typed results carrying the
``outcome`` field so assertions are uniform. ``MockServiceError.outcome``
identifies which outcome fired.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass


class MockOutcome(str, enum.Enum):
    SUCCESS = "success"
    VALIDATION_FAILURE = "validation_failure"
    AUTHORIZATION_DENIED = "authorization_denied"
    MISSING_DATA = "missing_data"
    UNAVAILABLE_DEPENDENCY = "unavailable_dependency"
    TIMEOUT = "timeout"
    EXPIRED_SESSION = "expired_session"
    REVOKED_PERMISSION = "revoked_permission"
    UNCERTAIN = "uncertain"


# Outcomes that raise MockServiceError instead of producing a result.
RAISING_OUTCOMES = frozenset(
    {
        MockOutcome.VALIDATION_FAILURE,
        MockOutcome.UNAVAILABLE_DEPENDENCY,
        MockOutcome.TIMEOUT,
    }
)


class MockServiceError(RuntimeError):
    """Raised for transport-level mock failures."""

    def __init__(self, service: str, outcome: MockOutcome, detail: str = "") -> None:
        self.service = service
        self.outcome = outcome
        super().__init__(f"{service}: {outcome.value}" + (f" ({detail})" if detail else ""))


@dataclass(frozen=True)
class MockResult:
    """Base metadata every mock response carries."""

    service: str
    outcome: MockOutcome = MockOutcome.SUCCESS
    synthetic: bool = True


def coerce_outcome(value: MockOutcome | str | None) -> MockOutcome | None:
    if value is None:
        return None
    if isinstance(value, MockOutcome):
        return value
    return MockOutcome(str(value))


class OutcomeMixin:
    """Outcome resolution shared by every mock service.

    Services set ``service_name`` and may accept ``default_outcome`` in the
    constructor to script a whole-service failure mode.
    """

    service_name: str = "mock"

    def __init__(self, *, default_outcome: MockOutcome | str | None = None) -> None:
        self._default_outcome = coerce_outcome(default_outcome)
        self.outcome_log: list[MockOutcome] = []

    def _resolve(self, outcome: MockOutcome | str | None) -> MockOutcome:
        resolved = coerce_outcome(outcome) or self._default_outcome or MockOutcome.SUCCESS
        self.outcome_log.append(resolved)
        if resolved in RAISING_OUTCOMES:
            raise MockServiceError(self.service_name, resolved)
        return resolved
