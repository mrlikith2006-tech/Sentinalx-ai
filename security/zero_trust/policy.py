"""Zero Trust policy schemas: rule/bundle definitions and structural validation.

A PolicyBundle is the unit of versioned, human-approved authorization policy.
It is data only — no code, no secrets. Conditions are attribute tests over a
flattened evaluation context (subject/resource/request/risk/env); they can
never execute anything.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(-[a-z0-9.]+)?$")
MAX_RULES = 512
MAX_CONDITIONS_PER_RULE = 32

# Attribute namespaces that may appear in ``when`` conditions.
ATTRIBUTE_ROOTS = ("subject.", "resource.", "request.", "risk.", "env.")
RISK_ROOT = "risk."


class Effect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class ConditionSpec(BaseModel):
    """One attribute test. ``value`` forms:

    - scalar          -> attribute equals value (list attribute: any element)
    - list            -> attribute (or any element) is in the list
    - {"op": ..., "value": ...} or bare op keys -> explicit operator

    Operators: eq, neq, in, nin, exists, gt, gte, lt, lte, contains,
    prefix, suffix, matches (fnmatch glob).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class PolicyRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(min_length=1, max_length=96, pattern=r"^[a-z0-9][a-z0-9_.\-]*$")
    effect: Effect
    description: str = Field(default="", max_length=512)
    actions: tuple[str, ...] = Field(min_length=1, max_length=64)
    resource_types: tuple[str, ...] = ()          # empty = any type
    resource_id_patterns: tuple[str, ...] = ()    # fnmatch globs; empty = any id
    when: dict[str, Any] = Field(default_factory=dict, max_length=MAX_CONDITIONS_PER_RULE)
    priority: int = Field(default=0, ge=-1000, le=1000)
    enabled: bool = True

    @field_validator("when")
    @classmethod
    def _check_paths(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > MAX_CONDITIONS_PER_RULE:
            raise ValueError("too many conditions")
        for path in value:
            if not path.startswith(ATTRIBUTE_ROOTS):
                raise ValueError(f"condition path {path!r} must start with one of {ATTRIBUTE_ROOTS}")
        return value

    @field_validator("actions")
    @classmethod
    def _check_actions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for action in value:
            if not action or len(action) > 128 or action.count("*") > 1 or "*" in action[:-1]:
                raise ValueError(f"invalid action pattern {action!r}")
        return value


class RoleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    description: str = Field(default="", max_length=256)
    permissions: tuple[str, ...] = ()


class RoleBinding(BaseModel):
    """Assigns roles to a subject (agent_ref or subject_ref) inside this org bundle."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    subject_ref: UUID
    roles: tuple[str, ...] = Field(min_length=1, max_length=32)


class PolicyBundle(BaseModel):
    """Versioned policy document. ``status`` lifecycle:
    draft -> proposed -> approved -> active (active/superseded terminal-ish)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str = Field(pattern=VERSION_PATTERN.pattern)
    organization_id: UUID
    status: Literal["draft", "proposed", "approved", "active", "superseded", "rejected"] = "draft"
    rules: tuple[PolicyRule, ...] = Field(default=(), max_length=MAX_RULES)
    roles: dict[str, RoleDefinition] = Field(default_factory=dict)
    role_bindings: tuple[RoleBinding, ...] = ()
    description: str = Field(default="", max_length=1024)
    proposed_by: UUID | None = None
    approved_by: UUID | None = None
    created_at: datetime | None = None
    activated_at: datetime | None = None

    @property
    def content_hash(self) -> str:
        """Stable hash of the policy-relevant content (excludes lifecycle fields)."""
        payload = self.model_dump(mode="json", exclude={
            "status", "proposed_by", "approved_by", "created_at", "activated_at"})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class PolicyValidationIssue(BaseModel):
    model_config = ConfigDict(frozen=True)
    rule_id: str | None
    code: str
    message: str


# -- condition evaluation ----------------------------------------------------

_OPERATORS = ("eq", "neq", "in", "nin", "exists", "gt", "gte", "lt", "lte",
              "contains", "prefix", "suffix", "matches")


def _unwrap_spec(spec: Any) -> tuple[str, Any]:
    """Normalize a condition value into (operator, operand)."""
    if isinstance(spec, dict):
        ops = [k for k in spec if k in _OPERATORS]
        if len(ops) == 1 and len(spec) == 1:
            return ops[0], spec[ops[0]]
        if len(ops) == 1 and "value" in spec:
            return ops[0], spec["value"]
        raise ValueError(f"Malformed condition spec {spec!r}")
    if isinstance(spec, list):
        return "in", spec
    return "eq", spec


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def evaluate_condition(actual: Any, missing: bool, spec: Any) -> bool:
    """Evaluate one condition. Missing attributes never match (fail closed)."""
    if missing:
        return False
    try:
        op, operand = _unwrap_spec(spec)
    except ValueError:
        return False
    candidates = _as_list(actual)

    def any_match(fn) -> bool:
        return any(fn(c) for c in candidates)

    if op == "eq":
        return any_match(lambda c: c == operand)
    if op == "neq":
        return all(c != operand for c in candidates)
    if op == "in":
        allowed = set(_as_list(operand))
        return any_match(lambda c: c in allowed)
    if op == "nin":
        denied = set(_as_list(operand))
        return all(c not in denied for c in candidates)
    if op == "exists":
        return bool(operand) == (actual is not None)
    if op in ("gt", "gte", "lt", "lte"):
        if not all(isinstance(c, (int, float)) and isinstance(operand, (int, float))
                   for c in [*candidates, operand]):
            return False
        ops = {"gt": lambda a, b: a > b, "gte": lambda a, b: a >= b,
               "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b}
        return any_match(lambda c: ops[op](c, operand))
    if op == "contains":
        return any_match(lambda c: isinstance(c, str) and str(operand) in c)
    if op == "prefix":
        return any_match(lambda c: isinstance(c, str) and c.startswith(str(operand)))
    if op == "suffix":
        return any_match(lambda c: isinstance(c, str) and c.endswith(str(operand)))
    if op == "matches":
        patterns = _as_list(operand)
        return any_match(lambda c: isinstance(c, str)
                         and any(fnmatch.fnmatchcase(c, str(p)) for p in patterns))
    return False


def action_matches(patterns: tuple[str, ...], action: str) -> bool:
    for pattern in patterns:
        if pattern == "*":
            return True
        if pattern.endswith("*"):
            if action.startswith(pattern[:-1]):
                return True
        elif pattern == action:
            return True
    return False
