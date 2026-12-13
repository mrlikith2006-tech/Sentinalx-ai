"""Shared fixtures for cross-boundary integration tests.

Everything here is in-process: real service classes where they exist,
explicitly named doubles where a dependency is unavailable. No network,
no Docker, no external services. Phase 8 cross-service tests live in
test_phase8_boundaries.py and are gated on SENTINEL_E2E_URL.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Identity
from backend.contracts.security_events import Event, Kind

T = TypeVar("T")

# Same canonical org ids as tests/conftest.py (kept literal to avoid a
# conftest self-import cycle).
ORG = UUID("00000000-0000-4000-8000-0000000000a1")
ORG_B = UUID("00000000-0000-4000-8000-0000000000b2")

BOUNDARY_TIMEOUT_SECONDS = 5.0


@pytest.fixture
def org() -> UUID:
    return ORG


@pytest.fixture
def org_b() -> UUID:
    return ORG_B


@pytest.fixture
def boundary_org() -> UUID:
    return uuid4()


@pytest.fixture
def make_identity():
    def _make(org_id: UUID | None = None) -> Identity:
        return Identity(organization_id=org_id or ORG, agent_ref=uuid4())
    return _make


@pytest.fixture
def make_event():
    def _make(org_id: UUID | None = None, **over) -> Event:
        kw = {
            "correlation_id": uuid4(),
            "organization_id": org_id or ORG,
            "subject_ref": uuid4(),
            "kind": Kind.SECURITY_ASSESSED,
            "producer": "security",
        }
        kw.update(over)
        return Event(**kw)
    return _make


async def bounded(coro: Awaitable[T], timeout: float = BOUNDARY_TIMEOUT_SECONDS) -> T:
    """Run a boundary call under an explicit deadline (req: timeout handling)."""
    return await asyncio.wait_for(coro, timeout=timeout)


@pytest.fixture
def boundary_timeout():
    return BOUNDARY_TIMEOUT_SECONDS


class LifecycleTracker:
    """Records start/stop of test-scoped service doubles for cleanup checks."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []

    def start(self, name: str) -> None:
        self.started.append(name)

    def stop(self, name: str) -> None:
        self.stopped.append(name)

    @property
    def balanced(self) -> bool:
        return sorted(self.started) == sorted(self.stopped)


@pytest.fixture
def lifecycle() -> LifecycleTracker:
    return LifecycleTracker()
