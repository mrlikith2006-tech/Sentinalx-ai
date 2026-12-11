"""Phase 2 identity QA: agent registration, verification, lifecycle, credentials.

Covers: agent identity registration, identity verification (OIDC JWT +
registry binding), agent lifecycle transitions, credential binding /
rotation / revocation. Synthetic keys and agents only.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import (
    AGENT_SCOPES,
    ISSUER,
    ORG,
    ORG_B,
    SERVICE_AUDIENCE,
    Actor,
    mint_token,
    register_active_agent,
)

from security.identity.agent_registry import (
    AgentDraft,
    AgentNotFound,
    AgentState,
    CredentialStatus,
    IdentityEventKind,
    InvalidDeclaration,
    PermissionDenied,
    StateConflict,
)
from security.identity.authentication import (
    AgentStateRejected,
    AudienceMismatch,
    CredentialExpired,
    CredentialRevoked,
    ExpiredCredential,
    IssuerMismatch,
    MalformedCredential,
    MissingClaim,
    PrincipalKind,
    ServiceBinding,
    ServiceIdentityRejected,
    ServiceIdentityValidator,
    UnknownKey,
)

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

class TestRegistration:
    async def test_register_requires_scope(self, registry):
        actor = Actor(scopes=frozenset())
        draft = AgentDraft(organization_id=ORG, owner_ref=actor.subject_ref,
                           owner_kind="human", display_name="no-scope")
        with pytest.raises(PermissionDenied):
            await registry.register(actor, draft)

    async def test_agent_cannot_self_register(self, registry):
        actor = Actor(principal_kind="agent")
        draft = AgentDraft(organization_id=ORG, owner_ref=actor.subject_ref,
                           owner_kind="human", display_name="self-reg")
        with pytest.raises(PermissionDenied):
            await registry.register(actor, draft)

    async def test_cross_org_registration_denied(self, registry, human):
        draft = AgentDraft(organization_id=ORG_B, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="foreign")
        with pytest.raises(PermissionDenied):
            await registry.register(human, draft)

    @pytest.mark.parametrize("cap", [
        "admin.grant", "identity.manage", "policy.activate",
        "approval.decide", "audit.purge", "session.hijack", "agents.delete",
    ])
    async def test_privileged_capabilities_cannot_be_self_declared(
            self, registry, human, cap):
        draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="priv",
                           declared_capabilities=frozenset({cap}))
        with pytest.raises(InvalidDeclaration):
            await registry.register(human, draft)

    async def test_malformed_capability_rejected(self, registry, human):
        # NOTE: CAPABILITY_PATTERN has no per-segment length bound, so a
        # 200-char single-segment capability is accepted (recorded as a
        # non-blocking observation; capabilities are evidence, not grants).
        for bad in ("UPPER.case", "has space", "", ".leading.dot",
                    "x" * 5 + "." * 6 + "y"):
            draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                               owner_kind="human", display_name="bad",
                               declared_capabilities=frozenset({bad}))
            with pytest.raises(InvalidDeclaration):
                await registry.register(human, draft)

    async def test_not_after_must_be_future_and_bounded(self, registry, human):
        past = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                          owner_kind="human", display_name="past",
                          not_after=datetime.now(UTC) - timedelta(seconds=1))
        with pytest.raises(InvalidDeclaration):
            await registry.register(human, past)
        far = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                         owner_kind="human", display_name="far",
                         not_after=datetime.now(UTC) + timedelta(days=400))
        with pytest.raises(InvalidDeclaration):
            await registry.register(human, far)

    async def test_registered_agent_starts_inactive(self, registry, human):
        draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="new")
        record = await registry.register(human, draft)
        assert record.state is AgentState.REGISTERED
        assert record.agent_ref is not None

    async def test_registration_emits_event(self, registry, human):
        draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="evt")
        record = await registry.register(human, draft)
        history = await registry.history(ORG, record.agent_ref)
        assert [e.kind for e in history] == [IdentityEventKind.REGISTERED]
        assert history[0].actor_ref == human.subject_ref


# ---------------------------------------------------------------------------
# Lifecycle transitions
# ---------------------------------------------------------------------------

class TestLifecycle:
    async def test_activate_registered_agent(self, registry, human):
        agent = await register_active_agent(registry, human)
        assert agent.state is AgentState.ACTIVE
        assert agent.activated_at is not None

    async def test_double_activation_conflicts(self, registry, human):
        agent = await register_active_agent(registry, human)
        with pytest.raises(StateConflict):
            await registry.activate(human, agent.agent_ref)

    async def test_suspend_requires_human(self, registry, human):
        agent = await register_active_agent(registry, human)
        service = Actor(principal_kind="service",
                        scopes=frozenset({"agents.suspend"}))
        with pytest.raises(PermissionDenied):
            await registry.suspend(service, agent.agent_ref, reason="qa")

    async def test_suspend_and_reinstate(self, registry, human):
        agent = await register_active_agent(registry, human)
        suspended = await registry.suspend(human, agent.agent_ref, reason="qa")
        assert suspended.state is AgentState.SUSPENDED
        assert suspended.suspended_reason == "qa"
        reinstated = await registry.reinstate(human, agent.agent_ref)
        assert reinstated.state is AgentState.ACTIVE

    async def test_suspend_invalid_from_revoked(self, registry, human):
        agent = await register_active_agent(registry, human)
        await registry.revoke(human, agent.agent_ref)
        with pytest.raises(StateConflict):
            await registry.suspend(human, agent.agent_ref, reason="qa")

    async def test_revoke_is_terminal(self, registry, human):
        agent = await register_active_agent(registry, human)
        revoked = await registry.revoke(human, agent.agent_ref, reason="qa")
        assert revoked.state is AgentState.REVOKED
        with pytest.raises(StateConflict):
            await registry.activate(human, agent.agent_ref)
        with pytest.raises(StateConflict):
            await registry.revoke(human, agent.agent_ref)

    async def test_owner_can_revoke_without_lifecycle_scope(self, registry):
        owner = Actor(subject_ref=uuid4())
        draft = AgentDraft(organization_id=ORG, owner_ref=owner.subject_ref,
                           owner_kind="human", display_name="owned")
        record = await registry.register(Actor(scopes=AGENT_SCOPES), draft)
        record = await registry.activate(Actor(scopes=AGENT_SCOPES), record.agent_ref)
        # Owner lacks agents.lifecycle but owns the agent -> revoke allowed.
        narrow = Actor(subject_ref=owner.subject_ref, scopes=frozenset())
        revoked = await registry.revoke(narrow, record.agent_ref)
        assert revoked.state is AgentState.REVOKED

    async def test_non_owner_without_scope_cannot_revoke(self, registry, human):
        agent = await register_active_agent(registry, human)
        stranger = Actor(scopes=frozenset())
        with pytest.raises(PermissionDenied):
            await registry.revoke(stranger, agent.agent_ref)

    async def test_unknown_agent_raises_not_found(self, registry, human):
        with pytest.raises(AgentNotFound):
            await registry.activate(human, uuid4())
        with pytest.raises(AgentNotFound):
            await registry.require(ORG, uuid4())

    async def test_expire_due_marks_past_not_after(self, registry, human):
        soon = datetime.now(UTC) + timedelta(milliseconds=50)
        draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="expiring",
                           not_after=soon)
        record = await registry.register(human, draft)
        await registry.activate(human, record.agent_ref)
        await asyncio.sleep(0.08)
        expired = await registry.expire_due()
        assert [a.agent_ref for a in expired] == [record.agent_ref]
        assert expired[0].state is AgentState.EXPIRED

    async def test_capability_declaration_rules(self, registry, human):
        agent = await register_active_agent(registry, human)
        # Owner may declare benign capabilities.
        updated = await registry.declare_capabilities(
            human, agent.agent_ref, frozenset({"tools.read", "docs.query"}))
        assert updated.declared_capabilities == frozenset({"tools.read", "docs.query"})
        # Privileged namespace still rejected.
        with pytest.raises(InvalidDeclaration):
            await registry.declare_capabilities(
                human, agent.agent_ref, frozenset({"policy.manage"}))
        # Stranger without lifecycle scope denied.
        with pytest.raises(PermissionDenied):
            await registry.declare_capabilities(
                Actor(scopes=frozenset()), agent.agent_ref, frozenset({"x.y"}))

    async def test_concurrent_update_conflict(self, registry, human):
        agent = await register_active_agent(registry, human)
        # Simulate a stale write: version mismatch must raise StateConflict.
        stale = agent.model_copy(update={"display_name": "stale", "version": agent.version})
        with pytest.raises(StateConflict):
            await registry.store.put_agent(stale)


# ---------------------------------------------------------------------------
# Authentication (OIDC JWT + registry binding)
# ---------------------------------------------------------------------------

class TestAuthentication:
    async def test_valid_agent_token_verifies(self, verifier, registry, human,
                                              rsa_private):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref)
        principal = await verifier.verify(token)
        assert principal.principal_kind is PrincipalKind.AGENT
        assert principal.agent_ref == agent.agent_ref
        assert principal.organization_id == ORG

    async def test_bearer_prefix_accepted(self, verifier, registry, human,
                                          rsa_private):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        token = "Bearer " + mint_token(
            rsa_private, typ="agent", sub=agent.agent_ref,
            org=agent.organization_id, agent_ref=agent.agent_ref)
        principal = await verifier.verify(token)
        assert principal.agent_ref == agent.agent_ref

    async def test_malformed_credential_rejected(self, verifier):
        for bad in ("", "not-a-jwt", "a.b", "a.b.c.d"):
            with pytest.raises(MalformedCredential):
                await verifier.verify(bad)

    async def test_expired_token_rejected(self, verifier, rsa_private):
        token = mint_token(rsa_private, ttl=-120)  # beyond 30s clock skew
        with pytest.raises(ExpiredCredential):
            await verifier.verify(token)

    async def test_wrong_issuer_and_audience_rejected(self, verifier, rsa_private):
        bad_iss = mint_token(rsa_private, issuer="https://evil.test")
        with pytest.raises(IssuerMismatch):
            await verifier.verify(bad_iss)
        bad_aud = mint_token(rsa_private, audience="other-service")
        with pytest.raises(AudienceMismatch):
            await verifier.verify(bad_aud)

    async def test_unknown_kid_rejected(self, verifier, rsa_private):
        token = mint_token(rsa_private, kid="nonexistent")
        with pytest.raises(UnknownKey):
            await verifier.verify(token)

    async def test_missing_required_claims_rejected(self, verifier, rsa_private):
        for claim in ("sub", "exp", "iss", "aud"):
            token = mint_token(rsa_private, omit=(claim,))
            with pytest.raises((MissingClaim, MalformedCredential,
                                ExpiredCredential)):
                await verifier.verify(token)

    async def test_unknown_agent_cannot_authenticate(self, verifier, rsa_private):
        ghost = uuid4()
        token = mint_token(rsa_private, typ="agent", sub=ghost,
                           org=ORG, agent_ref=ghost)
        with pytest.raises(AgentStateRejected):
            await verifier.verify(token)

    async def test_registered_but_inactive_agent_cannot_authenticate(
            self, verifier, registry, human, rsa_private):
        draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                           owner_kind="human", display_name="inactive")
        record = await registry.register(human, draft)
        await registry.bind_credential(human, record.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        token = mint_token(rsa_private, typ="agent", sub=record.agent_ref,
                           org=record.organization_id, agent_ref=record.agent_ref)
        with pytest.raises(AgentStateRejected):
            await verifier.verify(token)

    @pytest.mark.parametrize("state_setup", ["suspended", "revoked"])
    async def test_non_active_states_rejected(self, verifier, registry,
                                              human, rsa_private, state_setup):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        if state_setup == "suspended":
            await registry.suspend(human, agent.agent_ref, reason="qa")
        else:
            await registry.revoke(human, agent.agent_ref)
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref)
        with pytest.raises(AgentStateRejected):
            await verifier.verify(token)

    async def test_unbound_credential_rejected(self, verifier, registry,
                                               human, rsa_private):
        agent = await register_active_agent(registry, human)
        # Active agent, valid token, but no credential binding -> reject.
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref)
        with pytest.raises(CredentialRevoked):
            await verifier.verify(token)

    async def test_revoked_credential_rejected(self, verifier, registry,
                                               human, rsa_private):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        await registry.revoke_credential(human, agent.agent_ref, "qa-k1")
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref)
        with pytest.raises(CredentialRevoked):
            await verifier.verify(token)

    async def test_retired_credential_past_overlap_rejected(
            self, verifier, registry, human, rsa_private):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        # Force the binding into RETIRED with an elapsed overlap window.
        binding = await registry.store.get_credential(ORG, "qa-k1")
        past = datetime.now(UTC) - timedelta(seconds=1)
        retired = binding.model_copy(update={
            "status": CredentialStatus.RETIRED, "retired_at": past,
            "overlap_until": past})
        await registry.store.put_credential(retired)
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref)
        with pytest.raises(CredentialExpired):
            await verifier.verify(token)

    async def test_credential_rotation_overlap(self, registry, human):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "old-ref",
                                       "sha256:" + "aa" * 32)
        new = await registry.rotate_credential(
            human, agent.agent_ref, "old-ref", "new-ref",
            "sha256:" + "bb" * 32)
        assert new.credential_ref == "new-ref"
        old = await registry.store.get_credential(ORG, "old-ref")
        assert old.status is CredentialStatus.RETIRED
        assert old.overlap_until is not None
        assert old.rotated_to == "new-ref"

    async def test_agent_revocation_retires_credentials(self, registry, human):
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        await registry.revoke(human, agent.agent_ref)
        binding = await registry.credential_status(ORG, "qa-k1")
        assert binding.status is CredentialStatus.REVOKED

    async def test_token_claims_never_grant_capabilities(
            self, verifier, registry, human, rsa_private):
        """A token claiming privileged scopes/capabilities gains nothing:
        scopes come from the token but registry state still gates auth."""
        agent = await register_active_agent(registry, human)
        await registry.bind_credential(human, agent.agent_ref, "qa-k1",
                                       "sha256:" + "ab" * 32)
        token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                           org=agent.organization_id, agent_ref=agent.agent_ref,
                           scopes=("admin.*", "policy.manage", "agents.manage"))
        principal = await verifier.verify(token)
        # Scopes are carried for downstream policy use but the agent record
        # itself was never granted those capabilities.
        record = await registry.get(ORG, agent.agent_ref)
        assert "policy.manage" not in record.declared_capabilities
        assert principal.scopes == frozenset(
            {"admin.*", "policy.manage", "agents.manage"})


# ---------------------------------------------------------------------------
# Service identities
# ---------------------------------------------------------------------------

class TestServiceIdentity:
    async def test_service_token_verifies(self, jwks, rsa_private):
        validator = ServiceIdentityValidator(
            issuer=ISSUER, service_audience=SERVICE_AUDIENCE, jwks=jwks)
        service_ref = uuid4()
        await validator.catalog.put(ServiceBinding(
            service_ref=service_ref, organization_id=ORG,
            display_name="qa-service", allowed_audiences=frozenset({SERVICE_AUDIENCE}),
            credential_refs=frozenset({"qa-k1"})))
        token = mint_token(
            rsa_private, typ="service", sub=service_ref,
            org=ORG, audience=SERVICE_AUDIENCE)
        principal = await validator.verify(token)
        assert principal.principal_kind is PrincipalKind.SERVICE
        assert principal.agent_ref is None

    async def test_agent_token_rejected_by_service_validator(self, jwks,
                                                             rsa_private):
        validator = ServiceIdentityValidator(
            issuer=ISSUER, service_audience=SERVICE_AUDIENCE, jwks=jwks)
        token = mint_token(rsa_private, typ="agent", sub=uuid4(), org=ORG,
                           audience=SERVICE_AUDIENCE)
        with pytest.raises(ServiceIdentityRejected):
            await validator.verify(token)

    async def test_unknown_and_suspended_service_rejected(self, jwks,
                                                          rsa_private):
        validator = ServiceIdentityValidator(
            issuer=ISSUER, service_audience=SERVICE_AUDIENCE, jwks=jwks)
        token = mint_token(rsa_private, typ="service", sub=uuid4(), org=ORG,
                           audience=SERVICE_AUDIENCE)
        with pytest.raises(ServiceIdentityRejected):
            await validator.verify(token)
        suspended = ServiceBinding(
            service_ref=uuid4(), organization_id=ORG, display_name="sus",
            credential_refs=frozenset({"qa-k1"}), state="suspended")
        await validator.catalog.put(suspended)
        token2 = mint_token(rsa_private, typ="service", sub=suspended.service_ref,
                            org=ORG, audience=SERVICE_AUDIENCE)
        with pytest.raises(ServiceIdentityRejected):
            await validator.verify(token2)

    async def test_service_credential_ref_must_match(self, jwks, rsa_private):
        validator = ServiceIdentityValidator(
            issuer=ISSUER, service_audience=SERVICE_AUDIENCE, jwks=jwks)
        service_ref = uuid4()
        await validator.catalog.put(ServiceBinding(
            service_ref=service_ref, organization_id=ORG, display_name="svc",
            credential_refs=frozenset({"other-kid"})))
        token = mint_token(rsa_private, typ="service", sub=service_ref,
                           org=ORG, audience=SERVICE_AUDIENCE, kid="qa-k1")
        with pytest.raises(CredentialRevoked):
            await validator.verify(token)
