"""Phase 2 dynamic permission QA: grant lifecycle, privileged approvals,
restrictions, inheritance, expiry, revocation and cache invalidation.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import ORG, ORG_B, Actor

from security.zero_trust.access_control import (
    MAX_GRANT_LIFETIME,
    AccessController,
    GrantDraft,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
)
from security.zero_trust.permission_manager import (
    GrantNotFound,
    InvalidGrant,
    PermissionDenied,
    PermissionManager,
)

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


def _manager_actor(org=ORG, kind="human", scopes=None, subject=None):
    return Actor(subject_ref=subject or uuid4(), organization_id=org,
                 principal_kind=kind,
                 scopes=scopes if scopes is not None else
                 frozenset({"permissions.manage", "permissions.approve"}))


def _draft(subject, permission="resources.read", **kw):
    return GrantDraft(subject_ref=subject, permission=permission, **kw)


# ---------------------------------------------------------------------------
# Request / approve / revoke
# ---------------------------------------------------------------------------

class TestGrantLifecycle:
    async def test_standard_grant_activates_immediately(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        grant = await pm.request_grant(actor, _draft(subject))
        assert grant.status is GrantStatus.ACTIVE
        assert grant.approved_by == actor.subject_ref
        decision = await pm.check(ORG, subject, "resources.read")
        assert decision.permitted

    async def test_unknown_permission_rejected(self):
        pm = PermissionManager()
        with pytest.raises(InvalidGrant):
            await pm.request_grant(_manager_actor(),
                                   _draft(uuid4(), "admin.everything"))

    async def test_agent_cannot_manage_grants(self):
        pm = PermissionManager()
        agent = _manager_actor(kind="agent",
                               scopes=frozenset({"permissions.manage",
                                                 "permissions.approve"}))
        with pytest.raises(PermissionDenied):
            await pm.request_grant(agent, _draft(uuid4()))
        with pytest.raises(PermissionDenied):
            await pm.approve_grant(agent, ORG, uuid4())
        with pytest.raises(PermissionDenied):
            await pm.revoke_grant(agent, ORG, uuid4())
        with pytest.raises(PermissionDenied):
            await pm.add_restriction(agent, ORG, uuid4(), "resources.read")

    async def test_human_without_manage_scope_denied(self):
        pm = PermissionManager()
        nobody = _manager_actor(scopes=frozenset({"agents.read"}))
        with pytest.raises(PermissionDenied):
            await pm.request_grant(nobody, _draft(uuid4()))

    async def test_service_can_request_with_scope(self):
        pm = PermissionManager()
        svc = _manager_actor(kind="service",
                             scopes=frozenset({"permissions.request"}))
        grant = await pm.request_grant(svc, _draft(uuid4()))
        assert grant.status is GrantStatus.ACTIVE

    async def test_service_cannot_approve(self):
        pm = PermissionManager()
        svc = _manager_actor(kind="service",
                             scopes=frozenset({"permissions.request",
                                               "permissions.approve"}))
        grant = await pm.request_grant(svc, _draft(uuid4(),
                                                "permissions.manage"))
        assert grant.status is GrantStatus.PENDING_APPROVAL
        with pytest.raises(PermissionDenied):
            await pm.approve_grant(svc, ORG, grant.grant_id)

    @pytest.mark.parametrize("perm", [
        "permissions.manage", "policies.manage", "agents.manage"])
    async def test_privileged_permissions_require_second_human(self, perm):
        pm = PermissionManager()
        requester = _manager_actor()
        approver = _manager_actor()
        subject = uuid4()
        grant = await pm.request_grant(requester, _draft(subject, perm))
        assert grant.status is GrantStatus.PENDING_APPROVAL
        # Pending grant does not authorize.
        decision = await pm.check(ORG, subject, perm)
        assert not decision.permitted
        # Approver (different human) activates it.
        approved = await pm.approve_grant(approver, ORG, grant.grant_id)
        assert approved.status is GrantStatus.ACTIVE
        assert approved.approved_by == approver.subject_ref
        assert (await pm.check(ORG, subject, perm)).permitted

    async def test_self_approval_of_privileged_grant_forbidden(self):
        pm = PermissionManager()
        dual = _manager_actor(scopes=frozenset({"permissions.manage",
                                                "permissions.approve"}))
        grant = await pm.request_grant(dual, _draft(uuid4(),
                                                 "policies.manage"))
        with pytest.raises(PermissionDenied) as exc:
            await pm.approve_grant(dual, ORG, grant.grant_id)
        assert "self_approval" in str(exc.value)

    async def test_reject_marks_revoked(self):
        pm = PermissionManager()
        requester = _manager_actor()
        approver = _manager_actor()
        grant = await pm.request_grant(requester,
                                       _draft(uuid4(), "agents.manage"))
        rejected = await pm.approve_grant(approver, ORG, grant.grant_id,
                                          approve=False)
        assert rejected.status is GrantStatus.REVOKED
        assert rejected.revoke_reason == "rejected_at_approval"

    async def test_approve_non_pending_conflicts(self):
        pm = PermissionManager()
        requester = _manager_actor()
        approver = _manager_actor()
        grant = await pm.request_grant(requester, _draft(uuid4()))
        # Already ACTIVE -> cannot approve again.
        with pytest.raises(InvalidGrant):
            await pm.approve_grant(approver, ORG, grant.grant_id)

    async def test_unknown_grant_not_found(self):
        pm = PermissionManager()
        with pytest.raises(GrantNotFound):
            await pm.approve_grant(_manager_actor(), ORG, uuid4())
        with pytest.raises(GrantNotFound):
            await pm.revoke_grant(_manager_actor(), ORG, uuid4())

    async def test_cross_tenant_management_denied(self):
        pm = PermissionManager()
        # Actor in ORG_B cannot touch ORG grants.
        foreign = _manager_actor(org=ORG_B)
        grant = await pm.request_grant(_manager_actor(),
                                       _draft(uuid4(), "agents.manage"))
        with pytest.raises(PermissionDenied):
            await pm.approve_grant(foreign, ORG, grant.grant_id)
        with pytest.raises(PermissionDenied):
            await pm.revoke_grant(foreign, ORG, grant.grant_id)

    async def test_grant_expiry_enforced_at_check(self):
        pm = PermissionManager()
        subject = uuid4()
        await pm.request_grant(
            _manager_actor(),
            _draft(subject, expires_at=datetime.now(UTC) + timedelta(hours=1)))
        assert (await pm.check(ORG, subject, "resources.read")).permitted
        # Sweep forward: expire_due marks it; check must then deny.
        expired = await pm.expire_due(
            now=datetime.now(UTC) + timedelta(hours=2))
        assert len(expired) == 1
        assert expired[0].status is GrantStatus.EXPIRED
        assert not (await pm.check(ORG, subject, "resources.read")).permitted

    async def test_grant_lifetime_bounded(self):
        pm = PermissionManager()
        with pytest.raises(InvalidGrant):
            await pm.request_grant(
                _manager_actor(),
                _draft(uuid4(), expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        with pytest.raises(InvalidGrant):
            await pm.request_grant(
                _manager_actor(),
                _draft(uuid4(), expires_at=datetime.now(UTC) + MAX_GRANT_LIFETIME
                       + timedelta(days=1)))

    async def test_session_bound_grant_requires_session(self):
        pm = PermissionManager()
        subject = uuid4()
        sid = uuid4()
        grant = await pm.request_grant(
            _manager_actor(),
            _draft(subject, session_bound=True), bound_session_id=sid)
        assert grant.session_bound
        # Wrong/no session -> deny; bound session -> allow.
        assert not (await pm.check(ORG, subject, "resources.read")).permitted
        assert not (await pm.check(ORG, subject, "resources.read",
                                   session_id=uuid4())).permitted
        assert (await pm.check(ORG, subject, "resources.read",
                               session_id=sid)).permitted

    async def test_revoke_grant_denies_immediately_and_events(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        grant = await pm.request_grant(actor, _draft(subject))
        await pm.check(ORG, subject, "resources.read")  # warm the cache
        revoked = await pm.revoke_grant(actor, ORG, grant.grant_id,
                                        reason="qa")
        assert revoked.status is GrantStatus.REVOKED
        decision = await pm.check(ORG, subject, "resources.read")
        assert not decision.permitted
        kinds = [e.kind.value for e in await pm.history(ORG, subject)]
        assert "permission.grant_requested" in kinds
        assert "permission.grant_revoked" in kinds

    async def test_double_revoke_rejected(self):
        pm = PermissionManager()
        actor = _manager_actor()
        grant = await pm.request_grant(actor, _draft(uuid4()))
        await pm.revoke_grant(actor, ORG, grant.grant_id)
        with pytest.raises(InvalidGrant):
            await pm.revoke_grant(actor, ORG, grant.grant_id)


# ---------------------------------------------------------------------------
# Restrictions, inheritance, scoping
# ---------------------------------------------------------------------------

class TestRestrictionsAndInheritance:
    async def test_restriction_overrides_grant(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        await pm.request_grant(actor, _draft(subject))
        await pm.add_restriction(actor, ORG, subject, "resources.read")
        decision = await pm.check(ORG, subject, "resources.read")
        assert not decision.permitted
        assert decision.reason == "explicit_restriction"

    async def test_scoped_restriction_only_blocks_matching(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        await pm.request_grant(actor, _draft(
            subject, resource_type="doc", resource_id="*"))
        await pm.add_restriction(actor, ORG, subject, "resources.read",
                                 resource_id="secret-1")
        # secret-1 blocked, public-1 allowed.
        assert not (await pm.check(ORG, subject, "resources.read",
                                   resource_type="doc",
                                   resource_id="secret-1")).permitted
        assert (await pm.check(ORG, subject, "resources.read",
                               resource_type="doc",
                               resource_id="public-1")).permitted

    async def test_lift_restriction_restores_access(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        await pm.request_grant(actor, _draft(subject))
        restriction = await pm.add_restriction(
            actor, ORG, subject, "resources.read")
        assert not (await pm.check(ORG, subject, "resources.read")).permitted
        await pm.lift_restriction(actor, ORG, restriction.restriction_id)
        assert (await pm.check(ORG, subject, "resources.read")).permitted

    async def test_inheritance_grants_parent_permissions(self):
        pm = PermissionManager()
        actor = _manager_actor()
        parent, child = uuid4(), uuid4()
        await pm.request_grant(actor, _draft(parent))
        await pm.add_inheritance(actor, ORG, child, parent)
        decision = await pm.check(ORG, child, "resources.read",
                                  use_cache=False)
        assert decision.permitted
        assert parent in decision.inheritance_path

    async def test_self_inheritance_rejected(self):
        pm = PermissionManager()
        subject = uuid4()
        with pytest.raises(InvalidGrant):
            await pm.add_inheritance(_manager_actor(), ORG, subject, subject)

    async def test_inheritance_cycle_rejected(self):
        pm = PermissionManager()
        actor = _manager_actor()
        a, b = uuid4(), uuid4()
        await pm.add_inheritance(actor, ORG, a, b)   # a inherits b
        with pytest.raises(InvalidGrant):
            await pm.add_inheritance(actor, ORG, b, a)  # would cycle

    async def test_inheritance_depth_bounded(self):
        pm = PermissionManager()
        actor = _manager_actor()
        # Chain deeper than the traversal bound must terminate and deny.
        # NOTE: _inheritance_chain caps at MAX_INHERITANCE_DEPTH * 4 = 32
        # ancestors (the exported constant is 8 — see evidence doc).
        nodes = [uuid4() for _ in range(40)]
        for i in range(len(nodes) - 1):
            await pm.add_inheritance(actor, ORG, nodes[i], nodes[i + 1])
        await pm.request_grant(actor, _draft(nodes[-1]))
        decision = await pm.check(ORG, nodes[0], "resources.read",
                                  use_cache=False)
        assert not decision.permitted

    async def test_remove_inheritance_revokes_access(self):
        pm = PermissionManager()
        actor = _manager_actor()
        parent, child = uuid4(), uuid4()
        await pm.request_grant(actor, _draft(parent))
        await pm.add_inheritance(actor, ORG, child, parent)
        assert (await pm.check(ORG, child, "resources.read",
                               use_cache=False)).permitted
        await pm.remove_inheritance(actor, ORG, child, parent)
        assert not (await pm.check(ORG, child, "resources.read",
                                   use_cache=False)).permitted

    async def test_resource_and_action_scoped_grants(self):
        pm = PermissionManager()
        actor = _manager_actor()
        subject = uuid4()
        await pm.request_grant(actor, _draft(
            subject, resource_type="document", resource_id="public-*",
            action="read"))
        # Covered: doc + matching id + read action.
        assert (await pm.check(ORG, subject, "resources.read",
                               resource_type="document",
                               resource_id="public-a",
                               action="read")).permitted
        # Out of scope variations deny.
        for kwargs in (
            {"resource_type": "document", "resource_id": "secret-a",
             "action": "read"},
            {"resource_type": "document", "resource_id": "public-a",
             "action": "delete"},
            {"resource_type": "image", "resource_id": "public-a",
             "action": "read"},
        ):
            assert not (await pm.check(ORG, subject, "resources.read",
                                       **kwargs)).permitted

    async def test_unknown_subject_has_no_grants(self):
        pm = PermissionManager()
        decision = await pm.check(ORG, uuid4(), "resources.read")
        assert not decision.permitted
        assert decision.reason == "no_grants"


# ---------------------------------------------------------------------------
# Cache invalidation
# ---------------------------------------------------------------------------

class TestCacheInvalidation:
    async def test_revocation_invalidates_cached_allow(self):
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        grant = PermissionGrant(
            grant_id=uuid4(), organization_id=ORG, subject_ref=subject,
            permission="resources.read", status=GrantStatus.ACTIVE,
            granted_by=uuid4(), approved_by=uuid4(),
            created_at=datetime.now(UTC))
        await store.put_grant(grant)
        assert (await controller.check(ORG, subject, "resources.read")).permitted
        # Revoke via store mutation (version bump) -> cached entry unreachable.
        revoked = grant.model_copy(update={
            "status": GrantStatus.REVOKED,
            "revoked_at": datetime.now(UTC), "version": grant.version + 1})
        await store.put_grant(revoked)
        decision = await controller.check(ORG, subject, "resources.read")
        assert not decision.permitted
        assert not decision.cached

    async def test_explicit_invalidate_bumps_version(self):
        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        await store.put_grant(PermissionGrant(
            grant_id=uuid4(), organization_id=ORG, subject_ref=subject,
            permission="resources.read", status=GrantStatus.ACTIVE,
            granted_by=uuid4(), approved_by=uuid4(),
            created_at=datetime.now(UTC)))
        await controller.check(ORG, subject, "resources.read")
        v1 = await store.version_of(ORG, subject)
        await controller.invalidate(ORG, subject)
        assert await store.version_of(ORG, subject) == v1 + 1

    async def test_cache_ttl_expires_entries(self):
        store = InMemoryPermissionStore()
        controller = AccessController(store, cache_ttl=0.01)
        subject = uuid4()
        await store.put_grant(PermissionGrant(
            grant_id=uuid4(), organization_id=ORG, subject_ref=subject,
            permission="resources.read", status=GrantStatus.ACTIVE,
            granted_by=uuid4(), approved_by=uuid4(),
            created_at=datetime.now(UTC)))
        await controller.check(ORG, subject, "resources.read")
        second = await controller.check(ORG, subject, "resources.read")
        assert second.cached
        import asyncio
        await asyncio.sleep(0.02)
        third = await controller.check(ORG, subject, "resources.read")
        assert not third.cached

    async def test_expiring_grant_bounds_cache_validity(self):
        """A cached ALLOW must not outlive the earliest grant expiry."""
        store = InMemoryPermissionStore()
        controller = AccessController(store, cache_ttl=60.0)
        subject = uuid4()
        soon = datetime.now(UTC) + timedelta(milliseconds=50)
        await store.put_grant(PermissionGrant(
            grant_id=uuid4(), organization_id=ORG, subject_ref=subject,
            permission="resources.read", status=GrantStatus.ACTIVE,
            granted_by=uuid4(), approved_by=uuid4(),
            created_at=datetime.now(UTC), expires_at=soon))
        first = await controller.check(ORG, subject, "resources.read")
        assert first.permitted
        import asyncio
        await asyncio.sleep(0.08)
        # Grant now past expiry -> re-evaluated (valid_until passed) and denied.
        second = await controller.check(ORG, subject, "resources.read")
        assert not second.permitted


# ---------------------------------------------------------------------------
# Events / audit trail
# ---------------------------------------------------------------------------

class TestPermissionEvents:
    async def test_full_event_trail(self):
        pm = PermissionManager()
        actor = _manager_actor()
        approver = _manager_actor()
        subject = uuid4()
        grant = await pm.request_grant(actor, _draft(subject,
                                                   "permissions.manage"))
        await pm.approve_grant(approver, ORG, grant.grant_id)
        await pm.revoke_grant(actor, ORG, grant.grant_id, reason="qa")
        kinds = [e.kind.value for e in await pm.history(ORG, subject)]
        assert kinds == [
            "permission.grant_requested",
            "permission.grant_approved",
            "permission.grant_revoked",
        ]
        for event in await pm.history(ORG, subject):
            assert event.organization_id == ORG
            assert event.actor_ref is not None

    async def test_events_do_not_leak_other_orgs(self):
        pm = PermissionManager()
        subject = uuid4()
        await pm.request_grant(_manager_actor(), _draft(subject))
        assert await pm.history(ORG_B, subject) == []
