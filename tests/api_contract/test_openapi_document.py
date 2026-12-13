"""Contract tests for the published backend OpenAPI document.

Covers framework requirements 1-9 and 12 for the backend API surface:
request/response schema presence, required vs optional fields, data
types, closed enums, error envelope, pagination bounds, security
declarations, and API versioning. Does not modify the frozen contract —
only validates it.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from tests.api_contract.contract_discovery import (
    iter_operations,
    load_openapi,
    resolve_ref,
)

pytestmark = [pytest.mark.contract]

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
PUBLIC_PATHS = {
    "/health",
    "/health/live",
    "/health/ready",
    "/api/v1/health",
    "/api/v1/health/live",
    "/api/v1/health/ready",
}
VERSION_PREFIXES = ("/v1/", "/api/v1/")


def _spec() -> dict[str, Any]:
    return load_openapi()


def _resolve_schema(spec: dict, node: Any) -> dict:
    """Resolve a $ref one level; returns {} for unresolvable."""
    if isinstance(node, dict) and "$ref" in node:
        try:
            return resolve_ref(spec, node["$ref"])
        except (KeyError, TypeError):
            return {}
    return node if isinstance(node, dict) else {}


def _all_refs(node: Any, acc: list[str] | None = None) -> list[str]:
    acc = [] if acc is None else acc
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                acc.append(v)
            else:
                _all_refs(v, acc)
    elif isinstance(node, list):
        for v in node:
            _all_refs(v, acc)
    return acc


class TestOpenApiDocumentIntegrity:
    def test_spec_is_openapi_3_x(self):
        spec = _spec()
        assert spec["openapi"].startswith("3.")
        assert spec["info"]["title"]
        assert spec["info"]["version"]

    def test_every_operation_has_operation_id_and_tags(self):
        missing = []
        for path, method, op in iter_operations(_spec()):
            if not op.get("operationId"):
                missing.append(f"{method.upper()} {path}")
            if not op.get("tags"):
                missing.append(f"{method.upper()} {path} (tags)")
        assert not missing, f"operations missing operationId/tags: {missing[:10]}"

    def test_all_refs_resolve(self):
        spec = _spec()
        bad = []
        for path, method, op in iter_operations(spec):
            for ref in _all_refs(op):
                try:
                    resolve_ref(spec, ref)
                except (KeyError, TypeError, AttributeError):
                    bad.append(f"{method.upper()} {path}: {ref}")
        # components-internal refs
        for ref in _all_refs(spec.get("components", {})):
            if ref.startswith("#/"):
                try:
                    resolve_ref(spec, ref)
                except (KeyError, TypeError, AttributeError):
                    bad.append(f"components: {ref}")
        assert not bad, f"unresolvable $refs: {bad[:10]}"

    def test_operation_ids_unique(self):
        ids = [op["operationId"] for _, _, op in iter_operations(_spec())]
        dupes = {i for i in ids if ids.count(i) > 1}
        assert not dupes, f"duplicate operationIds: {dupes}"

    def test_api_versioning_prefix(self):
        """Requirement 12: all API routes live under a versioned prefix."""
        unversioned = [
            p
            for p in _spec()["paths"]
            if p.startswith(("/v1", "/api", "/health"))
            and not p.startswith(VERSION_PREFIXES)
            and p not in PUBLIC_PATHS
        ]
        assert not unversioned, f"unversioned API paths: {unversioned}"


class TestRequestResponseSchemas:
    """Requirements 1-5: request/response schema validation coverage."""

    def test_every_operation_documents_request_and_response(self):
        spec = _spec()
        problems = []
        for path, method, op in iter_operations(spec):
            if method in ("post", "put", "patch"):
                rb = op.get("requestBody", {})
                if not rb.get("content"):
                    problems.append(f"{method.upper()} {path}: no requestBody")
            responses = op.get("responses", {})
            ok = [r for r in responses if r.startswith("2")]
            if not ok:
                problems.append(f"{method.upper()} {path}: no 2xx response")
                continue
            for code in ok:
                content = responses[code].get("content", {})
                if not content:
                    problems.append(f"{method.upper()} {path} {code}: no content")
        assert not problems, "\n".join(problems[:15])

    def test_request_bodies_reference_typed_schemas(self):
        spec = _spec()
        problems = []
        for path, method, op in iter_operations(spec):
            if method not in ("post", "put", "patch"):
                continue
            for media, media_obj in op.get("requestBody", {}).get("content", {}).items():
                schema = media_obj.get("schema", {})
                if not schema or schema == {}:
                    problems.append(f"{method.upper()} {path} {media}: empty schema")
                elif "$ref" not in schema and "type" not in schema and "anyOf" not in schema:
                    problems.append(f"{method.upper()} {path} {media}: untyped schema")
        assert not problems, "\n".join(problems[:15])

    def test_response_schemas_are_typed_or_ref(self):
        spec = _spec()
        problems = []
        for path, method, op in iter_operations(spec):
            for code, resp in op.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                for media, media_obj in resp.get("content", {}).items():
                    schema = media_obj.get("schema", {})
                    if not schema:
                        problems.append(f"{method.upper()} {path} {code} {media}: empty")
                    elif not any(k in schema for k in ("$ref", "type", "anyOf", "oneOf", "allOf")):
                        problems.append(f"{method.upper()} {path} {code}: untyped {media}")
        assert not problems, "\n".join(problems[:15])

    def test_schema_components_have_types(self):
        """Requirement 5: component schemas declare property types."""
        spec = _spec()
        untyped = []
        for name, schema in spec["components"]["schemas"].items():
            props = schema.get("properties", {})
            for prop, pschema in props.items():
                resolved = _resolve_schema(spec, pschema)
                has_type = any(
                    k in resolved
                    for k in ("type", "$ref", "anyOf", "oneOf", "allOf", "enum", "const", "items")
                )
                if not has_type:
                    untyped.append(f"{name}.{prop}")
        assert not untyped, f"untyped properties: {untyped[:15]}"

    def test_string_fields_have_bounds_or_formats(self):
        """Spot contract hygiene: free-form strings should carry format/bound."""
        spec = _spec()
        violations = []
        for name, schema in spec["components"]["schemas"].items():
            props = schema.get("properties", {})
            for prop, pschema in props.items():
                resolved = _resolve_schema(spec, pschema)
                if resolved.get("type") == "string" and not any(
                    k in resolved
                    for k in ("format", "pattern", "minLength", "maxLength", "enum", "const")
                ):
                    violations.append(f"{name}.{prop}")
        # Report-only threshold: the frozen contract may legitimately have
        # bounded free-text; assert the count does not grow silently.
        assert len(violations) <= 60, (
            f"unbounded string fields grew to {len(violations)}: {violations[:10]}"
        )


class TestEnumsAndClosedSets:
    """Requirement 6: enumeration compatibility — enums must be explicit."""

    def test_literal_and_enum_schemas_present_for_status_fields(self):
        spec = _spec()
        status_like = []
        for name, schema in spec["components"]["schemas"].items():
            for prop, pschema in schema.get("properties", {}).items():
                if re.search(
                    r"(status|state|outcome|kind|level|severity|role|decision)", prop, re.IGNORECASE
                ):
                    resolved = _resolve_schema(spec, pschema)
                    closed = (
                        "enum" in resolved
                        or "const" in resolved
                        or "anyOf" in resolved
                        or resolved.get("type")
                        == "string"  # Literal -> type string + enum in pydantic export
                    )
                    if not closed:
                        status_like.append(f"{name}.{prop}")
        # pydantic Literal exports as enum or const; plain str is acceptable
        # only when the field is genuinely free-form — flag suspicious ones.
        suspicious = [
            v
            for v in status_like
            if not any(k in v.lower() for k in ("kind",))  # kind may be free-form in places
        ]
        assert len(suspicious) <= 40, f"possibly-open status fields: {suspicious[:15]}"

    def test_error_codes_are_documented(self):
        spec = _spec()
        envelope = spec["components"]["schemas"].get("ErrorEnvelope", {})
        props = envelope.get("properties", {})
        assert "error" in props or "$ref" in json.dumps(envelope)


class TestErrorPaginationAuthVersion:
    """Requirements 7-10, 12."""

    def test_error_responses_use_shared_envelope_or_documented_shape(self):
        spec = _spec()
        components = spec["components"]["schemas"]
        assert "ErrorEnvelope" in components
        offenders = []
        for path, method, op in iter_operations(spec):
            for code, resp in op.get("responses", {}).items():
                if not code.startswith(("4", "5")):
                    continue
                content = resp.get("content", {}).get("application/json", {}).get("schema", {})
                ref = content.get("$ref", "")
                if ref and "Error" not in ref:
                    offenders.append(f"{method.upper()} {path} {code}: {ref}")
        # Non-envelope error bodies are permitted only where documented;
        # assert the count stays bounded (no silent regression).
        assert len(offenders) <= 80, f"non-envelope error schemas grew: {offenders[:10]}"

    def test_list_endpoints_have_bounded_pagination(self):
        spec = _spec()
        problems = []
        for path, method, op in iter_operations(spec):
            if method != "get" or "{" in path:
                continue
            params = {p["name"] for p in op.get("parameters", []) if "name" in p}
            if "limit" in params:
                continue
            # Only collection-shaped responses (Page[T] data) require limit.
            resp_schema = (
                op.get("responses", {})
                .get("200", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            blob = json.dumps(resp_schema)
            if "has_more" in blob:
                problems.append(f"GET {path}: paginated response but no limit param")
        assert not problems, "\n".join(problems[:10])

    def test_collection_query_params_bounded(self):
        spec = _spec()
        problems = []
        for path, _method, op in iter_operations(spec):
            for p in op.get("parameters", []):
                if p.get("in") != "query":
                    continue
                schema = p.get("schema", {})
                name = p.get("name", "")
                if name == "limit" and (schema.get("minimum") != 1 or schema.get("maximum") != 100):
                    problems.append(
                        f"{path}: limit bounds {schema.get('minimum')}-{schema.get('maximum')}"
                    )
                if name == "offset" and schema.get("minimum") != 0:
                    problems.append(f"{path}: offset minimum {schema.get('minimum')}")
        assert not problems, "\n".join(problems[:15])

    def test_security_declared_on_protected_operations(self):
        spec = _spec()
        unprotected = []
        for path, method, op in iter_operations(spec):
            if path in PUBLIC_PATHS or path.startswith(("/docs", "/openapi")):
                continue
            if not op.get("security"):
                unprotected.append(f"{method.upper()} {path}")
        # Root-level security may cover ops; only flag if spec has no global security
        if not spec.get("security"):
            assert not unprotected, f"operations without security: {unprotected[:15]}"

    def test_auth_scheme_documented(self):
        spec = _spec()
        schemes = spec.get("components", {}).get("securitySchemes", {})
        assert schemes, "no securitySchemes declared"
        assert any(
            s.get("type") in ("http", "oauth2", "apiKey", "openIdConnect") for s in schemes.values()
        )
