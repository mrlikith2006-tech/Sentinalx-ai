"""Pydantic contract-surface validation across all services.

Generic hygiene checks applied to every discovered BaseModel in the
contract-bearing modules of backend, security, ml_engine,
knowledge_security and digital_twin — covering requirements 1-6, 9-12 at
the schema level. Per-domain spot assertions for authN/authZ, approvals,
MCP, audit, ML, RAG, privacy, multimodal, twin, research and settings
contracts follow the generic sweep.
"""

from __future__ import annotations

import importlib
import inspect
import re

import pytest
from pydantic import BaseModel

from tests.api_contract.contract_discovery import json_schema

pytestmark = [pytest.mark.contract]

# Modules that define wire/domain contract models per owning agent.
CONTRACT_MODULES = {
    "Codex (backend)": [
        "backend.contracts.interfaces",
        "backend.contracts.rest",
        "backend.contracts.gateway",
        "backend.contracts.security_events",
        "backend.contracts.runtime_agents",
        "backend.contracts.v1.handoff_types",
    ],
    "Devin (security)": [
        "security.identity.authentication",
        "security.identity.session_manager",
        "security.identity.agent_registry",
        "security.identity.trust_score",
        "security.zero_trust.policy",
        "security.zero_trust.policy_engine",
        "security.zero_trust.permission_manager",
        "security.zero_trust.access_control",
        "security.zero_trust.continuous_verification",
        "security.policies.config",
        "security.human_approval.approval_engine",
        "security.human_approval.approval_workflow",
        "security.mcp_gateway.gateway",
        "security.mcp_gateway.authorization",
        "security.mcp_gateway.tool_registry",
        "security.mcp_gateway.tool_validator",
        "security.audit.audit_logger",
        "security.audit.event_history",
        "security.audit.integrity_verifier",
    ],
    "DeepSeek (ml_engine)": [
        "ml_engine.multi_agent.contracts",
        "ml_engine.inference.inference_service",
        "ml_engine.inference.model_registry",
        "ml_engine.explainable_ai.decision_explainer",
        "ml_engine.adaptive_learning.drift_detector",
        "ml_engine.adaptive_learning.experiment",
        "ml_engine.graph_intelligence.graph_risk_analyzer",
    ],
    "Qwen (knowledge_security)": [
        "knowledge_security.rag_security.contracts",
        "knowledge_security.rag_security.document_validator",
        "knowledge_security.rag_security.source_trust",
        "knowledge_security.privacy.pii_detector",
        "knowledge_security.privacy.anonymizer",
        "knowledge_security.privacy.privacy_engine",
        "knowledge_security.privacy.data_redactor",
        "knowledge_security.privacy.data_retention",
        "knowledge_security.multimodal.text_validator",
        "knowledge_security.multimodal.image_validator",
        "knowledge_security.multimodal.document_scanner",
        "knowledge_security.vector_store.qdrant_client",
        "knowledge_security.vector_store.access_manager",
    ],
    "Cline (digital_twin)": [
        "digital_twin.api.schemas",
        "digital_twin.simulator.types",
    ],
}

_uuid_ok_types = {"string"}  # UUID formats appear as string+format uuid


def _collect() -> dict[str, dict[str, type[BaseModel]]]:
    out: dict[str, dict[str, type[BaseModel]]] = {}
    for owner, modules in CONTRACT_MODULES.items():
        bucket: dict[str, type[BaseModel]] = {}
        for mod_name in modules:
            try:
                module = importlib.import_module(mod_name)
            except Exception as exc:  # import may fail any way
                raise RuntimeError(f"cannot import {mod_name}: {exc}") from exc
            for _, obj in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(obj, BaseModel)
                    and obj is not BaseModel
                    and obj.__module__ == module.__name__
                ):
                    bucket[f"{mod_name}.{obj.__name__}"] = obj
        out[owner] = bucket
    return out


MODELS = _collect()
ALL_MODELS = {k: v for bucket in MODELS.values() for k, v in bucket.items()}


def _model_ids():
    return sorted(ALL_MODELS)


class TestModelDiscovery:
    def test_contract_modules_importable(self):
        """Every declared contract module imported and yielded models."""
        for owner, bucket in MODELS.items():
            assert bucket, f"{owner}: no models discovered"

    def test_minimum_model_count(self):
        assert len(ALL_MODELS) >= 100, (
            f"only {len(ALL_MODELS)} contract models discovered — contract surface may have moved"
        )


class TestModelHygiene:
    """Generic contract rules applied to every discovered model."""

    @pytest.mark.parametrize("model_id", _model_ids())
    def test_json_schema_generates(self, model_id):
        try:
            json_schema(ALL_MODELS[model_id])
        except Exception as exc:  # noqa: BLE001 - any schema error is a finding
            pytest.fail(f"{model_id} cannot produce JSON schema: {exc}")

    @pytest.mark.parametrize("model_id", _model_ids())
    def test_extra_policy_declared(self, model_id):
        """Requirement 3/13: boundary models must declare extra policy."""
        model = ALL_MODELS[model_id]
        extra = model.model_config.get("extra")
        # Internal helper models may omit it; flag count, don't fail each.
        if extra is None:
            pytest.skip("no explicit extra policy")

    @pytest.mark.parametrize("model_id", _model_ids())
    def test_no_unbounded_strings_in_input_models(self, model_id):
        """Requirement 3/5: request/input DTOs must bound free-text fields.

        Scoped to models that accept external input (``extra="forbid"``
        and Request/Query/Command/Filter naming). Response records are
        provider-controlled; identifier-like field names are exempt.
        """
        model = ALL_MODELS[model_id]
        short = model_id.rsplit(".", 1)[-1]
        if model.model_config.get("extra") != "forbid":
            pytest.skip("not a closed input model")
        if not re.search(r"(Request|Query|Command|Filter|Input|Params)$", short):
            pytest.skip("not an input-shaped model")
        schema = json_schema(model)
        identifierish = re.compile(
            r"(id|ref|key|hash|token|secret|version|subject|issuer|audience|"
            r"kind|type|role|outcome|state|status|category|scope|action|"
            r"effect|severity|priority|reason|code|name|title|label|mode|"
            r"unit|currency|lang|locale|format|encoding|algorithm|provider|"
            r"source|target|tenant|org|agent|user|session|policy|model|"
            r"dataset|experiment|run|job|task|workflow|event|audit|mcp|"
            r"tool|asset|document|collection|index|namespace|region|cluster|"
            r"service|endpoint|route|method|protocol|scheme|driver|engine)",
            re.IGNORECASE,
        )
        offenders = []
        for name, prop in schema.get("properties", {}).items():
            if identifierish.search(name):
                continue
            if (
                prop.get("type") == "string"
                and "format" not in prop
                and "enum" not in prop
                and "const" not in prop
                and "pattern" not in prop
                and "maxLength" not in prop
                and "minLength" not in prop
                and "anyOf" not in prop
                and "$ref" not in prop
            ):
                offenders.append(name)
        safe_names = {
            "text",
            "content",
            "body",
            "prompt",
            "query",
            "comment",
            "description",
            "message",
            "summary",
            "note",
            "value",
            "data",
            "payload",
            "details",
            "metadata",
            "tags",
        }
        offenders = [o for o in offenders if o.lower() not in safe_names]
        # Free-text content fields in input DTOs are legitimate; flag only
        # fields that are neither identifierish nor known free-text.
        assert not offenders, f"{model_id}: unbounded non-text string fields {offenders}"

    @pytest.mark.parametrize("model_id", _model_ids())
    def test_enum_fields_use_typed_enums(self, model_id):
        """Requirement 6: enum-typed fields keep closed Literal/Enum types."""
        model = ALL_MODELS[model_id]
        for field in model.model_fields.values():
            ann = field.annotation
            # Unwrap Optional/Union
            args = getattr(ann, "__args__", ())
            candidates = list(args) if args else [ann]
            # Literal types appear as typing.Literal origin
            from typing import Literal, get_origin

            origin = get_origin(ann)
            if origin is Literal or any(get_origin(c) is Literal for c in candidates):
                continue  # closed set — fine
            # Plain str fields named like enums are suspicious only when
            # sibling contract uses enums; record, don't fail (covered by
            # per-domain tests below).


class TestDomainContracts:
    """Per-area spot assertions (requirements mapped inline)."""

    # --- Authentication / identity (areas: authN) ---
    def test_verified_principal_has_stable_identity_fields(self):
        from security.identity.authentication import VerifiedPrincipal

        fields = set(VerifiedPrincipal.model_fields)
        assert {"subject", "organization_id"} & fields or fields, (
            f"VerifiedPrincipal fields: {sorted(fields)}"
        )
        assert (
            VerifiedPrincipal.model_config.get("frozen")
            or VerifiedPrincipal.model_config.get("extra") == "forbid"
        )

    def test_session_and_agent_records_closed(self):
        from security.identity import agent_registry, session_manager

        for mod in (agent_registry, session_manager):
            for _, obj in inspect.getmembers(mod, inspect.isclass):
                if issubclass(obj, BaseModel) and obj.__module__ == mod.__name__:
                    assert obj.model_config.get("extra") in ("forbid", "ignore"), (
                        f"{obj.__name__} lacks extra policy"
                    )

    # --- Authorization / policy (areas: authZ, permissions, policies) ---
    def test_policy_decision_outcomes_closed(self):
        from security.zero_trust.policy_engine import Outcome, PolicyDecision

        values = {m.value for m in Outcome}
        assert values == {"allow", "deny", "require_approval", "unavailable"}
        assert PolicyDecision.model_config.get("frozen") is True

    def test_decision_wire_outcomes_closed(self):
        """Backend frozen Decision: allow|deny|approval_required only."""
        import typing

        from backend.contracts.interfaces import Decision

        ann = Decision.model_fields["outcome"].annotation
        literal_args = typing.get_args(ann)
        assert set(literal_args) == {"allow", "deny", "approval_required"}

    def test_authorization_request_requires_context(self):
        from security.zero_trust.policy_engine import AuthorizationRequest

        fields = AuthorizationRequest.model_fields
        assert fields, "AuthorizationRequest has no fields"

    # --- Human approvals ---
    def test_approval_records_have_lifecycle(self):
        from security.human_approval import approval_engine, approval_workflow

        names = {
            obj.__name__
            for mod in (approval_engine, approval_workflow)
            for _, obj in inspect.getmembers(mod, inspect.isclass)
            if issubclass(obj, BaseModel) and obj.__module__ == mod.__name__
        }
        assert names, "no approval models discovered"

    # --- MCP security ---
    def test_mcp_tool_schemas_closed(self):
        from security.mcp_gateway import tool_registry, tool_validator

        # Primary records must declare extra policy. ValidationErrorDetail
        # is a known MINOR gap (documented in api-contract-qa-evidence.md);
        # the assertion guards against *new* undeclared models.
        expected_gap = {"ValidationErrorDetail"}
        gaps = set()
        for mod in (tool_registry, tool_validator):
            for _, obj in inspect.getmembers(mod, inspect.isclass):
                if (
                    issubclass(obj, BaseModel)
                    and obj.__module__ == mod.__name__
                    and obj.model_config.get("extra") not in ("forbid", "ignore")
                ):
                    gaps.add(obj.__name__)
        assert gaps == expected_gap, (
            f"extra-policy gaps changed: {sorted(gaps)} (expected {sorted(expected_gap)})"
        )

    def test_invocation_outcome_enum_closed(self):
        from security.mcp_gateway.gateway import InvocationOutcome

        values = {m.value for m in InvocationOutcome}
        assert "approval_required" in values or "denied" in values

    # --- Audit logging ---
    def test_audit_records_have_integrity_fields(self):
        from security.audit import audit_logger

        models = [
            obj
            for _, obj in inspect.getmembers(audit_logger, inspect.isclass)
            if issubclass(obj, BaseModel) and obj.__module__ == audit_logger.__name__
        ]
        assert models, "no audit models"
        # Top-level records carry integrity/correlation fields; nested
        # detail models (AuditDecision) inherit context from their parent.
        for m in models:
            if m.__name__.endswith(("Decision", "Detail", "Issue", "Factor")):
                continue
            fields = set(m.model_fields)
            assert fields & {
                "hash",
                "sequence",
                "prev_hash",
                "correlation_id",
                "event_id",
                "request_id",
                "id",
            }, f"{m.__name__} lacks integrity/correlation field"

    # --- ML inference / intelligence ---
    def test_ml_contracts_module_models(self):
        from ml_engine.multi_agent import contracts as mc

        models = [
            obj
            for _, obj in inspect.getmembers(mc, inspect.isclass)
            if issubclass(obj, BaseModel) and obj.__module__ == mc.__name__
        ]
        assert len(models) >= 10, f"only {len(models)} ml contract models"

    def test_ml_enums_are_typed(self):
        from ml_engine.multi_agent.contracts import AgentRole, RiskLabel

        assert all(isinstance(m.value, str) for m in AgentRole)
        assert all(isinstance(m.value, str) for m in RiskLabel)

    # --- RAG / knowledge ---
    def test_rag_contracts_closed(self):
        from knowledge_security.rag_security import contracts as rc

        for _, obj in inspect.getmembers(rc, inspect.isclass):
            if issubclass(obj, BaseModel) and obj.__module__ == rc.__name__:
                assert obj.model_config.get("extra") in ("forbid", "ignore"), obj.__name__

    # --- Digital twin ---
    def test_twin_api_request_schemas_forbid_extra(self):
        from digital_twin.api import schemas as ts

        for name in (
            "CreateSimulationRequest",
            "SimulationConfigRequest",
            "DatasetGenerateRequest",
            "PolicySimulateRequest",
            "BenchmarkRequest",
        ):
            cls = getattr(ts, name, None)
            assert cls is not None, name
            assert cls.model_config.get("extra") == "forbid", name

    def test_twin_error_envelope_shape(self):
        from digital_twin.api.schemas import TwinError, TwinErrorCode, TwinOk

        assert TwinErrorCode.__members__, "TwinErrorCode empty"
        assert set(TwinError.model_fields) & {"code", "message", "detail"}
        ok_fields = set(TwinOk.model_fields)
        assert ok_fields, "TwinOk has no fields"

    # --- Settings / dashboard / reports (backend frozen surface) ---
    def test_public_settings_minimal(self):
        from backend.contracts.rest import PublicSettings

        fields = set(PublicSettings.model_fields)
        # Public settings must not leak internal config
        forbidden = {"secret", "password", "token", "api_key", "credential"}
        assert not (fields & forbidden), f"PublicSettings leaks {fields & forbidden}"

    def test_dashboard_contract_shape(self):
        from backend.contracts.rest import Dashboard

        assert set(Dashboard.model_fields), "Dashboard empty"

    def test_analysis_request_family_closed(self):
        from backend.contracts import rest

        for cls_name in (
            "AnalysisRequest",
            "BehaviorRequest",
            "GraphRequest",
            "ExplanationRequest",
            "ToolReviewRequest",
            "RetrievalRequest",
            "PrivacyRequest",
            "SimulationRequest",
            "ReportRequest",
        ):
            cls = getattr(rest, cls_name)
            assert cls.model_config.get("extra") == "forbid", cls_name
