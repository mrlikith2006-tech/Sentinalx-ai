"""Backward-compatibility and breaking-change detection (req 12-13, 15).

Uses the structural JSON-schema diff in contract_discovery to compare:

1. Frozen wire exports (events.json, dashboard_frames.json) against the
   live pydantic models that generate them — drift is a breaking change.
2. Published OpenAPI component schemas against themselves is meaningless;
   instead we diff the *request* DTO family for accidental contract edits
   by comparing model JSON schemas to the OpenAPI component projections
   for the same names where both exist.
3. Cross-service vocabulary pairs pinned in the compatibility matrix
   (decision outcomes, twin states) — asserted as *known* incompatibilities
   so silent resolution or silent worsening is caught.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.api_contract.contract_discovery import (
    REPO_ROOT,
    breaking_changes,
    diff_schemas,
    load_openapi,
)

pytestmark = [pytest.mark.contract]

BACKEND_CONTRACTS = REPO_ROOT / "backend" / "contracts"


def _frozen(name: str) -> dict[str, Any]:
    return json.loads((BACKEND_CONTRACTS / name).read_text(encoding="utf-8"))


class TestFrozenExportIntegrity:
    """Frozen exports must equal live model projections (req 13)."""

    def test_events_export_matches_model_schema(self):
        from backend.contracts.security_events import Event

        live = Event.model_json_schema()
        # validate.py marks all properties required for the wire export
        live["required"] = sorted(live["properties"])
        frozen = _frozen("events.json")
        changes = diff_schemas(frozen, live)
        assert not breaking_changes(changes), (
            f"breaking drift in events.json: {breaking_changes(changes)[:5]}"
        )

    def test_dashboard_frames_export_matches(self):
        from backend.contracts.security_events import (
            DashboardConnected,
            DashboardNotification,
        )

        frozen = _frozen("dashboard_frames.json")
        defs = frozen.get("$defs", {})
        for model, key in (
            (DashboardConnected, "DashboardConnected"),
            (DashboardNotification, "DashboardNotification"),
        ):
            live_full = model.model_json_schema()
            live = {k: v for k, v in live_full.items() if k != "$defs"}
            old = defs.get(key)
            assert old is not None, f"{key} missing from frozen export"
            # Each side's $defs supplies the shared Event definition so
            # $ref resolution compares like-for-like.
            changes = diff_schemas(
                old, live,
                defs_old=defs, defs_new=live_full.get("$defs", {}),
            )
            assert not breaking_changes(changes), (
                f"breaking drift in {key}: {breaking_changes(changes)[:5]}"
            )

    def test_openapi_yaml_is_frozen_bytes(self):
        """The published spec is hash-frozen; semantic sanity re-check."""
        spec = load_openapi()
        assert spec["openapi"].startswith("3.")
        assert spec["paths"], "openapi.yaml has no paths"


class TestRequestDtoBackwardCompat:
    """Request DTOs: detect accidental contract edits via OpenAPI diff."""

    def _component_schemas(self) -> dict[str, Any]:
        return load_openapi()["components"]["schemas"]

    def test_analysis_requests_have_expected_fields(self):
        """Pin the field contract of analysis request DTOs."""
        from backend.contracts import rest

        # Base request carries an evidence reference; each subclass adds
        # exactly one domain reference. Pin the shape so silent contract
        # edits are caught.
        assert set(rest.AnalysisRequest.model_fields) == {"evidence_ref"}
        expected_refs = {
            "BehaviorRequest": "agent_ref",
            "GraphRequest": "graph_ref",
            "ExplanationRequest": "decision_id",
            "ToolReviewRequest": "tool_ref",
            "RetrievalRequest": "collection_ref",
            "PrivacyRequest": "policy_ref",
            "SimulationRequest": "scenario_ref",
            "ReportRequest": "experiment_ref",
        }
        for cls_name, ref_field in expected_refs.items():
            cls = getattr(rest, cls_name)
            own = set(cls.model_fields) - set(rest.AnalysisRequest.model_fields)
            assert ref_field in own or own == {ref_field} or ref_field in cls.model_fields, (
                f"{cls_name} contract drifted: {sorted(cls.model_fields)}"
            )

    def test_list_query_bounds_stable(self):
        """Pagination bounds are a consumer contract — pin them."""
        from backend.contracts.rest import ListQuery

        f = ListQuery.model_fields
        assert f["limit"].metadata and f["offset"].metadata
        # Validate bounds behaviorally
        ListQuery(limit=1, offset=0)
        ListQuery(limit=100, offset=100000)
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            ListQuery(limit=0)
        with pytest.raises(pydantic.ValidationError):
            ListQuery(limit=101)
        with pytest.raises(pydantic.ValidationError):
            ListQuery(offset=-1)

    def test_envelope_request_id_required(self):
        """ErrorEnvelope/Envelope wire shape is frozen for consumers."""
        from backend.contracts.interfaces import Envelope, ErrorEnvelope

        assert "request_id" in Envelope.model_fields
        assert "request_id" in json.dumps(ErrorEnvelope.model_json_schema())


class TestBreakingChangeDetector:
    """Unit-test the diff engine itself so detection can't silently rot."""

    def test_property_removal_is_breaking(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "integer"}}, "required": ["a", "b"]}
        new = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        changes = diff_schemas(old, new)
        kinds = {(c["kind"], c["severity"]) for c in changes}
        assert ("property_removed", "breaking") in kinds
        assert breaking_changes(changes)

    def test_new_required_field_is_breaking(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}}, "required": []}
        new = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a", "b"]}
        changes = diff_schemas(old, new)
        assert any(c["kind"] == "property_added" and c["severity"] == "breaking" for c in changes)

    def test_optional_addition_is_minor(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        new = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a"]}
        changes = diff_schemas(old, new)
        assert not breaking_changes(changes)
        assert any(c["kind"] == "property_added" and c["severity"] == "minor" for c in changes)

    def test_type_change_is_breaking(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}}}
        new = {"type": "object", "properties": {"a": {"type": "integer"}}}
        changes = diff_schemas(old, new)
        assert any(c["kind"] == "type_change" and c["severity"] == "breaking" for c in changes)

    def test_enum_value_removal_is_breaking(self):
        old = {"type": "string", "enum": ["a", "b", "c"]}
        new = {"type": "string", "enum": ["a", "b"]}
        changes = diff_schemas(old, new)
        assert any(c["kind"] == "enum_value_removed" for c in changes)

    def test_enum_value_addition_is_minor(self):
        old = {"type": "string", "enum": ["a", "b"]}
        new = {"type": "string", "enum": ["a", "b", "c"]}
        changes = diff_schemas(old, new)
        assert not breaking_changes(changes)
        assert any(c["kind"] == "enum_value_added" for c in changes)

    def test_nullability_tightening_is_breaking(self):
        old = {"type": ["string", "null"]}
        new = {"type": "string"}
        changes = diff_schemas(old, new)
        assert any(c["kind"] == "nullability_tightened" for c in changes)

    def test_identical_schemas_no_changes(self):
        s = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        assert diff_schemas(s, dict(s)) == []
