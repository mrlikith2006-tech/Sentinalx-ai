"""Centralized test framework — SentinelAI X Phase 7 (GitHub Copilot).

Shared configuration, fixtures, environment guards and reporting for the
cross-project acceptance suite. Category layout and execution commands are
documented in tests/README.md and docs/developer/testing-strategy.md.

Design rules:
- Tests here verify cross-project invariants and contract shapes. They do
  NOT re-run owner unit suites (those live in each service's tests/ dir
  and run in dedicated CI jobs).
- Everything is synthetic and loopback-only. An autouse guard refuses to
  run against production-looking environments.
- A missing prerequisite is a reported skip, never a pass.
"""

from __future__ import annotations

import json
import os
import platform
import random
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parents[0]
REPORTS_DIR = TESTS_DIR / "reports"

# Make tests.fixtures / tests.mocks importable regardless of invocation style.
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

# ---------------------------------------------------------------------------
# Markers (single source of truth — registered for every invocation style)
# ---------------------------------------------------------------------------

MARKERS = {
    "unit": "isolated unit tests of framework helpers and repo invariants",
    "integration": "mock-based integration tests across service boundaries",
    "contract": "API/event/contract shape and freeze validation",
    "security": "defensive security regression checks",
    "authorization": "deny-by-default / scoping / approval-path checks",
    "privacy": "data minimization, redaction and tenant-isolation checks",
    "performance": "timing/throughput budgets (advisory unless gated)",
    "accessibility": "a11y checks (frontend-owned evidence; pointer tests here)",
    "research": "research/reproducibility evidence checks",
    "slow": "tests with runtime > ~10s; deselect with -m 'not slow'",
    "optional": "requires optional dependency; skips cleanly when absent",
    "requires_gpu": "requires CUDA/GPU; skips when unavailable",
    "requires_docker": "requires a Docker daemon; skips when unavailable",
    "requires_integrated_system": "full-system test awaiting Phase 8 assembly; "
    "skips unless SENTINEL_E2E_URL (or equivalent) is configured",
}


def pytest_configure(config: pytest.Config) -> None:
    for name, help_text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {help_text}")


# ---------------------------------------------------------------------------
# Environment safety
# ---------------------------------------------------------------------------

_PRODUCTION_ENV_VALUES = {"production", "prod"}
# "testing" is the value backend.config.Settings accepts; "test" would
# fail its Literal validation in subprocesses that load backend config.
_TEST_ENV_DEFAULTS = {
    "SENTINEL_ENVIRONMENT": "testing",
}


def _loopback_only(url: str) -> bool:
    from urllib.parse import urlparse

    host = urlparse(url).hostname or ""
    return host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", ""}


def assert_safe_test_environment(
    env: dict[str, str] | None = None,
    markers: set[str] | None = None,
) -> None:
    """Raise AssertionError if the environment looks like production.

    Called by the autouse guard fixture and directly by tests that verify
    the guard itself. `markers` carries the test's own marker names so
    intentionally integrated tests can opt in via
    ``requires_integrated_system``.
    """
    env = os.environ if env is None else env
    markers = markers or set()

    sentinel_env = env.get("SENTINEL_ENVIRONMENT", "").strip().lower()
    if sentinel_env in _PRODUCTION_ENV_VALUES and (
        env.get("SENTINEL_ALLOW_PROD_TESTS") != "1"
    ):
        raise AssertionError(
            f"refusing to run tests: SENTINEL_ENVIRONMENT={sentinel_env!r} "
            "looks like production. Set SENTINEL_ENVIRONMENT=test or "
            "SENTINEL_ALLOW_PROD_TESTS=1 only in an approved environment."
        )

    for var in ("SENTINEL_BASE_URL", "SENTINEL_API_URL", "SENTINEL_E2E_URL"):
        url = env.get(var, "").strip()
        if url and not _loopback_only(url) and "requires_integrated_system" not in markers:
            raise AssertionError(
                f"refusing to run tests: {var}={url!r} is not a loopback "
                "address. Non-loopback targets require the "
                "requires_integrated_system marker and an authorized "
                "environment."
            )


@pytest.fixture(autouse=True)
def _guard_against_production(request: pytest.FixtureRequest) -> Iterator[None]:
    """Fail closed if the process environment targets production."""
    marker_names = {m.name for m in request.node.iter_markers()}
    assert_safe_test_environment(markers=marker_names)
    yield


@pytest.fixture(autouse=True)
def _restore_environ() -> Iterator[None]:
    """Snapshot os.environ around every test (isolation)."""
    snapshot = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(snapshot)


@pytest.fixture(autouse=True)
def _test_env_defaults() -> Iterator[None]:
    """Apply safe test defaults without overriding explicit settings."""
    for key, value in _TEST_ENV_DEFAULTS.items():
        os.environ.setdefault(key, value)
    yield


# ---------------------------------------------------------------------------
# Deterministic seeds
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def test_seed() -> int:
    """Session-wide deterministic seed (SENTINEL_TEST_SEED, default 42)."""
    return int(os.environ.get("SENTINEL_TEST_SEED", "42"))


@pytest.fixture
def rng(test_seed: int) -> random.Random:
    """Function-scoped deterministic RNG derived from the session seed."""
    return random.Random(test_seed)


@pytest.fixture
def deterministic_uuid(test_seed: int) -> Callable[[str], uuid.UUID]:
    """Return a factory producing stable UUID5s for a given label."""

    def _make(label: str) -> uuid.UUID:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"sentinelai-x-test:{test_seed}:{label}")

    return _make


# ---------------------------------------------------------------------------
# Synthetic fixtures (builders live in tests/fixtures/synthetic.py)
# ---------------------------------------------------------------------------


@pytest.fixture
def synthetic_org(deterministic_uuid: Callable[[str], uuid.UUID]) -> dict:
    from fixtures.synthetic import make_organization

    return make_organization(org_id=deterministic_uuid("org"))


@pytest.fixture
def synthetic_agent(deterministic_uuid: Callable[[str], uuid.UUID]) -> dict:
    from fixtures.synthetic import make_agent_identity

    return make_agent_identity(
        agent_id=deterministic_uuid("agent"),
        org_id=deterministic_uuid("org"),
    )


@pytest.fixture
def synthetic_document(deterministic_uuid: Callable[[str], uuid.UUID]) -> dict:
    from fixtures.synthetic import make_document

    return make_document(doc_id=deterministic_uuid("doc"))


# ---------------------------------------------------------------------------
# Mock service fixtures — lazy imports keep collection dependency-free
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_backend():
    from mocks.mock_backend import MockBackendServices

    return MockBackendServices()


@pytest.fixture
def mock_identity():
    from mocks.mock_identity import MockIdentityService

    return MockIdentityService()


@pytest.fixture
def mock_authorization():
    from mocks.mock_authorization import MockAuthorizationService

    return MockAuthorizationService()


@pytest.fixture
def mock_approval():
    from mocks.mock_approval import MockApprovalService

    return MockApprovalService()


@pytest.fixture
def mock_mcp():
    from mocks.mock_mcp import MockMcpGateway

    return MockMcpGateway()


@pytest.fixture
def mock_inference():
    from mocks.mock_inference import MockInferenceService

    return MockInferenceService()


@pytest.fixture
def mock_behavioral():
    from mocks.mock_behavioral import MockBehavioralService

    return MockBehavioralService()


@pytest.fixture
def mock_graph():
    from mocks.mock_graph import MockGraphService

    return MockGraphService()


@pytest.fixture
def mock_xai():
    from mocks.mock_xai import MockXaiService

    return MockXaiService()


@pytest.fixture
def mock_rag():
    from mocks.mock_rag import MockRagService

    return MockRagService()


@pytest.fixture
def mock_privacy():
    from mocks.mock_privacy import MockPrivacyService

    return MockPrivacyService()


@pytest.fixture
def mock_vector_store():
    from mocks.mock_vector_db import MockVectorStore

    return MockVectorStore()


@pytest.fixture
def mock_event_bus():
    from mocks.mock_events import MockEventBus

    return MockEventBus()


@pytest.fixture
def mock_simulation():
    from mocks.mock_simulation import MockSimulationService

    return MockSimulationService()


@pytest.fixture
def mock_monitoring():
    from mocks.mock_monitoring import MockMonitoringService

    return MockMonitoringService()


# ---------------------------------------------------------------------------
# Resource cleanup registry
# ---------------------------------------------------------------------------


def _cleanup_registry_gen() -> Iterator[list[Callable[[], None]]]:
    """Collect cleanup callbacks; run in reverse order at teardown."""
    callbacks: list[Callable[[], None]] = []
    yield callbacks
    errors = []
    for callback in reversed(callbacks):
        try:
            callback()
        except Exception as exc:  # noqa: BLE001 - report all cleanup errors
            errors.append(exc)
    if errors:
        raise RuntimeError(f"cleanup failures: {errors}")


@pytest.fixture
def cleanup_registry() -> Iterator[list[Callable[[], None]]]:
    yield from _cleanup_registry_gen()


# ---------------------------------------------------------------------------
# Optional infrastructure availability probes (skip-with-reason helpers)
# ---------------------------------------------------------------------------


def docker_available() -> bool:
    try:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def gpu_available() -> bool:
    try:
        import torch  # type: ignore[import-not-found]

        return bool(torch.cuda.is_available())
    except ImportError:
        return False


requires_docker = pytest.mark.skipif(
    not docker_available(), reason="Docker daemon not available"
)
requires_gpu = pytest.mark.skipif(not gpu_available(), reason="CUDA GPU not available")


# ---------------------------------------------------------------------------
# Reporting: machine-readable run summary under tests/reports/
# ---------------------------------------------------------------------------

_SESSION_START = time.monotonic()


def pytest_sessionstart(session: pytest.Session) -> None:
    global _SESSION_START
    _SESSION_START = time.monotonic()


def _git_revision() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    stats = terminalreporter.stats

    def _count(outcome: str) -> int:
        return len(stats.get(outcome, []))

    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "revision": _git_revision(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "environment": os.environ.get("SENTINEL_ENVIRONMENT", "testing"),
        "seed": os.environ.get("SENTINEL_TEST_SEED", "42"),
        "passed": _count("passed"),
        "failed": _count("failed"),
        "skipped": _count("skipped"),
        "errors": _count("error"),
        "xfailed": _count("xfailed"),
        "xpassed": _count("xpassed"),
        "duration_seconds": round(time.monotonic() - _SESSION_START, 3),
    }
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        (REPORTS_DIR / "latest-run.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass  # reporting must never fail the suite
