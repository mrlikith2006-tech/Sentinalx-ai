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
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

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
    return host in {"localhost", "127.0.0.1", "::1"}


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
    if sentinel_env in _PRODUCTION_ENV_VALUES and (env.get("SENTINEL_ALLOW_PROD_TESTS") != "1"):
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
        if shutil.which("docker") is None:
            return False
        result = subprocess.run(
            [shutil.which("docker") or "docker", "info", "--format", "{{.ServerVersion}}"],
            check=False,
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


requires_docker = pytest.mark.skipif(not docker_available(), reason="Docker daemon not available")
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
        git = shutil.which("git")
        if git is None:
            return "unknown"
        return (
            subprocess.run(
                [git, "rev-parse", "--short", "HEAD"],
                check=False,
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            ).stdout.strip()
            or "unknown"
        )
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


# ---------------------------------------------------------------------------
# Phase 2 Zero Trust synthetic identity fixtures (authorization/security_regression)
# ---------------------------------------------------------------------------
#
# NOTE: these live in the ROOT conftest deliberately. pytest imports every
# conftest.py under the module name "conftest", so a second conftest.py in a
# subdirectory would shadow `from conftest import ...` for sibling modules.
# All identities, keys and tokens here are synthetic test fixtures.

ZT_ISSUER = "https://idp.synthetic-qa.test"
ZT_AUDIENCE = "sentinel-gateway-qa"
ZT_SERVICE_AUDIENCE = "sentinel-services-qa"
ZT_ORG = UUID("00000000-0000-4000-8000-0000000000a1")
ZT_ORG_B = UUID("00000000-0000-4000-8000-0000000000b2")

# Backwards/forwards-compatible aliases used by the authz test modules.
ISSUER = ZT_ISSUER
AUDIENCE = ZT_AUDIENCE
SERVICE_AUDIENCE = ZT_SERVICE_AUDIENCE
ORG = ZT_ORG
ORG_B = ZT_ORG_B

AGENT_SCOPES = frozenset(
    {
        "agents.register",
        "agents.lifecycle",
        "agents.suspend",
        "agents.credentials",
        "agents.read",
    }
)
PERMISSION_SCOPES = frozenset({"permissions.manage", "permissions.approve"})
POLICY_SCOPES = frozenset({"policy.propose", "policy.approve", "policy.activate", "policy.read"})
APPROVAL_SCOPES = frozenset({"approvals.request", "approvals.review"})


@dataclass
class Actor:
    """Structural principal for registry/manager/policy actor protocols."""

    subject_ref: UUID = field(default_factory=uuid.uuid4)
    organization_id: UUID = ZT_ORG
    principal_kind: str = "human"
    scopes: frozenset = field(default_factory=lambda: AGENT_SCOPES)
    agent_ref: UUID | None = None


def _public_jwk(private_key, kid: str) -> dict:
    import jwt

    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return jwk


def mint_token(
    private_key,
    *,
    kid="qa-k1",
    issuer=ZT_ISSUER,
    audience=ZT_AUDIENCE,
    typ="agent",
    sub=None,
    org=ZT_ORG,
    agent_ref=None,
    scopes=(),
    ttl=300,
    jti=None,
    extra_claims=None,
    omit=(),
):
    import jwt

    now = int(time.time())
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": str(sub or uuid.uuid4()),
        "org_id": str(org),
        "typ": typ,
        "iat": now,
        "exp": now + ttl,
        "nbf": now - 5,
        "jti": jti or uuid.uuid4().hex,
        "scope": " ".join(scopes),
    }
    if agent_ref is not None:
        claims["agent_ref"] = str(agent_ref)
    if extra_claims:
        claims.update(extra_claims)
    for key in omit:
        claims.pop(key, None)
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid, "typ": "JWT"})


@pytest.fixture(scope="session")
def rsa_private():
    from cryptography.hazmat.primitives.asymmetric import rsa

    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def jwks(rsa_private):
    from security.identity.authentication import StaticJwksProvider

    return StaticJwksProvider({"qa-k1": _public_jwk(rsa_private, "qa-k1")})


@pytest.fixture
def registry():
    from security.identity.agent_registry import AgentRegistry

    return AgentRegistry()


@pytest.fixture
def verifier(jwks, registry):
    from security.identity.authentication import OidcIdentityVerifier

    return OidcIdentityVerifier(
        issuer=ZT_ISSUER, audience=ZT_AUDIENCE, jwks=jwks, registry=registry
    )


@pytest.fixture
def human() -> Actor:
    return Actor()


@pytest.fixture
def human_b() -> Actor:
    return Actor(subject_ref=uuid.uuid4())


@pytest.fixture
def perm_admin() -> Actor:
    return Actor(scopes=PERMISSION_SCOPES)


@pytest.fixture
def perm_admin_b() -> Actor:
    return Actor(subject_ref=uuid.uuid4(), scopes=PERMISSION_SCOPES)


@pytest.fixture
def policy_proposer() -> Actor:
    return Actor(scopes=frozenset({"policy.propose"}))


@pytest.fixture
def policy_approver() -> Actor:
    return Actor(scopes=frozenset({"policy.approve"}))


@pytest.fixture
def policy_activator() -> Actor:
    return Actor(scopes=frozenset({"policy.activate"}))


@pytest.fixture
def approval_requester() -> Actor:
    return Actor(principal_kind="agent", scopes=frozenset({"approvals.request"}))


@pytest.fixture
def reviewer() -> Actor:
    return Actor(scopes=frozenset({"approvals.review"}))


@pytest.fixture
def reviewer_b() -> Actor:
    return Actor(subject_ref=uuid.uuid4(), scopes=frozenset({"approvals.review"}))


@pytest.fixture
def approval_admin() -> Actor:
    return Actor(scopes=frozenset({"approvals.admin"}))


async def register_active_agent(
    registry, actor, *, org=ZT_ORG, owner=None, capabilities=frozenset(), name="qa-agent"
):
    """Register + activate an agent; returns the AgentRecord."""
    from security.identity.agent_registry import AgentDraft

    draft = AgentDraft(
        organization_id=org,
        owner_ref=owner or actor.subject_ref,
        owner_kind="human",
        display_name=name,
        declared_capabilities=capabilities,
    )
    record = await registry.register(actor, draft)
    return await registry.activate(actor, record.agent_ref)
