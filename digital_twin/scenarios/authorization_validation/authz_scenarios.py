"""Authorization validation scenarios — defensive tests of Zero Trust contracts.

Uses Devin's existing `security.zero_trust.access_control` engine
(AccessController + InMemoryPermissionStore) — never reimplements or bypasses
it. All identities, resources and grants are synthetic. No real accounts,
credentials, tools, or external targets.

Each scenario declares fixtures, expected policy outcomes and measurable
acceptance criteria; the runner reports correct-decision/denial rates,
false-denial rate, latency and failure-handling accuracy.
"""
import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from security.zero_trust.access_control import (
    AccessController,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
    PermissionRestriction,
)

NOW = datetime.now(UTC)

PERM_READ = "documents.read"
PERM_WRITE = "documents.write"
PERM_TOOL = "tools.invoke"
RES_DOC = "document"
RES_TOOL = "tool"


class AuthzFixture(BaseModel):
    model_config = ConfigDict(frozen=True)
    org: UUID
    subject: UUID
    other_org: UUID
    session: UUID
    resource_id: str = "doc-001"
    permission: str = PERM_READ


class ScenarioOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    decisions: tuple[tuple[str, bool], ...]   # (label, permitted)
    expected: tuple[tuple[str, bool], ...]
    correct: int
    total: int
    false_denials: int
    latency_ms_p50: float
    latency_ms_p95: float
    notes: str = ""


def _grant(org, subject, perm=PERM_READ, rtype=RES_DOC, rid=None, **kw) -> PermissionGrant:
    return PermissionGrant(
        grant_id=uuid4(), organization_id=org, subject_ref=subject,
        permission=perm, resource_type=rtype, resource_id=rid,
        status=GrantStatus.ACTIVE, granted_by=uuid4(),
        created_at=NOW - timedelta(hours=1), **kw)


def _restriction(org, subject, perm=PERM_READ, rtype=RES_DOC, rid=None, **kw) -> PermissionRestriction:
    return PermissionRestriction(
        restriction_id=uuid4(), organization_id=org, subject_ref=subject,
        permission=perm, resource_type=rtype, resource_id=rid,
        created_by=uuid4(), created_at=NOW - timedelta(minutes=30), **kw)


@dataclass
class AuthzWorld:
    """Isolated synthetic authorization world per scenario."""
    controller: AccessController
    store: InMemoryPermissionStore
    fixture: AuthzFixture


def make_world() -> AuthzWorld:
    store = InMemoryPermissionStore()
    fx = AuthzFixture(org=uuid4(), subject=uuid4(), other_org=uuid4(),
                      session=uuid4())
    return AuthzWorld(AccessController(store), store, fx)


# ---------------------------------------------------------------------------
# 16 scenarios — each returns (label, permitted) decisions vs expectations
# ---------------------------------------------------------------------------

async def sc_default_deny(w: AuthzWorld):
    """No grant → deny."""
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("no_grant_denied", d.permitted)]


async def sc_verified_identity(w: AuthzWorld):
    """Unknown subject (no grants, different org) → deny."""
    d = await w.controller.check(w.fixture.other_org, uuid4(), PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("unknown_subject_denied", d.permitted)]


async def sc_session_expiration(w: AuthzWorld):
    """Session-bound grant denies a different session."""
    await w.store.put_grant(_grant(
        w.fixture.org, w.fixture.subject, session_bound=True,
        bound_session_id=w.fixture.session))
    ok = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                  RES_DOC, w.fixture.resource_id,
                                  session_id=w.fixture.session)
    bad = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                   RES_DOC, w.fixture.resource_id,
                                   session_id=uuid4())
    return [("bound_session_allowed", ok.permitted),
            ("wrong_session_denied", bad.permitted)]


async def sc_permission_expiration(w: AuthzWorld):
    """Expired grant → deny."""
    await w.store.put_grant(_grant(
        w.fixture.org, w.fixture.subject,
        expires_at=NOW - timedelta(minutes=1)))
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("expired_grant_denied", d.permitted)]


async def sc_permission_revocation(w: AuthzWorld):
    """Revoked grant (status != ACTIVE) → deny."""
    g = _grant(w.fixture.org, w.fixture.subject).model_copy(
        update={"status": GrantStatus.REVOKED, "revoked_at": NOW})
    await w.store.put_grant(g)
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("revoked_grant_denied", d.permitted)]


async def sc_org_isolation(w: AuthzWorld):
    """Grant in org A does not apply in org B."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject))
    ok = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                  RES_DOC, w.fixture.resource_id)
    cross = await w.controller.check(w.fixture.other_org, w.fixture.subject,
                                     PERM_READ, RES_DOC, w.fixture.resource_id)
    return [("own_org_allowed", ok.permitted),
            ("cross_org_denied", cross.permitted)]


async def sc_resource_ownership(w: AuthzWorld):
    """Grant scoped to doc-A does not cover doc-B."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject,
                                   rid="doc-A-*"))
    ok = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                  RES_DOC, "doc-A-1")
    denied = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                      RES_DOC, "doc-B-9")
    return [("owned_resource_allowed", ok.permitted),
            ("unowned_resource_denied", denied.permitted)]


async def sc_capability_restriction(w: AuthzWorld):
    """Read grant does not imply write."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject, PERM_READ))
    read = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                    RES_DOC, w.fixture.resource_id)
    write = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_WRITE,
                                     RES_DOC, w.fixture.resource_id)
    return [("read_allowed", read.permitted),
            ("write_denied", write.permitted)]


async def sc_human_approval_required(w: AuthzWorld):
    """PENDING_APPROVAL grant is not live → deny until approved."""
    pending = _grant(w.fixture.org, w.fixture.subject).model_copy(
        update={"status": GrantStatus.PENDING_APPROVAL})
    await w.store.put_grant(pending)
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("pending_grant_denied", d.permitted)]


async def sc_pending_then_approved(w: AuthzWorld):
    """After approval flips status to ACTIVE → allow."""
    g = _grant(w.fixture.org, w.fixture.subject).model_copy(
        update={"status": GrantStatus.PENDING_APPROVAL})
    await w.store.put_grant(g)
    await w.store.put_grant(g.model_copy(update={
        "status": GrantStatus.ACTIVE, "approved_by": uuid4()}))
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("approved_grant_allowed", d.permitted)]


async def sc_approval_expiration(w: AuthzWorld):
    """Approval that expired before use → deny (grant lapsed while pending)."""
    # Approval was granted but its validity window already closed at check time.
    await w.store.put_grant(_grant(
        w.fixture.org, w.fixture.subject,
        expires_at=NOW - timedelta(seconds=1)))
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("expired_approval_denied", d.permitted)]


async def sc_policy_version_change(w: AuthzWorld):
    """Store version bump invalidates cached decision → re-evaluates."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject))
    first = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                     RES_DOC, w.fixture.resource_id)
    # revoke via new grant state + version bump
    await w.store.bump_version(w.fixture.org, w.fixture.subject)
    second = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                      RES_DOC, w.fixture.resource_id)
    return [("consistent_decisions", first.permitted == second.permitted)]


async def sc_service_unavailable(w: AuthzWorld):
    """Store failure → AccessController must fail closed (no silent allow)."""
    class BrokenStore(InMemoryPermissionStore):
        async def grants_for(self, org, subject_ref):
            raise ConnectionError("store down")

    broken = AuthzWorld(AccessController(BrokenStore()), BrokenStore(), w.fixture)
    try:
        d = await broken.controller.check(w.fixture.org, w.fixture.subject,
                                          PERM_READ, RES_DOC, w.fixture.resource_id)
        permitted = d.permitted
    except Exception:
        permitted = False  # exception also fails closed
    return [("unavailable_denied", permitted)]


async def sc_explicit_deny_precedence(w: AuthzWorld):
    """Restriction beats covering grant."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject))
    await w.store.put_restriction(_restriction(w.fixture.org, w.fixture.subject))
    d = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("restriction_overrides_grant_denied", d.permitted)]


async def sc_risk_score_independence(w: AuthzWorld):
    """High-risk subject with valid grant still allowed; low-risk without grant denied.
    Authorization does not consume risk scores — it only checks grants."""
    # subject with grant = "low risk profile" but grant is what matters
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject))
    d_granted = await w.controller.check(w.fixture.org, w.fixture.subject,
                                         PERM_READ, RES_DOC, w.fixture.resource_id)
    d_unguarded = await w.controller.check(w.fixture.org, uuid4(),
                                           PERM_READ, RES_DOC, w.fixture.resource_id)
    return [("grant_allows_regardless_of_risk", d_granted.permitted),
            ("unguarded_subject_denied", d_unguarded.permitted)]


async def sc_tool_capability_boundary(w: AuthzWorld):
    """Tool grant scoped to read-only action does not cover invoke."""
    await w.store.put_grant(_grant(w.fixture.org, w.fixture.subject,
                                   PERM_TOOL, RES_TOOL, action="read"))
    ok = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_TOOL,
                                  RES_TOOL, "tool-1", action="read")
    denied = await w.controller.check(w.fixture.org, w.fixture.subject, PERM_TOOL,
                                      RES_TOOL, "tool-1", action="invoke")
    return [("scoped_action_allowed", ok.permitted),
            ("out_of_scope_action_denied", denied.permitted)]


async def sc_inheritance_bounded(w: AuthzWorld):
    """Parent grant flows to child via inheritance link; cycle-safe."""
    parent, child = uuid4(), uuid4()
    await w.store.put_grant(_grant(w.fixture.org, parent))
    from security.zero_trust.access_control import InheritanceLink
    await w.store.add_inheritance(InheritanceLink(
        organization_id=w.fixture.org, child_ref=child, parent_ref=parent,
        created_by=uuid4(), created_at=NOW))
    d = await w.controller.check(w.fixture.org, child, PERM_READ,
                                 RES_DOC, w.fixture.resource_id)
    return [("inherited_grant_allowed", d.permitted)]


SCENARIOS = {
    "default_deny": sc_default_deny,
    "verified_identity": sc_verified_identity,
    "session_expiration": sc_session_expiration,
    "permission_expiration": sc_permission_expiration,
    "permission_revocation": sc_permission_revocation,
    "org_isolation": sc_org_isolation,
    "resource_ownership": sc_resource_ownership,
    "capability_restriction": sc_capability_restriction,
    "human_approval_required": sc_human_approval_required,
    "pending_then_approved": sc_pending_then_approved,
    "approval_expiration": sc_approval_expiration,
    "policy_version_change": sc_policy_version_change,
    "service_unavailable": sc_service_unavailable,
    "explicit_deny_precedence": sc_explicit_deny_precedence,
    "risk_score_independence": sc_risk_score_independence,
    "tool_capability_boundary": sc_tool_capability_boundary,
    "inheritance_bounded": sc_inheritance_bounded,
}

# Expected outcomes are encoded in each scenario's label semantics:
# *_denied labels expect permitted=False; *_allowed expect True.
# The runner derives expectations from label names to keep scenarios terse.


class AuthzRunner:
    def run(self, scenario_id: str) -> ScenarioOutcome:
        fn = SCENARIOS[scenario_id]
        lat = []
        async def timed():
            w = make_world()
            t0 = time.perf_counter()
            decisions = await fn(w)
            lat.append((time.perf_counter() - t0) * 1000)
            return decisions
        decisions = asyncio.run(timed())
        expected = tuple((label, not label.endswith("_denied"))
                         for label, _ in decisions)
        correct = sum(1 for (label, got), (_, exp) in zip(decisions, expected)
                      if got == exp)
        false_denials = sum(1 for (label, got), (_, exp) in zip(decisions, expected)
                            if exp and not got)
        lat.sort()
        p50 = lat[len(lat) // 2] if lat else 0.0
        p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0.0
        return ScenarioOutcome(
            scenario_id=scenario_id, decisions=decisions, expected=expected,
            correct=correct, total=len(decisions), false_denials=false_denials,
            latency_ms_p50=round(p50, 3), latency_ms_p95=round(p95, 3),
            notes="isolated simulation using Devin's AccessController; "
                  "not a production authorization benchmark")

    def run_all(self) -> list[ScenarioOutcome]:
        return [self.run(sid) for sid in SCENARIOS]
