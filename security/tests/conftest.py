"""Synthetic identity fixtures: RSA keys, JWT minting, actors, principals.

All identities, organizations, keys and tokens are synthetic test fixtures.
No real credentials, issuers or personal data are used.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from security.identity.agent_registry import AgentDraft, AgentRegistry
from security.identity.authentication import (
    OidcIdentityVerifier,
    PrincipalKind,
    ServiceIdentityValidator,
    StaticJwksProvider,
    VerifiedPrincipal,
)

ISSUER = "https://idp.synthetic.test"
AUDIENCE = "sentinel-gateway"
SERVICE_AUDIENCE = "sentinel-services"
ORG = UUID("00000000-0000-4000-8000-0000000000a1")
ORG_B = UUID("00000000-0000-4000-8000-0000000000b2")

ALL_SCOPES = frozenset({
    "agents.register", "agents.lifecycle", "agents.suspend",
    "agents.credentials", "agents.read",
})


@pytest.fixture(scope="session")
def rsa_private():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def rsa_private_2():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _public_jwk(private_key, kid: str) -> dict:
    jwk_json = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key())
    jwk = json.loads(jwk_json)
    jwk["kid"] = kid
    jwk["use"] = "sig"
    jwk["alg"] = "RS256"
    return jwk


@pytest.fixture
def jwks(rsa_private):
    return StaticJwksProvider({"k1": _public_jwk(rsa_private, "k1")})


@pytest.fixture
def jwks_two_keys(rsa_private, rsa_private_2):
    return StaticJwksProvider({
        "k1": _public_jwk(rsa_private, "k1"),
        "k2": _public_jwk(rsa_private_2, "k2"),
    })


def mint_token(private_key, *, kid="k1", issuer=ISSUER, audience=AUDIENCE,
               typ="agent", sub=None, org=ORG, agent_ref=None,
               scopes=(), ttl=300, jti=None, extra_claims=None,
               omit=()):
    now = int(time.time())
    claims = {
        "iss": issuer, "aud": audience, "sub": str(sub or uuid4()),
        "org_id": str(org), "typ": typ, "iat": now, "exp": now + ttl,
        "nbf": now - 5, "jti": jti or uuid4().hex,
        "scope": " ".join(scopes),
    }
    if agent_ref is not None:
        claims["agent_ref"] = str(agent_ref)
    if extra_claims:
        claims.update(extra_claims)
    for key in omit:
        claims.pop(key, None)
    return jwt.encode(claims, private_key, algorithm="RS256",
                      headers={"kid": kid, "typ": "JWT"})


@pytest.fixture
def registry():
    return AgentRegistry()


@pytest.fixture
def verifier(jwks, registry):
    return OidcIdentityVerifier(
        issuer=ISSUER, audience=AUDIENCE, jwks=jwks, registry=registry)


@pytest.fixture
def service_validator(jwks):
    return ServiceIdentityValidator(
        issuer=ISSUER, service_audience=SERVICE_AUDIENCE, jwks=jwks)


@dataclass
class Actor:
    """Test principal satisfying agent_registry.LifecycleActor."""
    subject_ref: UUID = field(default_factory=uuid4)
    organization_id: UUID = ORG
    principal_kind: str = "human"
    scopes: frozenset = ALL_SCOPES
    agent_ref: UUID | None = None


@pytest.fixture
def human():
    return Actor()


@pytest.fixture
def service_actor():
    return Actor(principal_kind="service")


@pytest.fixture
def agent_actor():
    return Actor(principal_kind="agent")


async def register_active_agent(registry, actor, *, org=ORG, owner=None,
                                capabilities=frozenset(), name="test-agent"):
    """Helper: register + activate an agent, return the record."""
    draft = AgentDraft(
        organization_id=org, owner_ref=owner or actor.subject_ref,
        owner_kind="human", display_name=name,
        declared_capabilities=capabilities)
    record = await registry.register(actor, draft)
    record = await registry.activate(actor, record.agent_ref)
    return record


def agent_token(private_key, agent, *, kid="k1", **overrides):
    kwargs = {"typ": "agent", "sub": agent.agent_ref, "org": agent.organization_id,
              "agent_ref": agent.agent_ref, "kid": kid}
    kwargs.update(overrides)
    return mint_token(private_key, **kwargs)


def principal_for(agent, *, kind=PrincipalKind.AGENT, credential_ref="k1",
                  scopes=frozenset(), **kw):
    return VerifiedPrincipal(
        subject_ref=kw.pop("subject_ref", agent.agent_ref),
        organization_id=kw.pop("organization_id", agent.organization_id),
        agent_ref=kw.pop("agent_ref", agent.agent_ref if kind is PrincipalKind.AGENT else None),
        principal_kind=kind, scopes=scopes, credential_ref=credential_ref, **kw)
