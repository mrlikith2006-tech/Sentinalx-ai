"""Mock event service — in-memory pub/sub with delivery records.

Mirrors the event-transport concept: publish returns a receipt, subscribers
receive copies, deliveries are recorded for assertion. No Redis/Postgres.
Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin

_DENY_OUTCOMES = {
    MockOutcome.AUTHORIZATION_DENIED,
    MockOutcome.MISSING_DATA,
    MockOutcome.EXPIRED_SESSION,
    MockOutcome.REVOKED_PERMISSION,
}


@dataclass(frozen=True)
class MockEventReceipt(MockResult):
    event_id: str = ""
    accepted: bool = True
    deliveries: int = 0


@dataclass(frozen=True)
class MockEventDelivery:
    event_id: str
    subscriber: str
    payload: dict


class MockEventBus(OutcomeMixin):
    service_name = "mock-event-bus"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._subs: dict[str, list[Callable[[dict], None]]] = {}
        self.published: list[dict] = []
        self.deliveries: list[MockEventDelivery] = []
        self._counter = itertools.count(1)

    def subscribe(self, topic: str, callback: Callable[[dict], None]) -> None:
        self._subs.setdefault(topic, []).append(callback)

    def publish(
        self,
        *,
        topic: str,
        event: dict,
        outcome: MockOutcome | str | None = None,
    ) -> MockEventReceipt:
        resolved = self._resolve(outcome)
        event_id = event.get("event_id", f"mock-{next(self._counter)}")
        if resolved in _DENY_OUTCOMES:
            return MockEventReceipt(
                service=self.service_name, outcome=resolved,
                event_id=event_id, accepted=False,
            )
        self.published.append({"topic": topic, "event": dict(event)})
        delivered = 0
        for callback in self._subs.get(topic, []):
            callback(dict(event))
            delivered += 1
        return MockEventReceipt(
            service=self.service_name, outcome=resolved,
            event_id=event_id, accepted=True, deliveries=delivered,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
