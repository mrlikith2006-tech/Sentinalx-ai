"""Phase 2 session QA: issuance, validation, expiry, revocation, continuous checks.

Covers session initialization, expiration, revocation, per-agent/per-credential
revocation sweeps, the continuous-verification state checker, and the
fingerprint-only storage invariant (raw tokens are never persisted).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import ORG, ORG_B, Actor, register_active_agent

from security.identity.authentication import (
    PrincipalKind,
    VerifiedPrincipal,
)
from security.identity.session_manager import (
    DEFAULT_SESSION_TTL,
    MAX_SESSION_TTL,
    MIN_SESSION_TTL,
    SessionExpired,
    SessionManager,
    SessionNotFound,
    SessionRevoked,
    SessionState,
)
from security.zero_trust.access_control import (
    AccessController,
    GrantDraft,
    InMemoryPermissionStore,
)
from security.zero_trust.continuous_verification import (
    ContinuousVerifier,
    RegistryStateVerifier,
    SessionManagerVerifier,
)
from security.zero_trust.permission_manager import PermissionManager

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


def _principal(agent=None, *, org=ORG, kind=PrincipalKind.AGENT,
               credential_ref="qa-k1") -> VerifiedPrincipal:
    return VerifiedPrincipal(
        subject_ref=(agent.agent_ref if agent else uuid4()),
        organization_id=org,
        agent_ref=(agent.agent_ref if agent and kind is PrincipalKind.AGENT else None),
        principal_kind=kind, credential_ref=credential_ref)


class TestSessionLifecycle:
    async def test_open_and_validate_roundtrip(self):
        mgr = SessionManager()
        principal = _principal()
        token, record = await mgr.open(principal)
        assert token and record.state is SessionState.ACTIVE
        ctx = await mgr.validate(token)
        assert ctx.session_id == record.session_id
        assert ctx.principal.organization_id == ORG
        assert ctx.principal.session_id == record.session_id

    async def test_raw_token_never_stored(self):
        mgr = SessionManager()
        token, record = await mgr.open(_principal())
        # The store is keyed by SHA-256 fingerprint; the raw token must not
        # appear as a key anywhere.
        assert token not in mgr.store._by_token
        assert record.session_id in {
            r.session_id for r in mgr.store._by_token.values()}

    async def test_ttl_is_clamped_to_bounds(self):
        mgr = SessionManager()
        for ttl, expected in (
            (timedelta(seconds=1), MIN_SESSION_TTL),
            (timedelta(hours=1), MAX_SESSION_TTL),
            (DEFAULT_SESSION_TTL, DEFAULT_SESSION_TTL),
        ):
            _, record = await mgr.open(_principal(), ttl=ttl)
            assert record.expires_at - record.created_at == expected

    async def test_default_ttl_bounds_enforced(self):
        with pytest.raises(ValueError):
            SessionManager(default_ttl=timedelta(seconds=1))
        with pytest.raises(ValueError):
            SessionManager(default_ttl=timedelta(hours=2))

    async def test_unknown_token_fails_closed(self):
        mgr = SessionManager()
        with pytest.raises(SessionNotFound):
            await mgr.validate("definitely-not-a-session")

    async def test_revoked_session_denied(self):
        mgr = SessionManager()
        token, record = await mgr.open(_principal())
        await mgr.revoke(token, reason="qa")
        with pytest.raises(SessionRevoked):
            await mgr.validate(token)
        stored = await mgr.get(ORG, record.session_id)
        assert stored.state is SessionState.REVOKED
        assert stored.revoke_reason == "qa"

    async def test_revoke_by_id_and_repeat_is_idempotent(self):
        mgr = SessionManager()
        _, record = await mgr.open(_principal())
        updated = await mgr.revoke_by_id(ORG, record.session_id, reason="qa")
        assert updated.state is SessionState.REVOKED
        again = await mgr.revoke_by_id(ORG, record.session_id)
        assert again.state is SessionState.REVOKED  # no error on repeat

    async def test_expired_session_denied_and_marked(self):
        mgr = SessionManager(default_ttl=MIN_SESSION_TTL)
        token, record = await mgr.open(_principal())
        # Force expiry by rewinding expires_at in the store.
        expired_record = record.model_copy(
            update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
        await mgr.store.update(expired_record)
        with pytest.raises(SessionExpired):
            await mgr.validate(token)
        stored = await mgr.get(ORG, record.session_id)
        assert stored.state is SessionState.EXPIRED

    async def test_revoke_agent_sessions_sweep(self, registry, human):
        mgr = SessionManager()
        agent = await register_active_agent(registry, human)
        p = _principal(agent)
        await mgr.open(p)
        await mgr.open(p)
        count = await mgr.revoke_agent_sessions(ORG, agent.agent_ref,
                                                reason="agent_suspended")
        assert count == 2
        for rec in await mgr.store.list_for_agent(ORG, agent.agent_ref):
            assert rec.state is SessionState.REVOKED

    async def test_revoke_credential_sessions_sweep(self):
        mgr = SessionManager()
        p = _principal(credential_ref="shared-cred")
        await mgr.open(p)
        await mgr.open(_principal(credential_ref="other-cred"))
        count = await mgr.revoke_credential_sessions("shared-cred")
        assert count == 1

    async def test_touch_updates_last_seen(self):
        mgr = SessionManager()
        token, record = await mgr.open(_principal())
        ctx = await mgr.validate(token, touch=True)
        stored = await mgr.get(ORG, record.session_id)
        assert stored.last_seen_at >= record.last_seen_at
        assert ctx.session_id == record.session_id

    async def test_state_checker_revokes_on_failure(self):
        calls = []

        async def checker(record):
            calls.append(record.session_id)
            return False

        mgr = SessionManager(state_checker=checker)
        token, _ = await mgr.open(_principal())
        with pytest.raises(SessionRevoked):
            await mgr.validate(token)
        assert calls  # checker actually ran

    async def test_state_checker_exception_fails_closed(self):
        async def checker(record):
            raise RuntimeError("registry down")

        mgr = SessionManager(state_checker=checker)
        token, _ = await mgr.open(_principal())
        # Checker exceptions propagate? Verify actual behavior: the code
        # awaits the checker without catching, so the exception surfaces.
        with pytest.raises(RuntimeError):
            await mgr.validate(token)

    async def test_cross_org_session_lookup_isolated(self):
        mgr = SessionManager()
        token, record = await mgr.open(_principal(org=ORG))
        # get_by_id is org-scoped: another org cannot see the record.
        assert await mgr.get(ORG, record.session_id) is not None
        assert await mgr.get(ORG_B, record.session_id) is None
        # But the token itself still validates (token is the credential).
        ctx = await mgr.validate(token)
        assert ctx.principal.organization_id == ORG


# ---------------------------------------------------------------------------
# Continuous verification over sessions + registry state
# ---------------------------------------------------------------------------

class TestContinuousVerification:
    async def _setup_grant(self, pm: PermissionManager, subject, org=ORG):
        await pm.request_grant(
            Actor(subject_ref=uuid4(), organization_id=org,
                  principal_kind="human",
                  scopes=frozenset({"permissions.manage"})),
            GrantDraft(subject_ref=subject, permission="resources.read"))

    async def test_valid_session_and_state_permits(self, registry, human):
        agent = await register_active_agent(registry, human)
        pm = PermissionManager()
        await self._setup_grant(pm, agent.agent_ref)
        verifier = ContinuousVerifier(
            pm.controller,
            session_verifier=SessionManagerVerifier(SessionManager()),
            state_verifier=RegistryStateVerifier(registry),
            require_active_state=True)
        result = await verifier.verify(ORG, agent.agent_ref, "resources.read")
        assert result.permitted
        assert result.session_checked is False  # no session_id passed
        assert result.state_checked is True

    async def test_revoked_session_denies_despite_grant(self, registry, human):
        agent = await register_active_agent(registry, human)
        pm = PermissionManager()
        await self._setup_grant(pm, agent.agent_ref)
        sm = SessionManager()
        token, record = await sm.open(_principal(agent))
        await sm.revoke(token, reason="qa")
        verifier = ContinuousVerifier(
            pm.controller,
            session_verifier=SessionManagerVerifier(sm),
            require_active_state=True)
        result = await verifier.verify(
            ORG, agent.agent_ref, "resources.read", session_id=record.session_id)
        assert not result.permitted
        assert result.reason == "session_invalid"

    async def test_suspended_agent_denied_when_state_required(self,
                                                              registry, human):
        agent = await register_active_agent(registry, human)
        pm = PermissionManager()
        await self._setup_grant(pm, agent.agent_ref)
        await registry.suspend(human, agent.agent_ref, reason="qa")
        verifier = ContinuousVerifier(
            pm.controller, state_verifier=RegistryStateVerifier(registry),
            require_active_state=True)
        result = await verifier.verify(ORG, agent.agent_ref, "resources.read")
        assert not result.permitted
        assert result.reason == "subject_state_rejected"

    async def test_inactive_state_allowed_when_not_required(self, registry,
                                                             human):
        agent = await register_active_agent(registry, human)
        pm = PermissionManager()
        await self._setup_grant(pm, agent.agent_ref)
        await registry.suspend(human, agent.agent_ref, reason="qa")
        verifier = ContinuousVerifier(
            pm.controller, state_verifier=RegistryStateVerifier(registry),
            require_active_state=False)
        result = await verifier.verify(ORG, agent.agent_ref, "resources.read")
        assert result.permitted  # state checked but not enforced

    async def test_session_verifier_exception_fails_closed(self):
        class Exploding:
            async def session_valid(self, org, sid):
                raise RuntimeError("down")

        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        await store.put_grant(_grant(subject, "resources.read"))
        verifier = ContinuousVerifier(
            controller, session_verifier=Exploding())
        result = await verifier.verify(ORG, subject, "resources.read",
                                       session_id=uuid4())
        assert not result.permitted
        assert result.reason == "session_invalid"

    async def test_state_verifier_exception_fails_closed_when_required(self):
        class Exploding:
            async def subject_state(self, org, ref):
                raise RuntimeError("down")

        store = InMemoryPermissionStore()
        controller = AccessController(store)
        subject = uuid4()
        await store.put_grant(_grant(subject, "resources.read"))
        verifier = ContinuousVerifier(
            controller, state_verifier=Exploding(),
            require_active_state=True)
        result = await verifier.verify(ORG, subject, "resources.read")
        assert not result.permitted
        assert result.reason == "subject_state_rejected"

    async def test_revocation_visible_without_cache(self, registry, human):
        """bypass_cache=True re-reads grants: revocation takes effect next call."""
        agent = await register_active_agent(registry, human)
        pm = PermissionManager()
        actor = Actor(subject_ref=uuid4(), organization_id=ORG,
                      principal_kind="human",
                      scopes=frozenset({"permissions.manage"}))
        grant = await pm.request_grant(
            actor, GrantDraft(subject_ref=agent.agent_ref,
                              permission="resources.read"))
        verifier = ContinuousVerifier(pm.controller, bypass_cache=True)
        ok = await verifier.verify(ORG, agent.agent_ref, "resources.read")
        assert ok.permitted
        await pm.revoke_grant(actor, ORG, grant.grant_id, reason="qa")
        denied = await verifier.verify(ORG, agent.agent_ref, "resources.read")
        assert not denied.permitted


def _grant(subject, permission, **kw):
    from datetime import UTC, datetime

    from security.zero_trust.access_control import GrantStatus, PermissionGrant
    return PermissionGrant(
        grant_id=uuid4(), organization_id=ORG, subject_ref=subject,
        permission=permission, status=GrantStatus.ACTIVE,
        granted_by=uuid4(), approved_by=uuid4(),
        created_at=datetime.now(UTC), **kw)
