"""Continuous authorization verification (Phase 2, step S3).

Wraps AccessController.check with live re-verification: every protected
access re-checks session validity, subject lifecycle state and grant
freshness — optionally bypassing the decision cache — so revocation and
suspension take effect on the next call rather than at cache expiry.

Callbacks are injected (session store, agent registry) so this module stays
decoupled from identity internals; composition wires them in S6.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from security.zero_trust.access_control import (
    AccessController,
    AccessDecision,
    PermissionStore,
)


class SessionVerifier(Protocol):
    """Returns True while the session is active and unexpired."""
    async def session_valid(self, organization_id: UUID, session_id: UUID) -> bool: ...


class SubjectStateVerifier(Protocol):
    """Returns the subject's lifecycle state (e.g. AgentState value)."""
    async def subject_state(self, organization_id: UUID, subject_ref: UUID) -> str | None: ...


class VerifiedAccess(BaseModel):
    model_config = ConfigDict(frozen=True)
    permitted: bool
    reason: str
    decision: AccessDecision
    verified_at: datetime
    session_checked: bool
    state_checked: bool


class ContinuousVerifier:
    """Per-call authorization with continuous verification.

    ``require_active_state``: when True, subjects whose lifecycle state is
    anything other than "active" are denied before grant evaluation.
    ``bypass_cache``: re-evaluate grants every call (default True for the
    security-sensitive path; the version-keyed cache is still safe, this is
    belt-and-braces for long-lived sessions).
    """

    def __init__(self, controller: AccessController | None = None,
                 store: PermissionStore | None = None,
                 *, session_verifier: SessionVerifier | None = None,
                 state_verifier: SubjectStateVerifier | None = None,
                 require_active_state: bool = False,
                 bypass_cache: bool = True) -> None:
        if controller is not None:
            self._controller = controller
        else:
            self._controller = AccessController(store)
        self._sessions = session_verifier
        self._states = state_verifier
        self._require_active = require_active_state
        self._bypass_cache = bypass_cache

    @property
    def controller(self) -> AccessController:
        return self._controller

    async def verify(self, organization_id: UUID, subject_ref: UUID,
                     permission: str, *,
                     resource_type: str | None = None,
                     resource_id: str | None = None,
                     action: str | None = None,
                     session_id: UUID | None = None) -> VerifiedAccess:
        now = datetime.now(UTC)
        session_ok = True
        state_ok = True

        if self._sessions is not None and session_id is not None:
            try:
                session_ok = await self._sessions.session_valid(
                    organization_id, session_id)
            except Exception:  # noqa: BLE001 - verifier failure fails closed
                session_ok = False
        if self._states is not None:
            try:
                state = await self._states.subject_state(organization_id, subject_ref)
                if self._require_active:
                    state_ok = state == "active"
            except Exception:  # noqa: BLE001 - verifier failure fails closed
                state_ok = not self._require_active

        decision = await self._controller.check(
            organization_id, subject_ref, permission,
            resource_type=resource_type, resource_id=resource_id,
            action=action, session_id=session_id,
            use_cache=not self._bypass_cache)

        permitted = decision.permitted and session_ok and state_ok
        reason = decision.reason
        if not session_ok:
            reason = "session_invalid"
        elif not state_ok:
            reason = "subject_state_rejected"

        return VerifiedAccess(
            permitted=permitted, reason=reason, decision=decision,
            verified_at=now,
            session_checked=self._sessions is not None and session_id is not None,
            state_checked=self._states is not None)


# -- adapters over Phase 2 identity/session primitives -------------------------

class SessionManagerVerifier:
    """Adapts security.identity.session_manager.SessionManager.

    A session is valid only while ACTIVE and unexpired; REVOKED/EXPIRED or
    unknown sessions fail closed.
    """

    def __init__(self, session_manager) -> None:
        self._sessions = session_manager

    async def session_valid(self, organization_id: UUID, session_id: UUID) -> bool:
        record = await self._sessions.get(organization_id, session_id)
        return (record is not None
                and record.state.value == "active"
                and record.expires_at > datetime.now(UTC))


class RegistryStateVerifier:
    """Adapts security.identity.agent_registry.AgentRegistry."""

    def __init__(self, registry) -> None:
        self._registry = registry

    async def subject_state(self, organization_id: UUID, subject_ref: UUID) -> str | None:
        agent = await self._registry.get(organization_id, subject_ref)
        return agent.state.value if agent is not None else None
