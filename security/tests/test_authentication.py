"""OIDC authentication: JWT verification, registry binding, credential
rotation windows, service identity, gateway adapter, failure taxonomy."""
import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from backend.core.security_gateway import InvalidCredential
from security.identity.authentication import (
    AgentStateRejected,
    AudienceMismatch,
    CredentialExpired,
    CredentialRevoked,
    ExpiredCredential,
    GatewayIdentityAdapter,
    IssuerMismatch,
    MalformedCredential,
    MissingClaim,
    NotYetValidCredential,
    OidcIdentityVerifier,
    PrincipalKind,
    ServiceBinding,
    ServiceIdentityRejected,
    UnknownKey,
    fingerprint_credential,
)
from security.tests.conftest import (
    AUDIENCE,
    ISSUER,
    ORG,
    ORG_B,
    SERVICE_AUDIENCE,
    agent_token,
    mint_token,
    register_active_agent,
)


async def _active_agent_with_credential(registry, human, private_key, kid="k1"):
    agent = await register_active_agent(registry, human)
    await registry.bind_credential(human, agent.agent_ref, kid,
                                   fingerprint_credential("key-material-" + kid))
    return agent


async def test_valid_agent_token(registry, verifier, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    token = agent_token(rsa_private, agent)
    principal = await verifier.verify(token)
    assert principal.principal_kind is PrincipalKind.AGENT
    assert principal.organization_id == ORG
    assert principal.agent_ref == agent.agent_ref
    assert principal.credential_ref == "k1"
    assert principal.expires_at is not None


async def test_bearer_prefix_accepted(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    principal = await verifier.verify("Bearer " + agent_token(rsa_private, agent))
    assert principal.agent_ref == agent.agent_ref


@pytest.mark.parametrize("claim,exc", [
    ("issuer", IssuerMismatch), ("audience", AudienceMismatch),
])
async def test_issuer_audience_rejected(verifier, registry, human, rsa_private, claim, exc):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    overrides = {"issuer": "https://evil.test"} if claim == "issuer" else {"audience": "other"}
    token = agent_token(rsa_private, agent, **overrides)
    with pytest.raises(exc):
        await verifier.verify(token)


async def test_expired_and_not_yet_valid(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    expired = agent_token(rsa_private, agent, ttl=-120)
    with pytest.raises(ExpiredCredential):
        await verifier.verify(expired)
    future = mint_token(rsa_private, typ="agent", sub=agent.agent_ref,
                        org=ORG, agent_ref=agent.agent_ref, kid="k1",
                        extra_claims={"nbf": int(time.time()) + 3600})
    with pytest.raises(NotYetValidCredential):
        await verifier.verify(future)


async def test_unknown_kid_and_malformed(verifier, registry, human, rsa_private, jwks_two_keys, rsa_private_2):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    # Signed by an unknown key id.
    bad = agent_token(rsa_private_2, agent, kid="unknown-kid")
    with pytest.raises(UnknownKey):
        await verifier.verify(bad)
    with pytest.raises(MalformedCredential):
        await verifier.verify("not-a-jwt")
    with pytest.raises(MalformedCredential):
        await verifier.verify("")


async def test_signature_tampering(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    token = agent_token(rsa_private, agent)
    header, payload, sig = token.split(".")
    forged = f"{header}.{payload}.{'A' * len(sig)}"
    with pytest.raises(Exception) as exc_info:
        await verifier.verify(forged)
    assert type(exc_info.value).__name__ in {
        "InvalidSignature", "MalformedCredential"}


async def test_missing_required_claims(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref, org=ORG,
                       agent_ref=agent.agent_ref, kid="k1", omit=("exp",))
    with pytest.raises((MissingClaim, Exception)):
        await verifier.verify(token)


async def test_unregistered_agent_rejected(verifier, human, rsa_private):
    ghost = uuid4()
    token = mint_token(rsa_private, typ="agent", sub=ghost, org=ORG,
                       agent_ref=ghost, kid="k1")
    with pytest.raises(AgentStateRejected):
        await verifier.verify(token)


async def test_non_active_states_rejected(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    token = agent_token(rsa_private, agent)

    await registry.suspend(human, agent.agent_ref, reason="hold")
    with pytest.raises(AgentStateRejected) as exc:
        await verifier.verify(token)
    assert "suspended" in str(exc.value)

    await registry.reinstate(human, agent.agent_ref)
    await registry.revoke(human, agent.agent_ref)
    with pytest.raises(AgentStateRejected):
        await verifier.verify(token)


async def test_registered_but_not_activated_rejected(verifier, registry, human, rsa_private):
    from security.identity.agent_registry import AgentDraft
    draft = AgentDraft(organization_id=ORG, owner_ref=human.subject_ref,
                       owner_kind="human", display_name="pending")
    record = await registry.register(human, draft)
    await registry.bind_credential(human, record.agent_ref, "k1", "sha256:" + "e" * 64)
    token = agent_token(rsa_private, record)
    with pytest.raises(AgentStateRejected):
        await verifier.verify(token)


async def test_credential_binding_required(verifier, registry, human, rsa_private):
    # Active agent but its credential ref was never bound.
    agent = await register_active_agent(registry, human)
    token = agent_token(rsa_private, agent)
    with pytest.raises(CredentialRevoked):
        await verifier.verify(token)

    # Bound under a different agent does not satisfy this agent.
    await _active_agent_with_credential(registry, human, rsa_private, kid="k-other")
    token = agent_token(rsa_private, agent)
    with pytest.raises(CredentialRevoked):
        await verifier.verify(token)


async def test_revoked_credential_rejected(verifier, registry, human, rsa_private):
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    await registry.revoke_credential(human, agent.agent_ref, "k1")
    with pytest.raises(CredentialRevoked):
        await verifier.verify(agent_token(rsa_private, agent))


async def test_rotation_overlap_window(verifier, registry, human, rsa_private,
                                        rsa_private_2, jwks_two_keys):
    # Verifier must see both keys.
    ver = OidcIdentityVerifier(issuer=ISSUER, audience=AUDIENCE,
                               jwks=jwks_two_keys, registry=registry)
    agent = await _active_agent_with_credential(registry, human, rsa_private, kid="k1")

    # Rotate k1 -> k2 with overlap; bind k2's fingerprint.
    await registry.rotate_credential(human, agent.agent_ref, "k1", "k2",
                                     fingerprint_credential("key-material-k2"))
    # k2 token: new credential not yet bound for verification? bind created ACTIVE binding for k2.
    token2 = agent_token(rsa_private_2, agent, kid="k2")
    principal = await ver.verify(token2)
    assert principal.credential_ref == "k2"

    # k1 still verifies during overlap.
    token1 = agent_token(rsa_private, agent, kid="k1")
    principal1 = await ver.verify(token1)
    assert principal1.credential_ref == "k1"

    # Force overlap expiry.
    binding = await registry.credential_status(ORG, "k1")
    expired_binding = binding.model_copy(update={
        "overlap_until": datetime(2020, 1, 1, tzinfo=UTC)})
    await registry.store.put_credential(expired_binding)
    with pytest.raises(CredentialExpired):
        await ver.verify(token1)


async def test_cross_tenant_agent_reference_rejected(verifier, registry, human, rsa_private):
    agent = await register_active_agent(registry, human)  # in ORG
    # Token claims ORG_B but references the ORG agent.
    token = mint_token(rsa_private, typ="agent", sub=agent.agent_ref, org=ORG_B,
                       agent_ref=agent.agent_ref, kid="k1")
    with pytest.raises(AgentStateRejected):
        await verifier.verify(token)


async def test_human_and_service_typ_tokens(service_validator, registry, human,
                                             rsa_private, rsa_private_2):
    # Service token path.
    service_ref = uuid4()
    binding = ServiceBinding(service_ref=service_ref, organization_id=ORG,
                             display_name="runner", credential_refs=("k1",))
    await service_validator.catalog.put(binding)
    token = mint_token(rsa_private, typ="service", sub=service_ref, org=ORG,
                       audience=SERVICE_AUDIENCE, kid="k1")
    principal = await service_validator.verify(token)
    assert principal.principal_kind is PrincipalKind.SERVICE
    assert principal.agent_ref is None

    # Agent token (even with the service audience) cannot be a service credential.
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    agent_tok = agent_token(rsa_private, agent, audience=SERVICE_AUDIENCE)
    with pytest.raises(ServiceIdentityRejected):
        await service_validator.verify(agent_tok)
    # And a gateway-audience agent token fails audience verification entirely.
    with pytest.raises(AudienceMismatch):
        await service_validator.verify(agent_token(rsa_private, agent))

    # Unknown service rejected.
    unknown = mint_token(rsa_private, typ="service", sub=uuid4(), org=ORG,
                         audience=SERVICE_AUDIENCE, kid="k1")
    with pytest.raises(ServiceIdentityRejected):
        await service_validator.verify(unknown)


async def test_gateway_identify_adapter(registry, verifier, human, rsa_private):
    from backend.contracts.gateway import Identity
    agent = await _active_agent_with_credential(registry, human, rsa_private)
    adapter = GatewayIdentityAdapter(verifier)
    identity = await adapter.identify(agent_token(rsa_private, agent))
    assert isinstance(identity, Identity)
    assert identity.organization_id == ORG
    assert identity.agent_ref == agent.agent_ref

    # Invalid credential -> InvalidCredential (401 path).
    with pytest.raises(InvalidCredential):
        await adapter.identify("garbage")

    # Suspended agent -> InvalidCredential.
    await registry.suspend(human, agent.agent_ref, reason="hold")
    with pytest.raises(InvalidCredential):
        await adapter.identify(agent_token(rsa_private, agent))


def test_fingerprint_is_not_reversible():
    fp = fingerprint_credential("super-secret-token-value")
    assert fp.startswith("sha256:")
    assert "super-secret" not in fp
    assert fingerprint_credential("super-secret-token-value") == fp
