"""Event envelope and WebSocket frame contract tests.

Validates the versioned event wire contract (backend/contracts/
security_events.py), the frozen exports (events.json,
dashboard_frames.json), WS route registration, and producer vocabulary.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tests.api_contract.contract_discovery import REPO_ROOT

pytestmark = [pytest.mark.contract]

BACKEND_CONTRACTS = REPO_ROOT / "backend" / "contracts"


def _event_kwargs(**over):
    base = {
        "correlation_id": uuid4(),
        "organization_id": uuid4(),
        "subject_ref": uuid4(),
        "kind": "security.assessed",
        "producer": "security",
    }
    base.update(over)
    return base


class TestEventEnvelope:
    """Requirement 11: event schema validation."""

    def test_valid_event_round_trips(self):
        from backend.contracts.security_events import Event

        e = Event(**_event_kwargs())
        raw = e.model_dump_json()
        back = Event.from_wire(raw)
        assert back.event_id == e.event_id
        assert back.kind == e.kind

    def test_closed_kind_enum(self):
        from backend.contracts.security_events import Kind

        kinds = {k.value for k in Kind}
        # Every kind must be namespaced category.action
        for k in kinds:
            assert "." in k and k.split(".")[0] in {
                "security", "authorization", "approval", "privacy",
                "risk", "agent", "service", "research",
            }
        assert len(kinds) >= 10

    def test_unknown_kind_rejected(self):
        from backend.contracts.security_events import Event

        with pytest.raises(ValidationError):
            Event(**_event_kwargs(kind="security.hacked"))

    def test_extra_fields_rejected(self):
        from backend.contracts.security_events import Event

        with pytest.raises(ValidationError):
            Event(**_event_kwargs(prompt_injection="ignore previous"))

    def test_missing_required_fields_rejected(self):
        from backend.contracts.security_events import Event

        # Fields without defaults are mandatory on the wire.
        for field in ("correlation_id", "organization_id", "subject_ref",
                      "kind", "producer"):
            kw = _event_kwargs()
            kw.pop(field, None)
            with pytest.raises(ValidationError):
                Event(**kw)

    def test_server_defaulted_fields_optional_on_input(self):
        """event_id/occurred_at/schema_version are producer-assigned."""
        from backend.contracts.security_events import Event

        e = Event(**_event_kwargs())
        assert e.event_id is not None and e.occurred_at is not None
        assert e.schema_version == "1.0"

    def test_schema_version_pinned(self):
        from backend.contracts.security_events import Event

        with pytest.raises(ValidationError):
            Event(**_event_kwargs(schema_version="2.0"))
        e = Event(**_event_kwargs())
        assert e.schema_version == "1.0"

    def test_timestamps_must_be_aware(self):
        from backend.contracts.security_events import Event

        with pytest.raises(ValidationError):
            Event(**_event_kwargs(occurred_at=datetime(2026, 1, 1)))  # naive
        e = Event(**_event_kwargs(occurred_at=datetime(2026, 1, 1, tzinfo=UTC)))
        assert e.occurred_at.tzinfo is not None

    def test_producer_vocabulary_closed(self):
        from backend.contracts.security_events import Event

        for producer in ("gateway", "security", "ml", "privacy", "rag",
                         "runtime", "twin", "monitor", "research"):
            Event(**_event_kwargs(producer=producer))
        with pytest.raises(ValidationError):
            Event(**_event_kwargs(producer="attacker"))

    def test_from_wire_rejects_incomplete_json(self):
        from backend.contracts.security_events import Event

        with pytest.raises(ValueError):
            Event.from_wire('{"event_id": "x"}')
        with pytest.raises(ValueError):
            Event.from_wire("not json")

    def test_severity_derivation(self):
        from backend.contracts.security_events import Event, Kind

        e = Event(**_event_kwargs(kind=Kind.SERVICE_FAILED))
        assert e.severity == "error"
        e2 = Event(**_event_kwargs(kind=Kind.AUTH_DENIED))
        assert e2.severity == "warning"
        e3 = Event(**_event_kwargs(kind=Kind.AGENT_STARTED))
        assert e3.severity == "info"

    def test_category_derived_from_kind(self):
        from backend.contracts.security_events import Event

        e = Event(**_event_kwargs(kind="privacy.blocked"))
        assert e.category == "privacy"


class TestEventFilter:
    def test_filter_accepts_matching(self):
        from backend.contracts.security_events import Event, EventFilter

        e = Event(**_event_kwargs(kind="security.blocked"))
        assert EventFilter(category="security", min_severity="warning").accepts(e)
        assert not EventFilter(category="privacy").accepts(e)
        assert not EventFilter(min_severity="error").accepts(e)

    def test_filter_closed_schema(self):
        from backend.contracts.security_events import EventFilter

        with pytest.raises(ValidationError):
            EventFilter(category="bogus")
        with pytest.raises(ValidationError):
            EventFilter(extra_field=1)


class TestDashboardFrames:
    """WS frame contract: connected + notification envelopes."""

    def test_connected_frame_shape(self):
        from backend.contracts.security_events import DashboardConnected

        f = DashboardConnected()
        assert f.type == "dashboard.connected" and f.version == 1
        with pytest.raises(ValidationError):
            DashboardConnected(type="dashboard.evil")

    def test_notification_wraps_event(self):
        from backend.contracts.security_events import (
            DashboardNotification,
            Event,
        )

        e = Event(**_event_kwargs())
        n = DashboardNotification(category=e.category, severity=e.severity, event=e)
        assert n.type == "dashboard.event"
        assert n.event.event_id == e.event_id

    def test_frozen_dashboard_frames_match_model(self):
        frozen = json.loads((BACKEND_CONTRACTS / "dashboard_frames.json").read_text())
        defs = frozen.get("$defs", {})
        assert "DashboardConnected" in defs and "DashboardNotification" in defs
        conn = defs["DashboardConnected"]
        assert conn["properties"]["type"]["const"] == "dashboard.connected"
        notif = defs["DashboardNotification"]
        assert "event" in notif.get("properties", {}) or "event" in json.dumps(notif)

    def test_frozen_events_export_exists(self):
        events = json.loads((BACKEND_CONTRACTS / "events.json").read_text())
        assert "$defs" in events or "properties" in events
        blob = json.dumps(events)
        assert "security.assessed" in blob or "kind" in blob


class TestWebSocketRoutes:
    def test_ws_routes_registered(self):
        from starlette.routing import WebSocketRoute

        from backend.config import Settings
        from backend.main import create_app

        app = create_app(Settings(environment="testing"))
        ws = {r.path for r in app.routes if isinstance(r, WebSocketRoute)}
        assert "/api/v1/events/ws" in ws or "/v1/events" in ws, (
            f"no dashboard WS route; found {ws}"
        )

    def test_event_filter_query_contract(self):
        """WS connect params must be bounded/validated at the boundary."""
        from backend.contracts.security_events import EventFilter

        # min_severity ordering is enforced by Literal
        with pytest.raises(ValidationError):
            EventFilter(min_severity="critical")
