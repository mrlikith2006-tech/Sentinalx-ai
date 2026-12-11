"""Privacy contract checks: metadata-only events, no payload leakage."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.synthetic import make_security_event  # noqa: E402
from mocks.mock_events import MockEventBus  # noqa: E402

pytestmark = [pytest.mark.privacy, pytest.mark.unit]

FORBIDDEN_KEYS = {"prompt", "content", "raw_text", "payload", "document_body", "secret"}


def test_synthetic_event_carries_no_payload_fields() -> None:
    event = make_security_event(kind="privacy.assessed")
    assert not (FORBIDDEN_KEYS & set(event)), (
        f"event envelope contains forbidden payload keys: {FORBIDDEN_KEYS & set(event)}"
    )


def test_event_bus_does_not_amplify_payload() -> None:
    bus = MockEventBus()
    seen = []
    bus.subscribe("privacy", seen.append)
    bus.publish(topic="privacy", event=make_security_event(kind="privacy.blocked"))
    assert seen and not (FORBIDDEN_KEYS & set(seen[0]))
