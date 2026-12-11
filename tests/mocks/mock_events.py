"""Mock event service — in-memory pub/sub with delivery records.

Mirrors the event-transport concept: publish returns a receipt, subscribers
receive copies, deliveries are recorded for assertion. No Redis/Postgres.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class MockEventReceipt:
    event_id: str
    accepted: bool
    deliveries: int = 0


@dataclass
class MockEventDelivery:
    event_id: str
    subscriber: str
    payload: dict


class MockEventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[dict], None]]] = {}
        self.published: list[dict] = []
        self.deliveries: list[MockEventDelivery] = []
        self._counter = itertools.count(1)

    def subscribe(self, topic: str, callback: Callable[[dict], None]) -> None:
        self._subs.setdefault(topic, []).append(callback)

    def publish(self, *, topic: str, event: dict) -> MockEventReceipt:
        self.published.append({"topic": topic, "event": dict(event)})
        delivered = 0
        for callback in self._subs.get(topic, []):
            callback(dict(event))
            delivered += 1
        return MockEventReceipt(
            event_id=event.get("event_id", f"mock-{next(self._counter)}"),
            accepted=True,
            deliveries=delivered,
        )
