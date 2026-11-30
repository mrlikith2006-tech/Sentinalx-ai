"""Dynamic permissions: grants, scopes, expiry, revocation, inheritance,
restrictions, least privilege, human approval, session binding, caching,
continuous verification, events/history, agent self-modification denial."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from security.tests.conftest import ORG, ORG_B, Actor, register_active_agent
from security.zero_trust.access_control import (
    ALL_PERMISSIONS,
    PRIVILEGED_PERMISSIONS,
    GrantDraft,
    GrantStatus,
    PermissionEventKind,
)
from security.zero_trust.continuous_verification import (
    ContinuousVerifier,
    RegistryStateVerifier,
    SessionManagerVerifier,
)
from security.zero_trust.permission_manager import (
    GrantNotFound,
    InvalidGrant,
    PermissionDenied,
    PermissionManager,
)


def manager_actor(org=ORG, kind="human", scopes=None, ref=None):
    return Actor(subject_ref=ref or uuid4(), organization_id=org,
                 principal_kind=kind,
                 scopes=scopes if scopes is not None else frozenset(
                     {"permissions.manage", "permissions.request",
                      "permissions.approve"}))


def draft(subject, permission="resources.read", **kw):
    return GrantDraft(subject_ref=subject, permission=permission, **kw)


class Sink:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)


async def granted(manager, actor, subject, permission="resources.read", **kw):
    return await manager.request_grant(actor, draft(subject, permission, **kw))


# -- grant lifecycle ---------------------------------------------------------

async def test_standard_grant_activates_immediately():
    m = PermissionManager()
    actor = manager_actor()
    subject = uuid4()
    grant = await granted(m, actor, subject)
    assert grant.status is GrantStatus.ACTIVE
    assert grant.approved_by == actor.subject_ref


async def test_unknown_permission_rejected():
    m = PermissionManager()
    with pytest.raises(InvalidGrant):
        await m.request_grant(manager_actor(), draft(uuid4(), "root.admin"))


async def test_all_eight_required_permissions_exist():
    required = {"resources.read", "resources.write", "tools.invoke",
                "security.events.read", "agents.manage", "approvals.request",
                "research.read", "policies.manage"}
    assert required <= ALL_PERMISSIONS
    assert {"permissions.manage", "policies.manage", "agents.manage"} <= PRIVILEGED_PERMISSIONS


async def test_check_permitted_and_denied():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    await granted(m, actor, subject, "resources.read",
                  resource_type="dataset", resource_id="ds-*")
    ok = await m.check(ORG, subject, "resources.read",
                       resource_type="dataset", resource_id="ds-1")
    assert ok.permitted and ok.reason == "grant"
    bad_type = await m.check(ORG, subject, "resources.read",
                             resource_type="model", resource_id="ds-1")
    assert not bad_type.permitted
    bad_id = await m.check(ORG, subject, "resources.read",
                           resource_type="dataset", resource_id="other")
    assert not bad_id.permitted
    wrong_perm = await m.check(ORG, subject, "resources.write",
                               resource_type="dataset", resource_id="ds-1")
    assert not wrong_perm.permitted


async def test_action_scoped_grant():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    await granted(m, actor, subject, "tools.invoke", action="read")
    assert (await m.check(ORG, subject, "tools.invoke",
                          action="read.file")).permitted
    assert not (await m.check(ORG, subject, "tools.invoke",
                              action="write.file")).permitted


async def test_temporary_permission_expiry():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject,
                          expires_at=datetime.now(UTC) + timedelta(milliseconds=50))
    assert (await m.check(ORG, subject, "resources.read")).permitted
    import asyncio
    await asyncio.sleep(0.06)
    # Lazily: is_live fails on expiry even before sweep.
    assert not (await m.check(ORG, subject, "resources.read")).permitted
    expired = await m.expire_due()
    assert any(g.grant_id == grant.grant_id for g in expired)
    kinds = [e.kind for e in await m.history(ORG, subject)]
    assert PermissionEventKind.GRANT_EXPIRED in kinds


async def test_revocation_and_stale_cache_safety():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject)
    assert (await m.check(ORG, subject, "resources.read")).permitted
    # Cached decision exists; revocation must invalidate via version bump.
    assert (await m.check(ORG, subject, "resources.read")).cached
    await m.revoke_grant(actor, ORG, grant.grant_id, reason="compromised")
    decision = await m.check(ORG, subject, "resources.read")
    assert not decision.permitted
    assert not decision.cached or decision.reason != "grant"


async def test_revoke_terminal_states():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject)
    await m.revoke_grant(actor, ORG, grant.grant_id)
    with pytest.raises(InvalidGrant):
        await m.revoke_grant(actor, ORG, grant.grant_id)


async def test_inheritance_with_restrictions():
    m = PermissionManager()
    actor = manager_actor()
    parent, child = uuid4(), uuid4()
    await granted(m, actor, parent, "resources.read")
    await granted(m, actor, parent, "resources.write")
    await m.add_inheritance(actor, ORG, child, parent)
    # Child inherits both.
    assert (await m.check(ORG, child, "resources.read")).permitted
    assert (await m.check(ORG, child, "resources.write")).permitted
    # Explicit restriction subtracts write for child only.
    await m.add_restriction(actor, ORG, child, "resources.write",
                            reason="read-only child")
    assert (await m.check(ORG, child, "resources.read")).permitted
    assert not (await m.check(ORG, child, "resources.write")).permitted
    # Parent unaffected.
    assert (await m.check(ORG, parent, "resources.write")).permitted


async def test_inheritance_cycle_rejected():
    m = PermissionManager()
    actor = manager_actor()
    a, b = uuid4(), uuid4()
    await m.add_inheritance(actor, ORG, a, b)
    with pytest.raises(InvalidGrant):
        await m.add_inheritance(actor, ORG, b, a)
    with pytest.raises(InvalidGrant):
        await m.add_inheritance(actor, ORG, a, a)


async def test_least_privilege_no_implied_permissions():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    await granted(m, actor, subject, "resources.read")
    for perm in ("resources.write", "tools.invoke", "security.events.read",
                 "agents.manage", "approvals.request", "research.read",
                 "policies.manage", "permissions.manage"):
        assert not (await m.check(ORG, subject, perm)).permitted, perm


async def test_agents_cannot_manage_permissions():
    m = PermissionManager()
    agent_actor = Actor(principal_kind="agent", scopes=frozenset({"permissions.manage"}))
    with pytest.raises(PermissionDenied):
        await m.request_grant(agent_actor, draft(uuid4()))
    with pytest.raises(PermissionDenied):
        await m.revoke_grant(agent_actor, ORG, uuid4())
    with pytest.raises(PermissionDenied):
        await m.add_restriction(agent_actor, ORG, uuid4(), "resources.read")


async def test_agents_cannot_self_approve_privileged():
    m = PermissionManager()
    requester = manager_actor()
    subject = uuid4()
    grant = await m.request_grant(requester, draft(subject, "policies.manage"))
    assert grant.status is GrantStatus.PENDING_APPROVAL
    # Same human cannot approve own request.
    with pytest.raises(PermissionDenied):
        await m.approve_grant(requester, ORG, grant.grant_id)
    # Different human can.
    approver = manager_actor()
    approved = await m.approve_grant(approver, ORG, grant.grant_id)
    assert approved.status is GrantStatus.ACTIVE
    assert (await m.check(ORG, subject, "policies.manage")).permitted


async def test_privileged_grant_requires_second_human():
    m = PermissionManager()
    requester, approver = manager_actor(), manager_actor()
    grant = await m.request_grant(requester, draft(uuid4(), "agents.manage"))
    # Service actor cannot approve privileged grants.
    service = Actor(principal_kind="service",
                    scopes=frozenset({"permissions.approve"}))
    with pytest.raises(PermissionDenied):
        await m.approve_grant(service, ORG, grant.grant_id)
    await m.approve_grant(approver, ORG, grant.grant_id)


async def test_standard_grant_needs_no_second_approval():
    m = PermissionManager()
    actor = manager_actor(scopes=frozenset({"permissions.manage"}))
    grant = await granted(m, actor, uuid4(), "research.read")
    assert grant.status is GrantStatus.ACTIVE


async def test_session_bound_grant():
    m = PermissionManager()
    actor, subject, session = manager_actor(), uuid4(), uuid4()
    await m.request_grant(actor, draft(subject, "resources.read",
                                     session_bound=True),
                          bound_session_id=session)
    assert (await m.check(ORG, subject, "resources.read",
                          session_id=session)).permitted
    assert not (await m.check(ORG, subject, "resources.read",
                              session_id=uuid4())).permitted
    assert not (await m.check(ORG, subject, "resources.read")).permitted


async def test_cross_tenant_isolation():
    m = PermissionManager()
    actor_a = manager_actor(org=ORG)
    subject = uuid4()
    grant = await granted(m, actor_a, subject)
    # Org B sees nothing.
    assert not (await m.check(ORG_B, subject, "resources.read")).permitted
    # Org B cannot even resolve the grant id (org-scoped store).
    actor_b = manager_actor(org=ORG_B)
    with pytest.raises(GrantNotFound):
        await m.revoke_grant(actor_b, ORG_B, grant.grant_id)


async def test_missing_scopes_denied():
    m = PermissionManager()
    weak = Actor(principal_kind="human", scopes=frozenset())
    with pytest.raises(PermissionDenied):
        await m.request_grant(weak, draft(uuid4()))


async def test_events_and_history():
    sink = Sink()
    m = PermissionManager(sink=sink)
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject, "tools.invoke")
    await m.add_restriction(actor, ORG, subject, "tools.invoke", reason="hold")
    await m.revoke_grant(actor, ORG, grant.grant_id, reason="done")
    history = await m.history(ORG, subject)
    kinds = [e.kind for e in history]
    assert PermissionEventKind.GRANT_REQUESTED in kinds
    assert PermissionEventKind.RESTRICTION_ADDED in kinds
    assert PermissionEventKind.GRANT_REVOKED in kinds
    assert len(sink.events) == len(history)
    # No permission payloads beyond names/refs in events.
    for e in history:
        assert e.organization_id == ORG


async def test_decision_explainability():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject, "resources.read")
    decision = await m.check(ORG, subject, "resources.read")
    assert decision.grant_ids == (grant.grant_id,)
    assert decision.reason == "grant"
    denied = await m.check(ORG, subject, "resources.write")
    assert denied.reason in ("no_grants", "no_live_grant")


# -- continuous verification ---------------------------------------------------

class FakeSessionVerifier:
    def __init__(self, valid=True):
        self.valid = valid
        self.calls = 0

    async def session_valid(self, org, sid):
        self.calls += 1
        return self.valid


class FakeStateVerifier:
    def __init__(self, state="active"):
        self.state = state

    async def subject_state(self, org, ref):
        return self.state


async def test_continuous_verifier_session_and_state():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    await granted(m, actor, subject)
    session = uuid4()

    good = FakeSessionVerifier(True)
    cv = ContinuousVerifier(m.controller, session_verifier=good,
                            state_verifier=FakeStateVerifier("active"),
                            require_active_state=True)
    result = await cv.verify(ORG, subject, "resources.read", session_id=session)
    assert result.permitted and result.session_checked and result.state_checked

    bad_session = FakeSessionVerifier(False)
    cv2 = ContinuousVerifier(m.controller, session_verifier=bad_session)
    result = await cv2.verify(ORG, subject, "resources.read", session_id=session)
    assert not result.permitted and result.reason == "session_invalid"

    suspended = FakeStateVerifier("suspended")
    cv3 = ContinuousVerifier(m.controller, state_verifier=suspended,
                             require_active_state=True)
    result = await cv3.verify(ORG, subject, "resources.read")
    assert not result.permitted and result.reason == "subject_state_rejected"


async def test_continuous_verifier_fails_closed_on_checker_error():
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    await granted(m, actor, subject)

    class Boom:
        async def session_valid(self, org, sid):
            raise RuntimeError("down")

    cv = ContinuousVerifier(m.controller, session_verifier=Boom())
    result = await cv.verify(ORG, subject, "resources.read", session_id=uuid4())
    assert not result.permitted


async def test_revocation_visible_without_cache_wait():
    """Revoked grants must not remain valid through cache entries."""
    m = PermissionManager()
    actor, subject = manager_actor(), uuid4()
    grant = await granted(m, actor, subject)
    cv = ContinuousVerifier(m.controller, bypass_cache=True)
    assert (await cv.verify(ORG, subject, "resources.read")).permitted
    await m.revoke_grant(actor, ORG, grant.grant_id)
    assert not (await cv.verify(ORG, subject, "resources.read")).permitted


async def test_session_manager_verifier_adapter(registry, human):
    from security.identity.authentication import PrincipalKind, VerifiedPrincipal
    from security.identity.session_manager import SessionManager
    agent = await register_active_agent(registry, human)
    sm = SessionManager()
    principal = VerifiedPrincipal(
        subject_ref=agent.agent_ref, organization_id=ORG,
        agent_ref=agent.agent_ref, principal_kind=PrincipalKind.AGENT,
        credential_ref="k1")
    _token, record = await sm.open(principal)
    verifier = SessionManagerVerifier(sm)
    assert await verifier.session_valid(ORG, record.session_id)
    await sm.revoke_by_id(ORG, record.session_id)
    assert not await verifier.session_valid(ORG, record.session_id)


async def test_registry_state_verifier(registry, human):
    agent = await register_active_agent(registry, human)
    verifier = RegistryStateVerifier(registry)
    assert await verifier.subject_state(ORG, agent.agent_ref) == "active"
    await registry.suspend(human, agent.agent_ref, reason="hold")
    assert await verifier.subject_state(ORG, agent.agent_ref) == "suspended"
    assert await verifier.subject_state(ORG, uuid4()) is None
