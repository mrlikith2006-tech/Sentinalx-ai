"""Agent/service authentication: OIDC JWT verification, registry binding,
failure taxonomy and the Phase 1 ``identify`` gateway adapter.

Verification uses PyJWT (with ``cryptography`` for RSA) against a
Keycloak-compatible issuer's JWKS — no custom cryptography. The token proves
*who* is calling; the agent registry proves the agent exists, belongs to the
claimed organization, is in an authenticatable state, and that the presented
credential reference is still valid. Capability claims inside tokens are
never trusted: declared capabilities live in the registry and grants live in
the policy engine.
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal, Protocol
from uuid import UUID

import jwt
from jwt import PyJWK
from pydantic import BaseModel, ConfigDict, Field

from security.identity.agent_registry import (
    AUTHENTICATABLE_STATES,
    AgentRegistry,
    AgentState,
    CredentialStatus,
    IdentityStore,
    InMemoryIdentityStore,
)

MAX_CLOCK_SKEW_SECONDS = 30
BEARER_PREFIX = "bearer "
TOKEN_TYPES = ("agent", "service", "user")


class PrincipalKind(str, Enum):
    AGENT = "agent"
    SERVICE = "service"
    HUMAN = "human"


class VerifiedPrincipal(BaseModel):
    """Authenticated identity. Internal type; only contract ``Identity``
    (organization_id + agent_ref) crosses the gateway boundary."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    subject_ref: UUID
    organization_id: UUID
    agent_ref: UUID | None = None
    principal_kind: PrincipalKind
    scopes: frozenset[str] = frozenset()
    authn_method: str = "oidc.jwt"
    credential_ref: str = ""
    token_id: str = ""
    issued_at: datetime | None = None
    expires_at: datetime | None = None
    session_id: UUID | None = None

    # Structural compatibility with agent_registry.LifecycleActor.
    @property
    def kind(self) -> str:
        return self.principal_kind.value


class AuthenticationError(Exception):
    """Base class; ``reason`` is a stable machine-readable code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class MalformedCredential(AuthenticationError):
    def __init__(self) -> None:
        super().__init__("malformed_credential", "Credential is not a valid token")


class UnknownKey(AuthenticationError):
    def __init__(self, kid: str) -> None:
        super().__init__("unknown_key", f"No verification key for kid {kid!r}")


class InvalidSignature(AuthenticationError):
    def __init__(self) -> None:
        super().__init__("invalid_signature", "Token signature verification failed")


class ExpiredCredential(AuthenticationError):
    def __init__(self) -> None:
        super().__init__("expired_credential", "Token has expired")


class NotYetValidCredential(AuthenticationError):
    def __init__(self) -> None:
        super().__init__("not_yet_valid", "Token is not yet valid")


class IssuerMismatch(AuthenticationError):
    def __init__(self) -> None:
        super().__init__("issuer_mismatch", "Token issuer is not trusted")


class AudienceMismatch(AuthenticationError):
    def __init__(self, expected: str) -> None:
        super().__init__("audience_mismatch", f"Token audience must be {expected!r}")


class MissingClaim(AuthenticationError):
    def __init__(self, claim: str) -> None:
        super().__init__("missing_claim", f"Required claim {claim!r} absent")


class AgentStateRejected(AuthenticationError):
    def __init__(self, agent_ref: UUID, state: AgentState) -> None:
        super().__init__(
            "agent_state_rejected",
            f"Agent {agent_ref} is {state.value} and cannot authenticate",
        )


class CredentialRevoked(AuthenticationError):
    def __init__(self, credential_ref: str) -> None:
        super().__init__("credential_revoked", f"Credential {credential_ref!r} is revoked")


class CredentialExpired(AuthenticationError):
    def __init__(self, credential_ref: str) -> None:
        super().__init__("credential_expired", f"Credential {credential_ref!r} is past its overlap window")


class ServiceIdentityRejected(AuthenticationError):
    def __init__(self, reason: str) -> None:
        super().__init__("service_identity_rejected", reason)


class IdentityVerifier(Protocol):
    async def verify(self, credential: str) -> VerifiedPrincipal: ...


class WorkloadVerifier(Protocol):
    async def verify(self, credential: str) -> VerifiedPrincipal: ...


# -- JWKS providers --------------------------------------------------------

class JwksProvider(Protocol):
    async def signing_key(self, kid: str) -> Any: ...


class StaticJwksProvider:
    """In-memory JWKS for tests and the labeled synthetic dev issuer.

    ``keys`` maps kid -> PyJWK (or a dict accepted by ``jwt.PyJWK``).
    """

    def __init__(self, keys: dict[str, Any]) -> None:
        self._keys = {kid: jwk if isinstance(jwk, PyJWK) else PyJWK.from_dict(jwk)
                      for kid, jwk in keys.items()}

    async def signing_key(self, kid: str) -> Any:
        key = self._keys.get(kid)
        if key is None:
            raise UnknownKey(kid)
        return key.key


class HttpJwksProvider:
    """Fetches and caches a remote JWKS document (Keycloak-compatible).

    Uses httpx with bounded timeouts; keys are cached for ``ttl_seconds``.
    """

    def __init__(self, jwks_uri: str, *, ttl_seconds: int = 300,
                 timeout_seconds: float = 3.0) -> None:
        self._uri = jwks_uri
        self._ttl = ttl_seconds
        self._timeout = timeout_seconds
        self._keys: dict[str, Any] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        import httpx
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(self._uri)
            response.raise_for_status()
            doc = response.json()
        self._keys = {k["kid"]: PyJWK.from_dict(k).key
                      for k in doc.get("keys", []) if k.get("kid")}
        self._fetched_at = time.monotonic()

    async def signing_key(self, kid: str) -> Any:
        async with self._lock:
            if not self._keys or time.monotonic() - self._fetched_at > self._ttl:
                await self._refresh()
        key = self._keys.get(kid)
        if key is None:
            raise UnknownKey(kid)
        return key


# -- claim extraction -------------------------------------------------------

def _parse_uuid_claim(claims: dict[str, Any], name: str, *, required: bool) -> UUID | None:
    value = claims.get(name)
    if value is None:
        if required:
            raise MissingClaim(name)
        return None
    try:
        return UUID(str(value))
    except (ValueError, AttributeError):
        raise MissingClaim(name) from None


def _scopes(claims: dict[str, Any]) -> frozenset[str]:
    raw = claims.get("scope") or claims.get("scp") or ""
    if isinstance(raw, str):
        return frozenset(s for s in raw.split() if s)
    if isinstance(raw, list):
        return frozenset(str(s) for s in raw)
    return frozenset()


def _timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, UTC)
    return None


# -- OIDC verifier -----------------------------------------------------------

class OidcIdentityVerifier:
    """Verifies OIDC JWT access tokens and binds them to the agent registry.

    Expected claims (Keycloak-compatible):
      iss, aud, exp, nbf, iat, jti, sub (subject UUID),
      org_id or tenant_id (organization UUID),
      typ in {"agent","service","user"},
      agent_ref (required for typ=agent), scope/scp (optional).
    """

    def __init__(self, *, issuer: str, audience: str,
                 jwks: JwksProvider, algorithms: tuple[str, ...] = ("RS256", "ES256"),
                 registry: AgentRegistry | None = None,
                 store: IdentityStore | None = None,
                 max_clock_skew: int = MAX_CLOCK_SKEW_SECONDS) -> None:
        self._issuer = issuer
        self._audience = audience
        self._jwks = jwks
        self._algorithms = algorithms
        self._registry = registry if registry is not None else AgentRegistry(store or InMemoryIdentityStore())
        self._skew = max_clock_skew

    @property
    def registry(self) -> AgentRegistry:
        return self._registry

    def _unwrap(self, credential: str) -> str:
        token = credential.strip()
        if token.lower().startswith(BEARER_PREFIX):
            token = token[len(BEARER_PREFIX):].strip()
        if not token or token.count(".") != 2:
            raise MalformedCredential()
        return token

    async def _key_for(self, token: str) -> Any:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise MalformedCredential() from None
        kid = header.get("kid")
        if not kid:
            raise UnknownKey("")
        try:
            return await self._jwks.signing_key(str(kid)), str(kid)
        except UnknownKey:
            raise
        except Exception:  # noqa: BLE001 - JWKS provider failures must not leak internals
            raise AuthenticationError("jwks_unavailable", "Verification keys unavailable") from None

    def _decode(self, token: str, key: Any) -> dict[str, Any]:
        try:
            claims: dict[str, Any] = jwt.decode(
                token, key=key, algorithms=list(self._algorithms),
                audience=self._audience, issuer=self._issuer,
                leeway=self._skew,
                options={"require": ["exp", "iat", "iss", "aud", "sub"],
                         "verify_aud": True, "verify_iss": True,
                         "verify_exp": True, "verify_iat": True,
                         "verify_nbf": True},
            )
        except jwt.ExpiredSignatureError:
            raise ExpiredCredential() from None
        except jwt.ImmatureSignatureError:
            raise NotYetValidCredential() from None
        except jwt.InvalidIssuerError:
            raise IssuerMismatch() from None
        except jwt.InvalidAudienceError:
            raise AudienceMismatch(self._audience) from None
        except jwt.InvalidSignatureError:
            raise InvalidSignature() from None
        except jwt.PyJWTError:
            raise MalformedCredential() from None
        return claims

    async def verify(self, credential: str) -> VerifiedPrincipal:
        token = self._unwrap(credential)
        key, kid = await self._key_for(token)
        claims = self._decode(token, key)
        return await self._principal_from_claims(claims, credential_ref=kid)

    async def _principal_from_claims(self, claims: dict[str, Any],
                                     *, credential_ref: str) -> VerifiedPrincipal:
        typ = str(claims.get("typ", "agent"))
        if typ not in TOKEN_TYPES:
            raise MissingClaim("typ")
        kind = PrincipalKind(typ)
        subject = _parse_uuid_claim(claims, "sub", required=True)
        org_claim = claims.get("org_id", claims.get("tenant_id"))
        organization = _parse_uuid_claim({"v": org_claim}, "v", required=True)
        agent_ref = _parse_uuid_claim(claims, "agent_ref", required=(typ == "agent"))
        if typ == "agent" and agent_ref is None:
            agent_ref = subject

        principal = VerifiedPrincipal(
            subject_ref=subject, organization_id=organization,
            agent_ref=agent_ref, principal_kind=kind,
            scopes=_scopes(claims), authn_method="oidc.jwt",
            credential_ref=credential_ref, token_id=str(claims.get("jti", "")),
            issued_at=_timestamp(claims.get("iat")),
            expires_at=_timestamp(claims.get("exp")),
        )

        if kind is PrincipalKind.AGENT:
            await self._check_agent_binding(principal, credential_ref)
        return principal

    async def _check_agent_binding(self, principal: VerifiedPrincipal,
                                   credential_ref: str) -> None:
        """Bind the verified token to registry state. Fail closed on any gap."""
        assert principal.agent_ref is not None
        agent = await self._registry.get(principal.organization_id, principal.agent_ref)
        if agent is None:
            raise AgentStateRejected(principal.agent_ref, AgentState.REGISTERED)
        if agent.state not in AUTHENTICATABLE_STATES:
            raise AgentStateRejected(principal.agent_ref, agent.state)
        # Credential reference must be bound and currently valid.
        binding = await self._registry.store.get_credential(
            principal.organization_id, credential_ref)
        if binding is None or binding.agent_ref != principal.agent_ref:
            raise CredentialRevoked(credential_ref)
        if binding.status is CredentialStatus.REVOKED:
            raise CredentialRevoked(credential_ref)
        if (binding.status is CredentialStatus.RETIRED and binding.overlap_until is not None
                and binding.overlap_until <= datetime.now(UTC)):
            raise CredentialExpired(credential_ref)


# -- Service (workload) identity --------------------------------------------

class ServiceBinding(BaseModel):
    """Registry entry for a workload/service identity. References only."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    service_ref: UUID
    organization_id: UUID
    display_name: str = Field(min_length=1, max_length=128)
    allowed_audiences: frozenset[str] = frozenset()
    credential_refs: tuple[str, ...] = ()
    state: Literal["active", "suspended", "revoked"] = "active"
    version: int = Field(default=1, ge=1)


class ServiceCatalog(Protocol):
    async def get_service(self, organization_id: UUID, service_ref: UUID) -> ServiceBinding | None: ...


class InMemoryServiceCatalog:
    def __init__(self) -> None:
        self._services: dict[tuple[UUID, UUID], ServiceBinding] = {}

    async def put(self, binding: ServiceBinding) -> None:
        self._services[(binding.organization_id, binding.service_ref)] = binding

    async def get_service(self, organization_id: UUID, service_ref: UUID) -> ServiceBinding | None:
        return self._services.get((organization_id, service_ref))


class ServiceIdentityValidator:
    """Validates workload credentials: OIDC JWT with typ=service, a matching
    configured audience, an active catalog entry and a live credential ref.

    Service identities can never authenticate as agents and agents can never
    authenticate as services — ``typ`` is enforced, not inferred.
    """

    def __init__(self, *, issuer: str, jwks: JwksProvider,
                 service_audience: str, catalog: ServiceCatalog | None = None,
                 algorithms: tuple[str, ...] = ("RS256", "ES256"),
                 max_clock_skew: int = MAX_CLOCK_SKEW_SECONDS) -> None:
        self._inner = OidcIdentityVerifier(
            issuer=issuer, audience=service_audience, jwks=jwks,
            algorithms=algorithms, registry=None, max_clock_skew=max_clock_skew)
        self._catalog = catalog if catalog is not None else InMemoryServiceCatalog()

    @property
    def catalog(self) -> ServiceCatalog:
        return self._catalog

    async def verify(self, credential: str) -> VerifiedPrincipal:
        # Decode once for the typ check, then re-verify inside _principal.
        token = self._inner._unwrap(credential)
        key, kid = await self._inner._key_for(token)
        claims = self._inner._decode(token, key)
        if str(claims.get("typ", "")) != "service":
            raise ServiceIdentityRejected("Credential is not a service identity")
        subject = _parse_uuid_claim(claims, "sub", required=True)
        org = _parse_uuid_claim({"v": claims.get("org_id", claims.get("tenant_id"))},
                                "v", required=True)
        service = await self._catalog.get_service(org, subject)
        if service is None:
            raise ServiceIdentityRejected("Unknown service identity")
        if service.state != "active":
            raise ServiceIdentityRejected(f"Service identity is {service.state}")
        if kid not in service.credential_refs:
            raise CredentialRevoked(kid)
        return VerifiedPrincipal(
            subject_ref=subject, organization_id=org, agent_ref=None,
            principal_kind=PrincipalKind.SERVICE, scopes=_scopes(claims),
            authn_method="oidc.jwt.service", credential_ref=kid,
            token_id=str(claims.get("jti", "")),
            issued_at=_timestamp(claims.get("iat")),
            expires_at=_timestamp(claims.get("exp")),
        )


# -- Phase 1 contract adapters ----------------------------------------------

def fingerprint_credential(credential: str) -> str:
    """Stable non-reversible fingerprint for credential *references*.

    The fingerprint identifies a key/credential for binding and rotation
    bookkeeping; it is never the credential itself and cannot be used to
    authenticate.
    """
    return "sha256:" + hashlib.sha256(credential.strip().encode()).hexdigest()


class GatewayIdentityAdapter:
    """Adapts OidcIdentityVerifier to the frozen ``identify`` port:

        async def identify(credential: str) -> gateway.Identity

    Maps AuthenticationError to the gateway's InvalidCredential so the
    pipeline returns 401; registry/store outages propagate as adapter
    failures (503 dependency_unavailable) — fail closed.
    """

    def __init__(self, verifier: OidcIdentityVerifier) -> None:
        self._verifier = verifier

    async def identify(self, credential: str):
        from backend.contracts.gateway import Identity
        from backend.core.security_gateway import InvalidCredential
        try:
            principal = await self._verifier.verify(credential)
        except AuthenticationError as exc:
            raise InvalidCredential() from exc
        if principal.principal_kind is not PrincipalKind.AGENT or principal.agent_ref is None:
            raise InvalidCredential()
        return Identity(organization_id=principal.organization_id,
                        agent_ref=principal.agent_ref)

    async def authenticate(self, credential: str) -> VerifiedPrincipal:
        """REST-side port: returns the full verified principal or raises."""
        return await self._verifier.verify(credential)
