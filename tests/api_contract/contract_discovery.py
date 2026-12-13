"""Shared helpers for the API/service contract test framework.

Discovers pydantic contract surfaces across services, projects JSON
schemas, loads the published OpenAPI document, and provides a structural
schema-diff used by the breaking-change tests. Nothing here mutates
application contracts — it only reads them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_CONTRACTS = REPO_ROOT / "backend" / "contracts"
OPENAPI_PATH = BACKEND_CONTRACTS / "openapi.yaml"
FRONTEND_TYPES = REPO_ROOT / "frontend" / "src" / "types" / "generated-api.ts"


def load_openapi() -> dict[str, Any]:
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


def load_openapi_cached() -> dict[str, Any]:
    return load_openapi()


def pydantic_models(*module_names: str) -> dict[str, type]:
    """Import modules and collect their BaseModel subclasses by qualname."""
    import importlib
    import inspect

    from pydantic import BaseModel

    models: dict[str, type] = {}
    for name in module_names:
        module = importlib.import_module(name)
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, BaseModel)
                and obj is not BaseModel
                and obj.__module__ == module.__name__
            ):
                models[f"{module.__name__}.{obj.__name__}"] = obj
    return models


def json_schema(model: type) -> dict[str, Any]:
    return model.model_json_schema()


def schema_properties(schema: dict[str, Any]) -> dict[str, Any]:
    """Flatten top-level properties (resolving local $defs not needed for
    contract-shape comparison)."""
    return schema.get("properties", {})


def required_fields(schema: dict[str, Any]) -> set[str]:
    return set(schema.get("required", []))


def enum_values(schema: dict[str, Any]) -> set[str] | None:
    """Return the closed value set for string-enum schemas, else None."""
    if "enum" in schema:
        return {str(v) for v in schema["enum"]}
    return None  # $ref resolution is the caller's responsibility


def resolve_ref(spec: dict[str, Any], ref: str) -> dict[str, Any]:
    node: Any = spec
    for part in ref.lstrip("#/").split("/"):
        node = node[part]
    return node


def iter_operations(spec: dict[str, Any]):
    """Yield (path, method, operation) for HTTP operations."""
    for path, item in spec.get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method in ("get", "post", "put", "patch", "delete") and isinstance(op, dict):
                yield path, method, op


# ---------------------------------------------------------------------------
# Structural JSON-schema diff — breaking-change detection
# ---------------------------------------------------------------------------

_BREAKING = "breaking"
_MINOR = "minor"
_SAFE = "safe"


def _type_of(schema: dict[str, Any]) -> str:
    t = schema.get("type")
    if t is None and "$ref" in schema:
        return "ref"
    if isinstance(t, list):
        return "|".join(sorted(str(x) for x in t))
    return str(t or "any")


def _nullable(schema: dict[str, Any]) -> bool:
    t = schema.get("type")
    if isinstance(t, list) and "null" in t:
        return True
    return "null" in str(schema.get("anyOf", "")) or any(
        isinstance(v, dict) and v.get("type") == "null" for v in schema.get("anyOf", [])
    )


def diff_schemas(
    old: dict[str, Any],
    new: dict[str, Any],
    *,
    path: str = "",
    defs_old: dict[str, Any] | None = None,
    defs_new: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Compare two JSON schemas; return change records.

    Each record: {path, kind, severity, detail}. Severity is one of
    'breaking', 'minor', 'safe'. Only property-level and type/enum/required
    changes are evaluated; $ref cycles are followed one level via defs.
    """
    defs_old = defs_old or old.get("$defs", {})
    defs_new = defs_new or new.get("$defs", {})
    changes: list[dict[str, str]] = []

    def resolve(s: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
        ref = s.get("$ref")
        if ref and ref.startswith("#/$defs/"):
            name = ref.rsplit("/", 1)[-1]
            return defs.get(name, s)
        return s

    old = resolve(old, defs_old)
    new = resolve(new, defs_new)

    # Type change
    ot, nt = _type_of(old), _type_of(new)
    if ot != nt and ot != "any" and nt != "any":
        changes.append(
            {
                "path": path or "$",
                "kind": "type_change",
                "severity": _BREAKING,
                "detail": f"{ot} -> {nt}",
            }
        )

    # Nullability tightening (non-null -> nullable is safe; reverse breaks)
    if _nullable(old) and not _nullable(new):
        changes.append(
            {
                "path": path or "$",
                "kind": "nullability_tightened",
                "severity": _BREAKING,
                "detail": "field no longer accepts null",
            }
        )

    # Enum changes
    oe, ne = set(old.get("enum", [])), set(new.get("enum", []))
    if oe and ne:
        removed = oe - ne
        added = ne - oe
        if removed:
            changes.append(
                {
                    "path": path or "$",
                    "kind": "enum_value_removed",
                    "severity": _BREAKING,
                    "detail": f"removed: {sorted(removed)}",
                }
            )
        if added:
            changes.append(
                {
                    "path": path or "$",
                    "kind": "enum_value_added",
                    "severity": _MINOR,
                    "detail": f"added: {sorted(added)}",
                }
            )
    elif oe and not ne:
        changes.append(
            {
                "path": path or "$",
                "kind": "enum_closed",
                "severity": _MINOR,
                "detail": "closed enum replaced by open type",
            }
        )

    # Object property diffs
    if old.get("type") == "object" or "properties" in old or "properties" in new:
        op, np_ = old.get("properties", {}), new.get("properties", {})
        oreq, nreq = set(old.get("required", [])), set(new.get("required", []))
        changes += [
            {
                "path": f"{path}.{name}" if path else name,
                "kind": "property_removed",
                "severity": _BREAKING,
                "detail": "property removed from schema",
            }
            for name in sorted(set(op) - set(np_))
        ]
        for name in sorted(set(np_) - set(op)):
            sev = _BREAKING if name in nreq else _MINOR
            changes.append(
                {
                    "path": f"{path}.{name}" if path else name,
                    "kind": "property_added",
                    "severity": sev,
                    "detail": "new required property" if name in nreq else "new optional property",
                }
            )
        for name in sorted(set(op) & set(np_)):
            sub = f"{path}.{name}" if path else name
            changes.extend(
                diff_schemas(op[name], np_[name], path=sub, defs_old=defs_old, defs_new=defs_new)
            )
        changes += [
            {
                "path": f"{path}.{name}" if path else name,
                "kind": "required_added",
                "severity": _BREAKING,
                "detail": "optional property became required",
            }
            for name in sorted(nreq - oreq)
            if name in op
        ]  # became required
        changes += [
            {
                "path": f"{path}.{name}" if path else name,
                "kind": "required_removed",
                "severity": _SAFE,
                "detail": "required property became optional",
            }
            for name in sorted(oreq - nreq)
        ]

    # Array item diffs
    if old.get("type") == "array" and new.get("type") == "array":
        changes.extend(
            diff_schemas(
                old.get("items", {}),
                new.get("items", {}),
                path=f"{path}[]" if path else "[]",
                defs_old=defs_old,
                defs_new=defs_new,
            )
        )
    return changes


def breaking_changes(changes: list[dict[str, str]]) -> list[dict[str, str]]:
    return [c for c in changes if c["severity"] == _BREAKING]
