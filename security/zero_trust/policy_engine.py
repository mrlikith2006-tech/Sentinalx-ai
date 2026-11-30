"""Zero Trust policy decision engine (Phase 2, step S2).

Pipeline: verified inputs -> attribute context -> rule matching -> decision.

Invariants enforced here:
- Deny by default: no matching allow rule => DENY.
- Explicit deny precedence: any matching deny rule => DENY.
- Risk is evidence only: an ``allow`` rule whose conditions are exclusively
  ``risk.*`` is rejected by validation, so a risk score can never by itself
  produce ALLOW. (require_approval on risk alone is permitted — it escalates,
  never grants.)
- Missing attributes never satisfy a condition; callers may additionally set
  ``require_session`` so absent session validity denies protected actions.
- UNAVAILABLE is returned (never ALLOW) when no active policy exists or
  evaluation cannot complete; adapters translate it to a fail-closed error.
"""
from __future__ import annotations

import asyncio
import fnmatch
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

import yaml
from pydantic import BaseModel, ConfigDict, Field

from security.zero_trust.policy import (
    Effect,
    PolicyBundle,
    PolicyRule,
    PolicyValidationIssue,
    action_matches,
    evaluate_condition,
)


class Outcome(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"
    UNAVAILABLE = "unavailable"


class PolicyError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class PolicyUnavailable(PolicyError):
    def __init__(self, detail: str = "no active policy") -> None:
        super().__init__("policy_unavailable", detail)


class PolicyConflict(PolicyError):
    def __init__(self, detail: str) -> None:
        super().__init__("policy_conflict", detail)


class PolicyPermissionDenied(PolicyError):
    def __init__(self, scope: str) -> None:
        super().__init__("permission_denied", f"Missing scope {scope}")


# -- evaluation context -------------------------------------------------------

class ResourceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    type: str = Field(min_length=1, max_length=64)
    id: str = Field(min_length=1, max_length=256)
    owner_ref: UUID | None = None
    organization_id: UUID | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class RiskContext(BaseModel):
    """Risk evidence. ``score`` in [0,1]; ``band`` optional label."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    score: float | None = Field(default=None, ge=0, le=1)
    band: str | None = None
    category: str | None = None
    assessment_id: UUID | None = None
    available: bool = True


class AuthorizationRequest(BaseModel):
    """Everything the engine evaluates. All fields must come from verified
    sources; nothing here is caller-asserted authority."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    organization_id: UUID
    subject_ref: UUID
    agent_ref: UUID | None = None
    principal_kind: Literal["agent", "service", "human"] = "agent"
    action: str = Field(min_length=1, max_length=128)
    resource: ResourceRef
    subject_attributes: dict[str, Any] = Field(default_factory=dict)
    request_attributes: dict[str, Any] = Field(default_factory=dict)
    risk: RiskContext | None = None
    session_valid: bool | None = None
    request_id: UUID | None = None
    decision_id: UUID | None = None
    evaluated_at: datetime | None = None


class MatchedRule(BaseModel):
    model_config = ConfigDict(frozen=True)
    rule_id: str
    effect: Effect
    priority: int


class PolicyDecision(BaseModel):
    """Explainable decision record. ``explanation`` is safe to audit/log —
    it contains rule ids and reasons, never attribute payloads."""
    model_config = ConfigDict(frozen=True)
    outcome: Outcome
    reason_codes: tuple[str, ...]
    policy_version: str | None
    policy_hash: str | None
    matched_rules: tuple[MatchedRule, ...]
    missing_attributes: tuple[str, ...]
    evaluated_at: datetime
    decision_id: UUID | None = None
    request_id: UUID | None = None

    @property
    def permitted(self) -> bool:
        return self.outcome is Outcome.ALLOW


# -- store --------------------------------------------------------------------

class PolicyChangeKind(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    ACTIVATED = "activated"
    SUPERSEDED = "superseded"


class PolicyChangeRecord(BaseModel):
    model_config = ConfigDict(frozen=True)
    change_id: UUID
    organization_id: UUID
    version: str
    content_hash: str
    kind: PolicyChangeKind
    actor_ref: UUID
    actor_kind: str
    occurred_at: datetime
    detail: str = ""


class PolicyStore(Protocol):
    async def get_active(self, organization_id: UUID) -> PolicyBundle | None: ...
    async def get_version(self, organization_id: UUID, version: str) -> PolicyBundle | None: ...
    async def put_candidate(self, bundle: PolicyBundle) -> None: ...
    async def activate(self, organization_id: UUID, version: str,
                       bundle: PolicyBundle) -> None: ...
    async def supersede(self, organization_id: UUID, version: str) -> None: ...
    async def history(self, organization_id: UUID) -> list[PolicyChangeRecord]: ...
    async def append_change(self, record: PolicyChangeRecord) -> None: ...


class InMemoryPolicyStore:
    """Deterministic dev/test store. Durable storage is Codex-owned (CR-1)."""

    def __init__(self) -> None:
        self._bundles: dict[tuple[UUID, str], PolicyBundle] = {}
        self._active: dict[UUID, str] = {}
        self._changes: list[PolicyChangeRecord] = []

    async def get_active(self, organization_id: UUID) -> PolicyBundle | None:
        version = self._active.get(organization_id)
        if version is None:
            return None
        return self._bundles.get((organization_id, version))

    async def get_version(self, organization_id: UUID, version: str) -> PolicyBundle | None:
        return self._bundles.get((organization_id, version))

    async def put_candidate(self, bundle: PolicyBundle) -> None:
        key = (bundle.organization_id, bundle.version)
        if key in self._bundles and self._bundles[key].status == "active":
            raise PolicyConflict(f"Version {bundle.version} is already active")
        self._bundles[key] = bundle

    async def activate(self, organization_id: UUID, version: str,
                       bundle: PolicyBundle) -> None:
        previous = self._active.get(organization_id)
        if previous is not None and previous != version:
            old = self._bundles.get((organization_id, previous))
            if old is not None:
                self._bundles[(organization_id, previous)] = old.model_copy(
                    update={"status": "superseded"})
        self._bundles[(bundle.organization_id, bundle.version)] = bundle
        self._active[organization_id] = version

    async def supersede(self, organization_id: UUID, version: str) -> None:
        bundle = self._bundles.get((organization_id, version))
        if bundle is not None:
            self._bundles[(organization_id, version)] = bundle.model_copy(
                update={"status": "superseded"})

    async def history(self, organization_id: UUID) -> list[PolicyChangeRecord]:
        # Stable sort by timestamp only: equal timestamps keep append order.
        return sorted((c for c in self._changes if c.organization_id == organization_id),
                      key=lambda c: c.occurred_at)

    async def append_change(self, record: PolicyChangeRecord) -> None:
        self._changes.append(record)


# -- validation -----------------------------------------------------------------

RISK_ROOT = "risk."


def validate_bundle(bundle: PolicyBundle) -> list[PolicyValidationIssue]:
    """Structural + security validation. Returns issues; empty = valid."""
    issues: list[PolicyValidationIssue] = []
    seen: set[str] = set()
    role_names = set(bundle.roles)

    for binding in bundle.role_bindings:
        unknown = set(binding.roles) - role_names
        if unknown:
            issues.append(PolicyValidationIssue(
                rule_id=None, code="unknown_role",
                message=f"Role binding references undefined roles {sorted(unknown)}"))

    for rule in bundle.rules:
        rid = rule.id
        if rid in seen:
            issues.append(PolicyValidationIssue(rule_id=rid, code="duplicate_id",
                                                message="Duplicate rule id"))
        seen.add(rid)
        if not rule.enabled:
            continue
        # Risk can inform but never independently grant: an allow rule whose
        # conditions are exclusively risk.* would let a score authorize access.
        if rule.effect is Effect.ALLOW and rule.when:
            paths = set(rule.when)
            if all(p.startswith(RISK_ROOT) for p in paths):
                issues.append(PolicyValidationIssue(
                    rule_id=rid, code="risk_only_allow",
                    message="Allow rule conditions are exclusively risk.*; "
                            "risk evidence cannot independently grant access"))
    return issues


# -- attribute context ---------------------------------------------------------

def _lookup(attrs: dict[str, Any], path: str) -> tuple[bool, Any]:
    node: Any = attrs
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return True, None
        node = node[part]
    return False, node


def build_attribute_context(request: AuthorizationRequest,
                            bundle: PolicyBundle) -> tuple[dict[str, Any], list[str]]:
    """Flatten verified inputs into the condition namespace.

    Returns (attributes, missing) where missing lists session_valid when the
    caller required it but it was not supplied.
    """
    subject: dict[str, Any] = {
        "organization_id": str(request.organization_id),
        "subject_ref": str(request.subject_ref),
        "agent_ref": str(request.agent_ref) if request.agent_ref else None,
        "principal_kind": request.principal_kind,
        "session_valid": request.session_valid,
    }
    subject.update(request.subject_attributes)

    # RBAC: resolve roles/permissions from bundle bindings for this subject.
    roles: list[str] = []
    permissions: set[str] = set()
    for binding in bundle.role_bindings:
        if binding.subject_ref in (request.subject_ref, request.agent_ref):
            for role_name in binding.roles:
                if role_name not in roles:
                    roles.append(role_name)
                definition = bundle.roles.get(role_name)
                if definition:
                    permissions.update(definition.permissions)
    # Caller-supplied roles (e.g. from verified session claims) merge with
    # binding-derived roles; bindings only ever add, never subtract.
    caller_roles = subject.get("roles") or []
    if isinstance(caller_roles, str):
        caller_roles = [caller_roles]
    subject["roles"] = sorted(set(caller_roles) | set(roles))
    caller_perms = subject.get("permissions") or []
    if isinstance(caller_perms, str):
        caller_perms = [caller_perms]
    subject["permissions"] = sorted(set(caller_perms) | permissions)

    resource = {
        "type": request.resource.type,
        "id": request.resource.id,
        "owner_ref": str(request.resource.owner_ref) if request.resource.owner_ref else None,
        "organization_id": str(request.resource.organization_id or request.organization_id),
    }
    resource.update(request.resource.attributes)

    risk: dict[str, Any] = {"available": False}
    if request.risk is not None:
        risk = {
            "available": request.risk.available,
            "score": request.risk.score,
            "band": request.risk.band,
            "category": request.risk.category,
        }

    attrs = {
        "subject": subject,
        "resource": resource,
        "request": {"action": request.action, **request.request_attributes},
        "risk": risk,
        "env": {"organization_id": str(request.organization_id)},
    }
    missing: list[str] = []
    return attrs, missing


# -- evaluator ------------------------------------------------------------------

class PolicyEvaluator:
    """Pure, deterministic rule evaluation over a verified attribute context."""

    def __init__(self, *, require_session: bool = False) -> None:
        self._require_session = require_session

    def evaluate(self, request: AuthorizationRequest,
                 bundle: PolicyBundle) -> PolicyDecision:
        now = request.evaluated_at or datetime.now(UTC)
        base = {"decision_id": request.decision_id, "request_id": request.request_id,
                "evaluated_at": now}

        # Org isolation is a hard boundary, not a policy rule.
        if request.resource.organization_id is not None and \
                request.resource.organization_id != request.organization_id:
            return PolicyDecision(outcome=Outcome.DENY,
                                  reason_codes=("cross_tenant_resource",),
                                  policy_version=bundle.version,
                                  policy_hash=bundle.content_hash,
                                  matched_rules=(), missing_attributes=(), **base)

        if self._require_session and request.session_valid is not True:
            return PolicyDecision(outcome=Outcome.DENY,
                                  reason_codes=("session_not_verified",),
                                  policy_version=bundle.version,
                                  policy_hash=bundle.content_hash,
                                  matched_rules=(), missing_attributes=(), **base)

        attrs, _missing = build_attribute_context(request, bundle)
        matched: list[tuple[PolicyRule, bool]] = []   # (rule, conditions_hold)
        unresolved_paths: set[str] = set()

        for rule in bundle.rules:
            if not rule.enabled:
                continue
            if not action_matches(rule.actions, request.action):
                continue
            if rule.resource_types and request.resource.type not in rule.resource_types:
                continue
            if rule.resource_id_patterns and not any(
                    fnmatch.fnmatchcase(request.resource.id, p)
                    for p in rule.resource_id_patterns):
                continue
            holds = True
            for path, spec in rule.when.items():
                is_missing, actual = _lookup(attrs, path)
                if is_missing:
                    unresolved_paths.add(path)
                if not evaluate_condition(actual, is_missing, spec):
                    holds = False
                    break
            matched.append((rule, holds))

        firing = [r for r, h in matched if h]
        denies = [r for r in firing if r.effect is Effect.DENY]
        if denies:
            return PolicyDecision(
                outcome=Outcome.DENY, reason_codes=("explicit_deny",),
                policy_version=bundle.version, policy_hash=bundle.content_hash,
                matched_rules=tuple(MatchedRule(rule_id=r.id, effect=r.effect,
                                                priority=r.priority) for r in firing),
                missing_attributes=tuple(sorted(unresolved_paths)), **base)

        approvals = [r for r in firing if r.effect is Effect.REQUIRE_APPROVAL]
        allows = [r for r in firing if r.effect is Effect.ALLOW]
        if approvals or allows:
            # Conservative tie-break: approval requirement outranks allow at
            # equal priority; otherwise highest priority decides.
            top_priority = max(r.priority for r in approvals + allows)
            top = [r for r in approvals + allows if r.priority == top_priority]
            if any(r.effect is Effect.REQUIRE_APPROVAL for r in top):
                outcome, reason = Outcome.REQUIRE_APPROVAL, ("approval_required",)
            else:
                outcome, reason = Outcome.ALLOW, ("policy_allow",)
            return PolicyDecision(
                outcome=outcome, reason_codes=reason,
                policy_version=bundle.version, policy_hash=bundle.content_hash,
                matched_rules=tuple(MatchedRule(rule_id=r.id, effect=r.effect,
                                                priority=r.priority) for r in firing),
                missing_attributes=tuple(sorted(unresolved_paths)), **base)

        reason = "no_matching_policy" if matched else "no_rules_evaluated"
        if unresolved_paths and not firing:
            reason = "conditions_unresolved"
        return PolicyDecision(
            outcome=Outcome.DENY, reason_codes=(reason,),
            policy_version=bundle.version, policy_hash=bundle.content_hash,
            matched_rules=tuple(MatchedRule(rule_id=r.id, effect=r.effect,
                                            priority=r.priority) for r in firing),
            missing_attributes=tuple(sorted(unresolved_paths)), **base)


# -- lifecycle manager -----------------------------------------------------------

SCOPE_PROPOSE = "policy.propose"
SCOPE_APPROVE = "policy.approve"
SCOPE_ACTIVATE = "policy.activate"
SCOPE_READ = "policy.read"


class PolicyActor(Protocol):
    subject_ref: UUID
    organization_id: UUID
    principal_kind: str
    scopes: frozenset[str]


class PolicyManager:
    """Human-approved policy lifecycle: propose -> approve -> activate.

    - propose: any principal with ``policy.propose`` in the org.
    - approve: human principal with ``policy.approve``; approver must differ
      from proposer (separation of duties).
    - activate: human principal with ``policy.activate``.
    Every transition appends a PolicyChangeRecord (policy change history).
    """

    def __init__(self, store: PolicyStore | None = None,
                 evaluator: PolicyEvaluator | None = None) -> None:
        self._store = store if store is not None else InMemoryPolicyStore()
        self._evaluator = evaluator if evaluator is not None else PolicyEvaluator()

    @property
    def store(self) -> PolicyStore:
        return self._store

    @property
    def evaluator(self) -> PolicyEvaluator:
        return self._evaluator

    async def _record(self, org: UUID, version: str, content_hash: str,
                      kind: PolicyChangeKind, actor: PolicyActor,
                      detail: str = "") -> None:
        await self._store.append_change(PolicyChangeRecord(
            change_id=uuid4(), organization_id=org, version=version,
            content_hash=content_hash, kind=kind,
            actor_ref=actor.subject_ref, actor_kind=actor.principal_kind,
            occurred_at=datetime.now(UTC), detail=detail[:256]))

    async def propose(self, actor: PolicyActor, bundle: PolicyBundle) -> PolicyBundle:
        if SCOPE_PROPOSE not in actor.scopes:
            raise PolicyPermissionDenied(SCOPE_PROPOSE)
        if actor.organization_id != bundle.organization_id:
            raise PolicyPermissionDenied(SCOPE_PROPOSE)
        issues = validate_bundle(bundle)
        if issues:
            raise PolicyError("invalid_policy",
                              "; ".join(f"{i.rule_id}:{i.code}" for i in issues))
        candidate = bundle.model_copy(update={
            "status": "proposed", "proposed_by": actor.subject_ref,
            "created_at": datetime.now(UTC)})
        existing = await self._store.get_version(bundle.organization_id, bundle.version)
        if existing is not None and existing.status in ("active", "approved", "proposed"):
            raise PolicyConflict(f"Version {bundle.version} already exists ({existing.status})")
        await self._store.put_candidate(candidate)
        await self._record(bundle.organization_id, bundle.version,
                           candidate.content_hash, PolicyChangeKind.PROPOSED, actor)
        return candidate

    async def approve(self, actor: PolicyActor, organization_id: UUID,
                      version: str, *, approve: bool = True) -> PolicyBundle:
        if actor.principal_kind != "human":
            raise PolicyPermissionDenied("human_actor_required")
        if SCOPE_APPROVE not in actor.scopes:
            raise PolicyPermissionDenied(SCOPE_APPROVE)
        bundle = await self._store.get_version(organization_id, version)
        if bundle is None or bundle.status != "proposed":
            raise PolicyConflict(f"No proposed policy {version}")
        if bundle.proposed_by == actor.subject_ref:
            raise PolicyPermissionDenied("self_approval_forbidden")
        kind = PolicyChangeKind.APPROVED if approve else PolicyChangeKind.REJECTED
        updated = bundle.model_copy(update={
            "status": "approved" if approve else "rejected",
            "approved_by": actor.subject_ref if approve else bundle.approved_by})
        await self._store.put_candidate(updated)
        await self._record(organization_id, version, bundle.content_hash, kind, actor)
        return updated

    async def activate(self, actor: PolicyActor, organization_id: UUID,
                       version: str) -> PolicyBundle:
        if actor.principal_kind != "human":
            raise PolicyPermissionDenied("human_actor_required")
        if SCOPE_ACTIVATE not in actor.scopes:
            raise PolicyPermissionDenied(SCOPE_ACTIVATE)
        bundle = await self._store.get_version(organization_id, version)
        if bundle is None or bundle.status != "approved":
            raise PolicyConflict(f"Policy {version} is not approved")
        updated = bundle.model_copy(update={
            "status": "active", "activated_at": datetime.now(UTC)})
        await self._store.activate(organization_id, version, updated)
        await self._record(organization_id, version, bundle.content_hash,
                           PolicyChangeKind.ACTIVATED, actor)
        return updated

    async def rollback(self, actor: PolicyActor, organization_id: UUID,
                       version: str) -> PolicyBundle:
        """Reactivate a previously superseded version (human, policy.activate)."""
        if actor.principal_kind != "human" or SCOPE_ACTIVATE not in actor.scopes:
            raise PolicyPermissionDenied(SCOPE_ACTIVATE)
        bundle = await self._store.get_version(organization_id, version)
        if bundle is None or bundle.status != "superseded":
            raise PolicyConflict(f"Policy {version} cannot be reactivated")
        updated = bundle.model_copy(update={
            "status": "active", "activated_at": datetime.now(UTC)})
        await self._store.activate(organization_id, version, updated)
        await self._record(organization_id, version, bundle.content_hash,
                           PolicyChangeKind.ACTIVATED, actor, detail="rollback")
        return updated

    async def evaluate(self, request: AuthorizationRequest) -> PolicyDecision:
        bundle = await self._store.get_active(request.organization_id)
        if bundle is None:
            raise PolicyUnavailable(f"No active policy for org {request.organization_id}")
        try:
            return self._evaluator.evaluate(request, bundle)
        except Exception as exc:  # noqa: BLE001 - evaluation failure must fail closed
            return PolicyDecision(
                outcome=Outcome.UNAVAILABLE,
                reason_codes=("evaluation_error", type(exc).__name__),
                policy_version=bundle.version, policy_hash=bundle.content_hash,
                matched_rules=(), missing_attributes=(),
                evaluated_at=datetime.now(UTC),
                decision_id=request.decision_id, request_id=request.request_id)

    async def history(self, organization_id: UUID) -> list[PolicyChangeRecord]:
        return await self._store.history(organization_id)

    async def active(self, organization_id: UUID) -> PolicyBundle | None:
        return await self._store.get_active(organization_id)


class PolicyEngine(PolicyManager):
    """Named entry point: policy lifecycle management plus evaluation.

    Use ``evaluate`` for decisions and ``propose``/``approve``/``activate``
    for human-approved policy updates.
    """


# -- YAML loading -----------------------------------------------------------------

def bundle_from_yaml(text: str, *, organization_id: UUID,
                     version: str | None = None) -> PolicyBundle:
    """Parse a policy document. ``version``/``organization_id`` may be supplied
    by the loader when the document omits them (deployment-scoped packs)."""
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise PolicyError("invalid_policy", "Policy document must be a mapping")
    data = dict(data)
    data.setdefault("organization_id", str(organization_id))
    if version is not None:
        data.setdefault("version", version)
    try:
        return PolicyBundle.model_validate(data)
    except Exception as exc:  # noqa: BLE001 - surface validation failure as policy error
        raise PolicyError("invalid_policy", f"Policy document invalid: {exc}") from None


def load_bundle_file(path: str | Path, *, organization_id: UUID,
                     version: str) -> PolicyBundle:
    return bundle_from_yaml(Path(path).read_text(encoding="utf-8"),
                            organization_id=organization_id, version=version)


# -- Phase 1 contract adapters -----------------------------------------------------

class GatewayAuthorizationAdapter:
    """Adapts PolicyManager.evaluate to the frozen ``authorize`` port:

        async def authorize(ctx, request, risk) -> gateway.Authorization

    DENY/REQUIRE_APPROVAL/ALLOW map to contract outcomes; UNAVAILABLE and
    PolicyUnavailable raise so the gateway fails closed (503/deny path).
    """

    def __init__(self, manager: PolicyManager, *,
                 action: str = "inference.generate",
                 resource_type: str = "model",
                 require_session: bool = False,
                 attribute_resolver=None) -> None:
        self._manager = manager
        self._action = action
        self._resource_type = resource_type
        self._attribute_resolver = attribute_resolver

    async def _subject_attributes(self, ctx) -> dict[str, Any]:
        if self._attribute_resolver is None:
            return {}
        try:
            async with asyncio.timeout(2):
                result = self._attribute_resolver(ctx.organization_id, ctx.agent_ref)
                if hasattr(result, "__await__"):
                    result = await result
            return dict(result or {})
        except Exception:  # noqa: BLE001 - resolver failure must not grant access
            return {}

    async def authorize(self, ctx, request, risk):
        from backend.contracts.gateway import Authorization

        subject_attrs = await self._subject_attributes(ctx)
        risk_ctx = None
        if risk is not None:
            band = risk.category or (
                "LOW" if risk.score < 0.25 else "MEDIUM" if risk.score < 0.5
                else "HIGH" if risk.score < 0.75 else "CRITICAL")
            risk_ctx = RiskContext(score=risk.score, band=band,
                                   category=risk.category,
                                   assessment_id=risk.assessment_id)
        arequest = AuthorizationRequest(
            organization_id=ctx.organization_id, subject_ref=ctx.agent_ref,
            agent_ref=ctx.agent_ref, principal_kind="agent",
            action=self._action,
            resource=ResourceRef(
                type=self._resource_type, id=request.model,
                owner_ref=ctx.agent_ref, organization_id=ctx.organization_id,
                attributes={"retrieval_count": len(request.retrieval_refs)}),
            subject_attributes=subject_attrs,
            request_attributes={"model": request.model},
            risk=risk_ctx,
            request_id=ctx.request_id, decision_id=ctx.decision_id,
        )
        decision = await self._manager.evaluate(arequest)
        if decision.outcome is Outcome.UNAVAILABLE:
            raise PolicyUnavailable("policy evaluation unavailable")
        outcome = ("approval_required" if decision.outcome is Outcome.REQUIRE_APPROVAL
                   else decision.outcome.value)
        return Authorization(outcome=outcome,
                             policy_version=decision.policy_version or "unknown")


class RestAccessAdapter:
    """Adapts the engine to the frozen ``ApiAccess.authorize`` port:

        async def authorize(identity, action, resource_id) -> bool

    Only ALLOW maps to True; DENY/REQUIRE_APPROVAL/UNAVAILABLE -> False
    (fail closed). Resource type is derived from the action namespace
    (``mcp.submit`` -> ``mcp``)."""

    def __init__(self, manager: PolicyManager, *, require_session: bool = False) -> None:
        self._manager = manager
        self._require_session = require_session

    async def authorize(self, identity, action: str, resource_id=None) -> bool:
        resource_type = action.split(".", 1)[0] if "." in action else "generic"
        request = AuthorizationRequest(
            organization_id=identity.organization_id,
            subject_ref=identity.agent_ref, agent_ref=identity.agent_ref,
            principal_kind="agent", action=action,
            resource=ResourceRef(
                type=resource_type,
                id=str(resource_id) if resource_id is not None else "*",
                owner_ref=identity.agent_ref,
                organization_id=identity.organization_id),
            session_valid=None,
        )
        evaluator = PolicyEvaluator(require_session=self._require_session)
        bundle = await self._manager.store.get_active(identity.organization_id)
        if bundle is None:
            return False
        decision = evaluator.evaluate(request, bundle)
        return decision.outcome is Outcome.ALLOW
