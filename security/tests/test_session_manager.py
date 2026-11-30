"""Session management: issuance, expiry, revocation, continuous verification,
credential/session binding, event publication, no token material at rest."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from security.identity.agent_registry import IdentityEventKind
from security.identity.authentication import PrincipalKind, VerifiedPrincipal
from security.identity.session_manager import (
    MAX_SESSION_TTL,
    SessionExpired,
    SessionManager,
    SessionNotFound,
    SessionRevoked,
)
from security.tests.conftest import ORG, register_active_agent


class CollectSink:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)


def make_principal(agent=None, **kw):
    return VerifiedPrincipal(
        subject_ref=kw.pop("subject_ref", agent.agent_ref if agent else uuid4()),
        organization_id=kw.pop("organization_id", agent.organization_id if agent else ORG),
        agent_ref=kw.pop("agent_ref", agent.agent_ref if agent else None),
        principal_kind=kw.pop("principal_kind", PrincipalKind.AGENT),
        credential_ref=kw.pop("credential_ref", "k1"), **kw)


async def test_open_validate_roundtrip(registry, human):
    agent = await register_active_agent(registry, human)
    sink = CollectSink()
    manager = SessionManager(sink=sink)
    token, record = await manager.open(make_principal(agent))
    assert record.state.value == "active"
    ctx = await manager.validate(token)
    assert ctx.session_id == record.session_id
    assert ctx.principal.agent_ref == agent.agent_ref
    assert ctx.principal.session_id == record.session_id
    kinds = [e.kind for e in sink.events]
    assert IdentityEventKind.SESSION_OPENED in kinds


async def test_unknown_token_rejected():
    manager = SessionManager()
    with pytest.raises(SessionNotFound):
        await manager.validate("no-such-token")


async def test_expiration(registry, human):
    agent = await register_active_agent(registry, human)
    manager = SessionManager(default_ttl=timedelta(seconds=30))
    token, _ = await manager.open(make_principal(agent), ttl=timedelta(seconds=30))
    # Force expiry by rewriting the record's expires_at.
    records = await manager.store.list_for_agent(ORG, agent.agent_ref)
    record = records[0]
    expired = record.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
    await manager.store.update(expired)
    with pytest.raises(SessionExpired):
        await manager.validate(token)
    stored = await manager.store.get_by_id(ORG, record.session_id)
    assert stored.state.value == "expired"


async def test_revocation(registry, human):
    agent = await register_active_agent(registry, human)
    sink = CollectSink()
    manager = SessionManager(sink=sink)
    token, _ = await manager.open(make_principal(agent))
    await manager.revoke(token, reason="manual")
    with pytest.raises(SessionRevoked):
        await manager.validate(token)
    kinds = [e.kind for e in sink.events]
    assert IdentityEventKind.SESSION_REVOKED in kinds


async def test_revoke_agent_sessions(registry, human):
    agent = await register_active_agent(registry, human)
    other = await register_active_agent(registry, human, name="other")
    manager = SessionManager()
    t1, _ = await manager.open(make_principal(agent))
    t2, _ = await manager.open(make_principal(agent))
    t3, _ = await manager.open(make_principal(other))
    count = await manager.revoke_agent_sessions(ORG, agent.agent_ref, reason="suspended")
    assert count == 2
    with pytest.raises(SessionRevoked):
        await manager.validate(t1)
    with pytest.raises(SessionRevoked):
        await manager.validate(t2)
    await manager.validate(t3)  # other agent unaffected


async def test_revoke_credential_sessions(registry, human):
    agent = await register_active_agent(registry, human)
    manager = SessionManager()
    t1, _ = await manager.open(make_principal(agent, credential_ref="k-old"))
    t2, _ = await manager.open(make_principal(agent, credential_ref="k-new"))
    count = await manager.revoke_credential_sessions("k-old", reason="rotated")
    assert count == 1
    with pytest.raises(SessionRevoked):
        await manager.validate(t1)
    await manager.validate(t2)


async def test_state_checker_continuous_verification(registry, human):
    agent = await register_active_agent(registry, human)
    calls = {"n": 0}

    async def checker(record):
        calls["n"] += 1
        # Simulate agent suspension: fail once.
        return calls["n"] < 2

    manager = SessionManager(state_checker=checker)
    token, _ = await manager.open(make_principal(agent))
    await manager.validate(token)          # first check passes
    with pytest.raises(SessionRevoked):    # second check fails -> revoked
        await manager.validate(token)
    # Now permanently revoked.
    with pytest.raises(SessionRevoked):
        await manager.validate(token)


async def test_ttl_clamped(registry, human):
    agent = await register_active_agent(registry, human)
    manager = SessionManager()
    _, record = await manager.open(make_principal(agent), ttl=timedelta(hours=1))
    assert record.expires_at - record.created_at == MAX_SESSION_TTL


async def test_no_token_material_stored(registry, human):
    agent = await register_active_agent(registry, human)
    manager = SessionManager()
    token, record = await manager.open(make_principal(agent))
    store = manager.store
    # The raw token must not appear as a store key; only its sha256 fingerprint.
    assert token not in store._by_token
    assert len(store._by_token) == 1
    fp = next(iter(store._by_token))
    assert len(fp) == 64 and all(c in "0123456789abcdef" for c in fp)
    assert record.session_id is not None


async def test_cross_org_session_isolation(registry, human):
    agent = await register_active_agent(registry, human)
    from security.tests.conftest import ORG_B, Actor
    other_agent = await register_active_agent(registry, Actor(organization_id=ORG_B),
                                            org=ORG_B, name="tenant-b")
    manager = SessionManager()
    t1, r1 = await manager.open(make_principal(agent))
    t2, r2 = await manager.open(make_principal(other_agent))
    assert r1.organization_id != r2.organization_id
    # Revoking org A's agent sessions leaves org B intact.
    await manager.revoke_agent_sessions(agent.organization_id, agent.agent_ref)
    await manager.validate(t2)
    with pytest.raises(SessionRevoked):
        await manager.validate(t1)
