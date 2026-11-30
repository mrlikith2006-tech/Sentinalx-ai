"""Agent registry: lifecycle, isolation, ownership, capabilities, credentials,
history, events, human-controlled suspension."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from security.identity.agent_registry import (
    AgentDraft,
    AgentNotFound,
    AgentRegistry,
    AgentState,
    CredentialStatus,
    IdentityEventKind,
    InvalidDeclaration,
    PermissionDenied,
    StateConflict,
)
from security.tests.conftest import (
    ALL_SCOPES,
    ORG,
    ORG_B,
    Actor,
    register_active_agent,
)


async def test_register_starts_registered(registry, human):
    draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="bot-1")
    record = await registry.register(human, draft)
    assert record.state is AgentState.REGISTERED
    assert record.agent_ref is not None
    assert record.organization_id == ORG
    assert record.owner_ref == human.subject_ref
    assert record.owner_kind == "human"
    assert record.registered_by == human.subject_ref


async def test_full_lifecycle_transitions(registry, human):
    record = await registry.register(human, AgentDraft(
        organization_id=ORG, owner_ref=human.subject_ref,
        owner_kind="human", display_name="bot-2"))
    assert record.state is AgentState.REGISTERED

    active = await registry.activate(human, record.agent_ref)
    assert active.state is AgentState.ACTIVE and active.activated_at is not None

    suspended = await registry.suspend(human, record.agent_ref, reason="review")
    assert suspended.state is AgentState.SUSPENDED
    assert suspended.suspended_reason == "review"

    reinstated = await registry.reinstate(human, record.agent_ref)
    assert reinstated.state is AgentState.ACTIVE

    revoked = await registry.revoke(human, record.agent_ref, reason="done")
    assert revoked.state is AgentState.REVOKED and revoked.revoked_at is not None

    with pytest.raises(StateConflict):
        await registry.activate(human, record.agent_ref)


async def test_expired_state_via_not_after(registry, human):
    draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="short-lived",
                       not_after=datetime.now(UTC) + timedelta(milliseconds=50))
    record = await registry.register(human, draft)
    import asyncio
    await asyncio.sleep(0.06)
    expired = await registry.expire_due()
    assert [e.agent_ref for e in expired] == [record.agent_ref]
    stored = await registry.get(ORG, record.agent_ref)
    assert stored.state is AgentState.EXPIRED


async def test_org_isolation(registry, human):
    agent = await register_active_agent(registry, human)
    other_org_actor = Actor(organization_id=ORG_B)
    # Cross-org reads return nothing.
    assert await registry.get(ORG_B, agent.agent_ref) is None
    assert await registry.list(ORG_B) == []
    with pytest.raises(AgentNotFound):
        await registry.activate(other_org_actor, agent.agent_ref)
    assert await registry.history(ORG_B, agent.agent_ref) == []


async def test_registration_requires_scope_and_non_agent(registry, human, agent_actor, service_actor):
    draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="x")
    with pytest.raises(PermissionDenied):
        await registry.register(Actor(scopes=frozenset()), draft)
    with pytest.raises(PermissionDenied):
        await registry.register(agent_actor, draft)
    # Service principals may register agents.
    record = await registry.register(service_actor, AgentDraft(
        organization_id=ORG, owner_ref=service_actor.subject_ref,
        owner_kind="service", display_name="svc-agent"))
    assert record.state is AgentState.REGISTERED


async def test_cross_org_registration_denied(registry, human):
    draft = AgentDraft(organization_id=ORG_B, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="cross")
    with pytest.raises(PermissionDenied):
        await registry.register(human, draft)


async def test_capability_declarations(registry, human):
    draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="caps",
                       declared_capabilities=frozenset({"tools.read", "rag.query"}))
    record = await registry.register(human, draft)
    assert record.declared_capabilities == frozenset({"tools.read", "rag.query"})

    # Privileged namespaces cannot be self-declared.
    for bad in ("identity.admin", "policy.grant", "audit.write", "admin.root"):
        with pytest.raises(InvalidDeclaration):
            await registry.register(human, AgentDraft(
                organization_id=ORG, owner_ref=human.subject_ref,
                owner_kind="human", display_name="bad", 
                declared_capabilities=frozenset({bad})))
    with pytest.raises(InvalidDeclaration):
        await registry.register(human, AgentDraft(
            organization_id=ORG, owner_ref=human.subject_ref,
            owner_kind="human", display_name="bad2",
            declared_capabilities=frozenset({"NOT VALID!"})))

    # Only owner or lifecycle scope may change declarations.
    agent = await register_active_agent(registry, human)
    stranger = Actor(subject_ref=uuid4(), scopes=frozenset({"agents.read"}))
    with pytest.raises(PermissionDenied):
        await registry.declare_capabilities(stranger, agent.agent_ref, frozenset({"tools.write"}))
    updated = await registry.declare_capabilities(human, agent.agent_ref, frozenset({"tools.write"}))
    assert updated.declared_capabilities == frozenset({"tools.write"})


async def test_suspend_is_human_only(registry, human, service_actor):
    agent = await register_active_agent(registry, human)
    with pytest.raises(PermissionDenied):
        await registry.suspend(service_actor, agent.agent_ref, reason="nope")
    with pytest.raises(PermissionDenied):
        await registry.reinstate(service_actor, agent.agent_ref)
    await registry.suspend(human, agent.agent_ref, reason="human review")
    await registry.reinstate(human, agent.agent_ref)


async def test_suspend_requires_scope(registry, human):
    agent = await register_active_agent(registry, human)
    no_suspend = Actor(scopes=ALL_SCOPES - {"agents.suspend"})
    with pytest.raises(PermissionDenied):
        await registry.suspend(no_suspend, agent.agent_ref, reason="x")


async def test_credentials_bind_rotate_revoke(registry, human):
    agent = await register_active_agent(registry, human)
    b1 = await registry.bind_credential(human, agent.agent_ref, "kid-a", "sha256:" + "a" * 64)
    assert b1.status is CredentialStatus.ACTIVE

    # Duplicate binding rejected.
    with pytest.raises(InvalidDeclaration):
        await registry.bind_credential(human, agent.agent_ref, "kid-a", "sha256:" + "b" * 64)

    # Rotate: old enters RETIRED overlap, new ACTIVE.
    b2 = await registry.rotate_credential(human, agent.agent_ref, "kid-a", "kid-b", "sha256:" + "c" * 64)
    assert b2.credential_ref == "kid-b"
    old = await registry.credential_status(ORG, "kid-a")
    assert old.status is CredentialStatus.RETIRED
    assert old.rotated_to == "kid-b"
    assert old.overlap_until is not None

    # Revoke new credential.
    revoked = await registry.revoke_credential(human, agent.agent_ref, "kid-b")
    assert revoked.status is CredentialStatus.REVOKED


async def test_revoke_retires_credentials(registry, human):
    agent = await register_active_agent(registry, human)
    await registry.bind_credential(human, agent.agent_ref, "kid-x", "sha256:" + "d" * 64)
    await registry.revoke(human, agent.agent_ref)
    binding = await registry.credential_status(ORG, "kid-x")
    assert binding.status is CredentialStatus.REVOKED


async def test_history_and_events(registry, human):
    events = []

    class Sink:
        async def publish(self, event):
            events.append(event)

    reg = AgentRegistry(sink=Sink())
    agent = await register_active_agent(reg, human)
    await reg.suspend(human, agent.agent_ref, reason="check")
    await reg.reinstate(human, agent.agent_ref)

    history = await reg.history(ORG, agent.agent_ref)
    kinds = [e.kind for e in history]
    assert IdentityEventKind.REGISTERED in kinds
    assert IdentityEventKind.ACTIVATED in kinds
    assert IdentityEventKind.SUSPENDED in kinds
    assert IdentityEventKind.REINSTATED in kinds
    # Published events mirror stored history.
    assert len(events) == len(history)
    # Events carry org scoping and no credential material fields.
    for e in events:
        assert e.organization_id == ORG
        assert "credential" not in type(e).model_fields


async def test_deregister(registry, human):
    agent = await register_active_agent(registry, human)
    result = await registry.deregister(human, agent.agent_ref)
    assert result.state is AgentState.REVOKED
    kinds = [e.kind for e in await registry.history(ORG, agent.agent_ref)]
    assert IdentityEventKind.DEREGISTERED in kinds


async def test_version_conflict_detection(registry, human):
    agent = await register_active_agent(registry, human)
    # A sequential update succeeds.
    sequential = agent.model_copy(update={"version": agent.version + 1,
                                          "display_name": "seq"})
    await registry.store.put_agent(sequential)
    # A second writer holding the same base version is rejected.
    concurrent = agent.model_copy(update={"version": agent.version + 1,
                                          "display_name": "race"})
    with pytest.raises(StateConflict):
        await registry.store.put_agent(concurrent)
