"""Full-system smoke tests — Phase 8 scope (Claude Code owns integration/).

Everything in this directory is marked ``requires_integrated_system`` and
skips unless an integrated environment is explicitly configured via
``SENTINEL_E2E_URL`` (must be loopback or an authorized non-production
target). These are placeholders defining the *pattern*; real assembled
suites are authored during Phase 8 integration, not here.
"""

from __future__ import annotations

import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.requires_integrated_system,
    pytest.mark.skipif(
        not os.environ.get("SENTINEL_E2E_URL"),
        reason="no integrated system configured (set SENTINEL_E2E_URL in an "
        "authorized environment; assembled suite arrives with Phase 8)",
    ),
]


def test_integrated_system_health() -> None:
    """Placeholder: GET <SENTINEL_E2E_URL>/healthz returns 200."""
    pytest.fail(
        "Phase 8 integration suite not yet implemented — this test only "
        "runs when SENTINEL_E2E_URL is set and the assembled-system suite "
        "exists. See docs/agent_handoffs/phase_08_claude.md."
    )
