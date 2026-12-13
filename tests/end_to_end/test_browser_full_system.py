"""Full-system browser tests — Phase 8 scope (Claude Code owns integration/).

These tests drive a real browser (Playwright via ``frontend/tests/e2e/run.mjs``)
against the *assembled* system at ``SENTINEL_E2E_URL`` — real backend, real
identity, real services, no route mocks. They are deliberately skipped until
genuine integration exists: the marker ``requires_integrated_system`` plus the
``SENTINEL_E2E_URL`` guard mean a green run can never be fabricated.

Phase 7 mock-mode coverage lives in ``frontend/tests/e2e/`` and is executed
by GitHub Copilot against the frontend dev server only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.requires_integrated_system,
    pytest.mark.skipif(
        not os.environ.get("SENTINEL_E2E_URL"),
        reason="no integrated system configured (set SENTINEL_E2E_URL in an "
        "authorized environment; assembled browser suite arrives with Phase 8)",
    ),
]

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
RUNNER = FRONTEND / "tests" / "e2e" / "run.mjs"


def _run_live_suite(suite: str, *extra: str) -> subprocess.CompletedProcess[str]:
    """Invoke the Playwright runner in live mode against SENTINEL_E2E_URL."""
    env = dict(os.environ)
    url = os.environ["SENTINEL_E2E_URL"]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node runtime not available for browser suite")
    return subprocess.run(
        [
            node,
            str(RUNNER),
            "--mode",
            "live",
            "--base-url",
            url,
            "--suite",
            suite,
            *extra,
        ],
        check=False,
        cwd=FRONTEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )


def test_live_browser_smoke() -> None:
    """Every app route renders against the assembled system (no mocks)."""
    completed = _run_live_suite("smoke", "--browser", "chrome")
    assert completed.returncode == 0, (
        "live browser smoke failed against SENTINEL_E2E_URL\n"
        f"stdout:\n{completed.stdout[-4000:]}\nstderr:\n{completed.stderr[-4000:]}"
    )


def test_live_browser_workflows() -> None:
    """Core user workflows against the assembled system (no mocks)."""
    completed = _run_live_suite("workflows", "--browser", "chrome")
    assert completed.returncode == 0, (
        "live browser workflows failed against SENTINEL_E2E_URL\n"
        f"stdout:\n{completed.stdout[-4000:]}\nstderr:\n{completed.stderr[-4000:]}"
    )


def test_runner_exists() -> None:
    """Guard: the browser harness must exist before Phase 8 relies on it."""
    assert RUNNER.is_file(), f"missing Playwright runner at {RUNNER}"
    assert (FRONTEND / "node_modules" / "playwright-core").is_dir()
