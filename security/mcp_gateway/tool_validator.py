"""Tool input/output schema validation via jsonschema (established library).

Schemas are size-bounded at registration. Validation failures produce typed,
non-leaking errors — never echo raw arguments back.
"""
from __future__ import annotations

from typing import Any

import jsonschema
from pydantic import BaseModel, ConfigDict

from security.mcp_gateway.tool_registry import ToolRecord

MAX_ARGUMENT_BYTES = 256 * 1024
MAX_RESULT_BYTES = 8 * 1024 * 1024
MAX_SCHEMA_DEPTH = 32


class ValidationErrorDetail(BaseModel):
    model_config = ConfigDict(frozen=True)
    code: str
    message: str
    path: str = ""


def _schema_depth(schema: Any, depth: int = 0) -> int:
    if depth > MAX_SCHEMA_DEPTH or not isinstance(schema, dict):
        return depth
    children = [schema.get(k) for k in ("properties", "patternProperties", "$defs", "definitions")]
    nested = [v for group in children if isinstance(group, dict) for v in group.values()]
    items = schema.get("items")
    if isinstance(items, list):
        nested.extend(items)
    elif isinstance(items, dict):
        nested.append(items)
    for key in ("anyOf", "oneOf", "allOf"):
        if isinstance(schema.get(key), list):
            nested.extend(schema[key])
    return max([depth] + [_schema_depth(n, depth + 1) for n in nested])


def schema_is_safe(schema: dict[str, Any]) -> bool:
    """Reject pathological schemas (deep nesting, remote refs, huge size)."""
    import json
    try:
        if len(json.dumps(schema).encode()) > 64 * 1024:
            return False
    except (TypeError, ValueError):
        return False
    text = json.dumps(schema)
    if '"$ref"' in text and ("http://" in text or "https://" in text):
        return False  # no remote references
    return _schema_depth(schema) <= MAX_SCHEMA_DEPTH


class ToolValidator:
    """Validates tool arguments against the registered input schema and
    (when configured) tool results against the output schema."""

    def validate_arguments(self, tool: ToolRecord, arguments: Any) -> None:
        """Raises ToolValidationFailed on any violation."""
        from security.mcp_gateway.gateway import ToolValidationFailed
        if arguments is not None:
            import json
            try:
                size = len(json.dumps(arguments).encode())
            except (TypeError, ValueError):
                raise ToolValidationFailed("arguments_not_serializable") from None
            if size > MAX_ARGUMENT_BYTES:
                raise ToolValidationFailed("arguments_too_large")
        try:
            jsonschema.validate(instance=arguments if arguments is not None else {},
                                schema=tool.input_schema)
        except jsonschema.ValidationError as exc:
            raise ToolValidationFailed(
                f"invalid_arguments:{exc.absolute_path[0] if exc.absolute_path else 'root'}"
            ) from None
        except jsonschema.SchemaError:
            raise ToolValidationFailed("invalid_tool_schema") from None

    def validate_result(self, tool: ToolRecord, result: Any) -> None:
        """Output validation interface. Missing output schema = accept bounded
        result; configured schema = enforce. Oversized results always fail."""
        import json

        from security.mcp_gateway.gateway import ToolValidationFailed
        try:
            size = len(json.dumps(result).encode())
        except (TypeError, ValueError):
            raise ToolValidationFailed("result_not_serializable") from None
        if size > min(tool.max_output_bytes, MAX_RESULT_BYTES):
            raise ToolValidationFailed("result_too_large")
        if tool.output_schema is not None:
            try:
                jsonschema.validate(instance=result, schema=tool.output_schema)
            except jsonschema.ValidationError:
                raise ToolValidationFailed("invalid_result") from None
            except jsonschema.SchemaError:
                raise ToolValidationFailed("invalid_tool_schema") from None
