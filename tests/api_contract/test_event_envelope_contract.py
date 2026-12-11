"""Contract-shape tests for the frozen v1 event envelope.

Builds synthetic events and validates them against the owner's pydantic
contract model — this exercises the *shape* a cross-project consumer may
rely on, without re-running the owner's suite. Skips with reason when
backend dependencies are absent.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.synthetic import make_security_event  # noqa: E402

pytestmark = [pytest.mark.contract]

_backend_ready = (
    importlib.util.find_spec("pydantic") is not None
    and importlib.util.find_spec("fastapi") is not None
)

pytestmark.append(
    pytest.mark.skipif(
        not _backend_ready,
        reason="backend dependencies not installed; install backend/requirements.txt",
    )
)


def _to_contract_fields(synthetic: dict) -> dict:
    """Map the synthetic fixture onto the frozen Event model fields."""
    return {
        "schema_version": "1.0",
        "event_id": synthetic["event_id"],
        "correlation_id": synthetic["correlation_id"],
        "organization_id": synthetic["organization_id"],
        "subject_ref": str(uuid.uuid4()),
        "occurred_at": datetime.now(UTC),
        "kind": "authorization.denied",
        "producer": "gateway",
    }


class TestEventEnvelopeContract:
    def test_synthetic_event_validates(self) -> None:
        from backend.contracts.security_events import Event

        wire = make_security_event(kind="authorization.denied")
        event = Event.model_validate(_to_contract_fields(wire))
        assert event.kind.value == "authorization.denied"
        assert event.severity == "warning"
        assert event.category == "authorization"

    def test_extra_fields_rejected(self) -> None:
        import pydantic

        from backend.contracts.security_events import Event

        fields = _to_contract_fields(make_security_event())
        fields["raw_prompt"] = "must never appear on the wire"  # type: ignore[typeddict-unknown-key]
        with pytest.raises(pydantic.ValidationError):
            Event.model_validate(fields)

    def test_filter_semantics(self) -> None:
        from backend.contracts.security_events import Event, EventFilter

        denied = Event.model_validate(_to_contract_fields(make_security_event()))
        assert EventFilter(category="authorization", min_severity="warning").accepts(denied)
        assert not EventFilter(category="privacy").accepts(denied)
