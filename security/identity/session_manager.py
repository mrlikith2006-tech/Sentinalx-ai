"""Short-lived session management for verified agent/service principals.

Sessions are opaque, server-side records. Only the SHA-256 fingerprint of
the session token is stored — never the token or any credential material.
Sessions expire, can be revoked individually or per agent/credential, and
support a continuous-verification hook so revocation takes effect on the
next check rather than at token expiry.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from security.identity.agent_registry import (
    IdentityEvent,
    IdentityEventKind,
    IdentityEventSink,
    NullIdentityEventSink,
)
from security.identity.authentication import VerifiedPrincipal

DEFAULT_SESSION_TTL = timedelta(minutes=5)
MAX_SESSION_TTL = timedelta(minutes=15)
MIN_SESSION_TTL = timedelta(seconds=30)


class SessionState(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class SessionError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class SessionNotFound(SessionError):
    def __init__(self) -> None:
        super().__init__("session_not_found", "Unknown or expired session")


class SessionRevoked(SessionError):
    def __init__(self) -> None:
        super().__init__("session_revoked", "Session has been revoked")


class SessionExpired(SessionError):
    def __init__(self) -> None:
        super().__init__("session_expired", "Session has expired")


class SessionRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    session_id: UUID
    organization_id: UUID
    subject_ref: UUID
    agent_ref: UUID | None = None
    principal_kind: str
    credential_ref: str = ""
    state: SessionState = SessionState.ACTIVE
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime
    revoked_at: datetime | None = None
    revoke_reason: str = Field(default="", max_length=256)


class SessionContext(BaseModel):
    """Validated session view. Never contains token material."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    session_id: UUID
    principal: VerifiedPrincipal
    created_at: datetime
    expires_at: datetime


class SessionStore(Protocol):
    async def put(self, record: SessionRecord, token_fingerprint: str) -> None: ...
    async def get(self, token_fingerprint: str) -> SessionRecord | None: ...
    async def get_by_id(self, organization_id: UUID, session_id: UUID) -> SessionRecord | None: ...
    async def update(self, record: SessionRecord) -> None: ...
    async def list_for_agent(self, organization_id: UUID, agent_ref: UUID) -> list[SessionRecord]: ...
    async def list_for_credential(self, credential_ref: str) -> list[SessionRecord]: ...


class InMemorySessionStore:
    def __init__(self) -> None:
        self._by_token: dict[str, SessionRecord] = {}
        self._records: dict[tuple[UUID, UUID], SessionRecord] = {}

    async def put(self, record: SessionRecord, token_fingerprint: str) -> None:
        self._by_token[token_fingerprint] = record
        self._records[(record.organization_id, record.session_id)] = record

    async def get(self, token_fingerprint: str) -> SessionRecord | None:
        return self._by_token.get(token_fingerprint)

    async def get_by_id(self, organization_id: UUID, session_id: UUID) -> SessionRecord | None:
        return self._records.get((organization_id, session_id))

    async def update(self, record: SessionRecord) -> None:
        self._records[(record.organization_id, record.session_id)] = record
        for fp, existing in list(self._by_token.items()):
            if existing.session_id == record.session_id:
                self._by_token[fp] = record

    async def list_for_agent(self, organization_id: UUID, agent_ref: UUID) -> list[SessionRecord]:
        return [r for (org, _), r in self._records.items()
                if org == organization_id and r.agent_ref == agent_ref]

    async def list_for_credential(self, credential_ref: str) -> list[SessionRecord]:
        return [r for r in self._records.values() if r.credential_ref == credential_ref]


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class SessionManager:
    """Issues and validates short-lived opaque session tokens.

    ``state_checker`` is an optional async callback
    ``(SessionRecord) -> bool`` for continuous verification (e.g. re-checking
    agent registry state); returning False revokes the session view.
    """

    def __init__(self, store: SessionStore | None = None, *,
                 default_ttl: timedelta = DEFAULT_SESSION_TTL,
                 max_ttl: timedelta = MAX_SESSION_TTL,
                 sink: IdentityEventSink | None = None,
                 state_checker=None) -> None:
        if not MIN_SESSION_TTL <= default_ttl <= max_ttl:
            raise ValueError("default_ttl out of bounds")
        self._store = store if store is not None else InMemorySessionStore()
        self._default_ttl = default_ttl
        self._max_ttl = max_ttl
        self._sink = sink if sink is not None else NullIdentityEventSink()
        self._state_checker = state_checker

    @property
    def store(self) -> SessionStore:
        return self._store

    async def _emit(self, record: SessionRecord, kind: IdentityEventKind,
                    actor: VerifiedPrincipal | None, detail: str = "") -> None:
        event = IdentityEvent(
            organization_id=record.organization_id,
            agent_ref=record.agent_ref,
            session_ref=record.session_id,
            kind=kind,
            actor_kind=actor.principal_kind.value if actor else "system",
            actor_ref=actor.subject_ref if actor else UUID(int=0),
            occurred_at=_now(),
            detail=detail[:256],
        )
        await self._sink.publish(event)

    async def open(self, principal: VerifiedPrincipal, *,
                   ttl: timedelta | None = None) -> tuple[str, SessionRecord]:
        """Issue a session token. Returns (opaque_token, record)."""
        ttl = ttl or self._default_ttl
        ttl = max(MIN_SESSION_TTL, min(ttl, self._max_ttl))
        now = _now()
        record = SessionRecord(
            session_id=uuid4(), organization_id=principal.organization_id,
            subject_ref=principal.subject_ref, agent_ref=principal.agent_ref,
            principal_kind=principal.principal_kind.value,
            credential_ref=principal.credential_ref,
            created_at=now, expires_at=now + ttl, last_seen_at=now,
        )
        token = secrets.token_urlsafe(32)
        await self._store.put(record, _fingerprint(token))
        await self._emit(record, IdentityEventKind.SESSION_OPENED, principal)
        return token, record

    async def validate(self, token: str, *, touch: bool = True) -> SessionContext:
        """Validate a session token, enforcing expiry, revocation and the
        optional continuous state checker. Raises SessionError subclasses."""
        record = await self._store.get(_fingerprint(token.strip()))
        if record is None:
            raise SessionNotFound()
        now = _now()
        if record.state is SessionState.REVOKED:
            raise SessionRevoked()
        if record.state is SessionState.EXPIRED or record.expires_at <= now:
            if record.state is SessionState.ACTIVE:
                await self._expire(record)
            raise SessionExpired()
        if self._state_checker is not None and not await self._state_checker(record):
            await self.revoke_by_id(record.organization_id, record.session_id,
                                    reason="state_check_failed")
            raise SessionRevoked()
        if touch:
            updated = record.model_copy(update={"last_seen_at": now})
            await self._store.update(updated)
            record = updated
        return SessionContext(
            session_id=record.session_id,
            principal=VerifiedPrincipal(
                subject_ref=record.subject_ref,
                organization_id=record.organization_id,
                agent_ref=record.agent_ref,
                principal_kind=record.principal_kind,  # type: ignore[arg-type]
                credential_ref=record.credential_ref,
                session_id=record.session_id,
                expires_at=record.expires_at,
            ),
            created_at=record.created_at,
            expires_at=record.expires_at,
        )

    async def _expire(self, record: SessionRecord) -> None:
        updated = record.model_copy(update={"state": SessionState.EXPIRED})
        await self._store.update(updated)
        await self._emit(updated, IdentityEventKind.SESSION_EXPIRED, None)

    async def revoke(self, token: str, *, actor: VerifiedPrincipal | None = None,
                     reason: str = "") -> None:
        record = await self._store.get(_fingerprint(token.strip()))
        if record is None:
            raise SessionNotFound()
        await self.revoke_by_id(record.organization_id, record.session_id,
                                actor=actor, reason=reason)

    async def revoke_by_id(self, organization_id: UUID, session_id: UUID, *,
                           actor: VerifiedPrincipal | None = None,
                           reason: str = "") -> SessionRecord:
        record = await self._store.get_by_id(organization_id, session_id)
        if record is None:
            raise SessionNotFound()
        if record.state is not SessionState.ACTIVE:
            return record
        updated = record.model_copy(update={
            "state": SessionState.REVOKED, "revoked_at": _now(),
            "revoke_reason": reason[:256],
        })
        await self._store.update(updated)
        await self._emit(updated, IdentityEventKind.SESSION_REVOKED, actor, detail=reason)
        return updated

    async def revoke_agent_sessions(self, organization_id: UUID, agent_ref: UUID, *,
                                    actor: VerifiedPrincipal | None = None,
                                    reason: str = "") -> int:
        """Revoke every active session for an agent (suspension/revocation hook)."""
        count = 0
        for record in await self._store.list_for_agent(organization_id, agent_ref):
            if record.state is SessionState.ACTIVE:
                await self.revoke_by_id(organization_id, record.session_id,
                                        actor=actor, reason=reason)
                count += 1
        return count

    async def revoke_credential_sessions(self, credential_ref: str, *,
                                         actor: VerifiedPrincipal | None = None,
                                         reason: str = "") -> int:
        """Revoke sessions bound to a credential reference (rotation/revocation)."""
        count = 0
        for record in await self._store.list_for_credential(credential_ref):
            if record.state is SessionState.ACTIVE:
                await self.revoke_by_id(record.organization_id, record.session_id,
                                        actor=actor, reason=reason)
                count += 1
        return count

    async def get(self, organization_id: UUID, session_id: UUID) -> SessionRecord | None:
        return await self._store.get_by_id(organization_id, session_id)
