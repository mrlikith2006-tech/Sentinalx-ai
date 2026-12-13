"""Consumer-provider contract tests (framework requirements 14-15).

Verifies that consumers (frontend zod schemas, generated TS types, twin
API, security service DTOs) stay aligned with provider contracts
(backend OpenAPI/pydantic, frozen event exports) — and records genuine
incompatibilities for the compatibility matrix instead of papering over
them.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any

import pytest

from tests.api_contract.contract_discovery import (
    REPO_ROOT,
)

pytestmark = [pytest.mark.contract]

FRONTEND = REPO_ROOT / "frontend"
ZOD_SCHEMAS = FRONTEND / "src" / "lib" / "api" / "schemas.ts"
GENERATED_API = FRONTEND / "src" / "types" / "generated-api.ts"


# ---------------------------------------------------------------------------
# Lightweight zod-schema extractor (field names + literal/enum values)
# ---------------------------------------------------------------------------

def _extract_strict_objects(source: str) -> dict[str, str]:
    """Return {exportName: bodyText} for `export const X = z.strictObject({...})`."""
    out: dict[str, str] = {}
    pattern = re.compile(r"export const (\w+)\s*=\s*z\.strictObject\(\{")
    for m in pattern.finditer(source):
        name = m.group(1)
        start = m.end()
        depth = 1
        i = start
        while i < len(source) and depth:
            ch = source[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out[name] = source[start:i]
    return out


def _top_level_fields(body: str) -> dict[str, str]:
    """Map top-level field name -> zod expression text.

    The file is prettier-formatted: direct fields of a strictObject sit at
    exactly two-space indent; nested objects indent deeper. Multi-line
    expressions (z.enum([...])) are accumulated until the next depth-1 key.
    """
    fields: dict[str, str] = {}
    current: str | None = None
    buf: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^  (\w+)\s*:", line)
        if m:
            if current is not None:
                fields[current] = "\n".join(buf).strip().rstrip(",")
            current = m.group(1)
            buf = [line[m.end():]]
        elif current is not None:
            buf.append(line)
    if current is not None:
        fields[current] = "\n".join(buf).strip().rstrip(",")
    return fields


def _enum_values(expr: str) -> set[str] | None:
    m = re.search(r"z\.enum\(\[([^\]]*)\]\)", expr, re.DOTALL)
    if not m:
        return None
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def _literal_value(expr: str):
    m = re.search(r'z\.literal\("([^"]+)"\)', expr)
    return m.group(1) if m else None


@pytest.fixture(scope="module")
def zod() -> dict[str, dict[str, str]]:
    source = ZOD_SCHEMAS.read_text(encoding="utf-8")
    return {
        name: _top_level_fields(body)
        for name, body in _extract_strict_objects(source).items()
    }


# ---------------------------------------------------------------------------
# Backend contract accessors
# ---------------------------------------------------------------------------

def _rest_fields() -> dict[str, set[str]]:
    from backend.contracts import rest

    out = {}
    for name in ("ListQuery", "Page", "Agent", "Session", "Policy",
                 "Approval", "Audit", "Model", "Experiment", "Benchmark",
                 "AssessmentRecord", "Dashboard", "PublicSettings",
                 "ServiceReceipt"):
        cls = getattr(rest, name, None)
        if cls is not None and hasattr(cls, "model_fields"):
            out[name] = set(cls.model_fields)
    return out


def _event_contract() -> dict[str, Any]:
    from backend.contracts import security_events as se

    return {
        "kinds": {k.value for k in se.Kind},
        "producers": set(se.Event.model_fields["producer"].annotation.__args__)
        if hasattr(se.Event.model_fields["producer"].annotation, "__args__")
        else set(),
        "categories": {"security", "authorization", "approval", "privacy",
                       "risk", "agent", "service", "research"},
        "severities": {"info", "warning", "error"},
        "frame_types": {"dashboard.connected", "dashboard.event"},
    }


# ---------------------------------------------------------------------------
# Frontend zod <-> backend contract alignment
# ---------------------------------------------------------------------------

class TestZodBackendAlignment:
    def test_event_kind_enum_matches_backend(self, zod):
        contract = _event_contract()
        fe_kinds = _enum_values(zod["EventSchema"].get("kind", ""))
        assert fe_kinds == contract["kinds"], (
            f"kind enum drift: fe-only={fe_kinds - contract['kinds']} "
            f"be-only={contract['kinds'] - fe_kinds}"
        )

    def test_event_producer_enum_matches_backend(self, zod):
        contract = _event_contract()
        fe_producers = _enum_values(zod["EventSchema"].get("producer", ""))
        assert fe_producers == contract["producers"]

    def test_event_required_fields_match(self, zod):
        """WebSocketEventSchema (all-required) vs Event model fields."""
        from backend.contracts.security_events import Event

        be_fields = set(Event.model_fields)
        ws_fields = set(zod["WebSocketEventSchema"])
        # WS frame requires the full envelope on the wire.
        assert ws_fields <= be_fields, f"ws-only fields: {ws_fields - be_fields}"
        assert {"event_id", "occurred_at", "schema_version", "kind",
                "correlation_id", "organization_id", "subject_ref",
                "producer"} <= ws_fields

    def test_dashboard_frame_union_matches(self, zod):
        contract = _event_contract()
        frame_source = ZOD_SCHEMAS.read_text(encoding="utf-8")
        # discriminated union members declare literal type values
        literals = set(re.findall(r'type:\s*z\.literal\("([^"]+)"\)', frame_source))
        frame_literals = literals & contract["frame_types"]
        assert frame_literals == contract["frame_types"], (
            f"frame type drift: {frame_literals} vs {contract['frame_types']}"
        )

    def test_collection_params_match_list_query(self, zod):
        fe = set(zod["CollectionParamsSchema"])
        be = _rest_fields()["ListQuery"]
        assert fe == be, f"pagination drift: fe={sorted(fe)} be={sorted(be)}"

    def test_page_envelope_shape(self, zod):
        # pageSchema is a factory; assert its literal shape textually.
        source = ZOD_SCHEMAS.read_text(encoding="utf-8")
        m = re.search(r"function pageSchema.*?\n}", source, re.DOTALL)
        assert m, "pageSchema factory not found"
        body = m.group(0)
        for field in ("items", "offset", "limit", "has_more"):
            assert field in body, f"page envelope missing {field}"

    def test_envelope_shape(self, zod):
        source = ZOD_SCHEMAS.read_text(encoding="utf-8")
        m = re.search(r"function envelopeSchema.*?\n}", source, re.DOTALL)
        assert m and "data" in m.group(0) and "request_id" in m.group(0)

    def test_record_schemas_carry_identity_fields(self, zod):
        """Every collection record mirrors Record(id, created_at)."""
        for name in ("AgentSchema", "SessionMetadataSchema",
                     "AssessmentRecordSchema", "ApprovalSchema",
                     "PolicySchema", "AuditSchema", "ModelSchema",
                     "ExperimentSchema", "BenchmarkSchema"):
            fields = zod[name]
            assert "id" in fields and "created_at" in fields, (
                f"{name} missing Record fields: {sorted(fields)}"
            )
        # EventSchema is the event envelope, not a Record — verified
        # separately in test_event_required_fields_match.

    def test_analysis_request_family_present(self, zod):
        expected = {
            "AnalysisRequestSchema", "BehaviorRequestSchema",
            "GraphRequestSchema", "ExplanationRequestSchema",
            "ToolReviewRequestSchema", "RetrievalRequestSchema",
            "PrivacyRequestSchema", "SimulationRequestSchema",
            "ReportRequestSchema",
        }
        missing = expected - set(zod)
        assert not missing, f"frontend missing request schemas: {missing}"


class TestGeneratedTypesFreshness:
    """Requirement 14: generated-api.ts must match published OpenAPI."""

    def test_generated_types_in_sync(self):
        """Regenerate openapi-typescript output to a temp file and diff.

        Skips cleanly when node/npx is unavailable; a drift here is a
        blocking consumer-provider issue for OpenCode.
        """
        if not GENERATED_API.exists():
            pytest.skip("generated-api.ts absent")
        npx = "npx.cmd" if os.name == "nt" else "npx"
        try:
            result = subprocess.run(
                [npx, "--no-install", "openapi-typescript",
                 str(REPO_ROOT / "backend" / "contracts" / "openapi.yaml")],
                cwd=FRONTEND,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pytest.skip("openapi-typescript unavailable")
        if result.returncode != 0:
            pytest.skip(f"openapi-typescript failed: {result.stderr[:200]}")
        committed = GENERATED_API.read_text(encoding="utf-8")
        # openapi-typescript output may differ in trailing newline/formatting;
        # compare normalized content.
        assert result.stdout.strip() == committed.strip(), (
            "generated-api.ts is stale — run `npm run generate:api-types` "
            "in frontend/ and commit the result (OpenCode)"
        )


class TestCrossServiceVocabulary:
    """Requirement 6/14: enum compatibility across service boundaries.

    These tests DOCUMENT mismatches (they fail only if the mismatch
    *changes shape* — i.e. they pin current state for the matrix).
    """

    def test_decision_outcome_vocabularies(self):
        """Records the allow/deny/approval_required vs require_approval
        divergence between backend Decision and security Outcome."""
        import typing

        from backend.contracts.interfaces import Decision
        from security.zero_trust.policy_engine import Outcome

        be = set(typing.get_args(Decision.model_fields["outcome"].annotation))
        sec = {m.value for m in Outcome}
        divergent = sec - be
        # PINNED FINDING: security emits 'require_approval'/'unavailable'
        # which the frozen backend Decision Literal cannot represent.
        # An adapter must map these before crossing the boundary.
        assert divergent == {"require_approval", "unavailable"}, (
            f"decision vocabulary drift changed: {divergent}"
        )

    def test_twin_simulation_state_vocabularies(self):
        """Twin API vs engine state enums differ (documented finding)."""
        from digital_twin.api.schemas import SimulationState as ApiState
        from digital_twin.simulator.types import SimulationState as EngineState

        api_values = {m.value for m in ApiState}
        engine_values = {m.value for m in EngineState}
        # PINNED: api has pending; engine has created/initializing/ready.
        assert "pending" in api_values and "pending" not in engine_values
        assert {"created", "initializing", "ready"} <= engine_values
        assert not ({"created", "initializing", "ready"} & api_values)

    def test_mcp_approval_vocabulary(self):
        """security uses approval_required consistently at MCP/audit layer."""
        from security.mcp_gateway.gateway import InvocationOutcome

        values = {m.value for m in InvocationOutcome}
        assert "approval_required" in values
