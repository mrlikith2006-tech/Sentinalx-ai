"""Validate the integration suite registry against the actual test files.

Every suite in suite_registry.py must point at a real file, every mode must
be known, every boundary pair INT-01..INT-21 must be covered exactly once,
and Phase 8 suites must be gated (marked requires_integrated_system).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.suite_registry import SUITES, VALID_MODES

pytestmark = [pytest.mark.integration]

HERE = Path(__file__).parent


def test_all_21_pairs_covered_once():
    ids = [s["id"] for s in SUITES if s["id"].startswith("INT-")
           and not s["id"].startswith("INT-P8")]
    assert sorted(ids) == [f"INT-{i:02d}" for i in range(1, 22)]


def test_files_exist_and_modes_valid(self= None):
    for suite in SUITES:
        assert suite["mode"] in VALID_MODES, suite["id"]
        path = HERE / suite["file"]
        assert path.is_file(), f"{suite['id']}: missing {suite['file']}"


def test_phase8_suites_gated():
    p8 = [s for s in SUITES if s["mode"] == "phase8-pending"]
    assert len(p8) >= 5
    for suite in p8:
        assert suite["file"] == "test_phase8_boundaries.py"
    # The phase8 file itself must carry the marker.
    text = (HERE / "test_phase8_boundaries.py").read_text(encoding="utf-8")
    assert "requires_integrated_system" in text
    assert "SENTINEL_E2E_URL" in text


def test_every_suite_has_owners_and_notes():
    for suite in SUITES:
        assert suite["owners"], suite["id"]
        assert suite["notes"], suite["id"]
        assert suite["pair"], suite["id"]


def test_mock_boundaries_are_labeled_in_files(self=None):
    """Files hosting mock-boundary suites must label mock usage."""
    mock_files = {s["file"] for s in SUITES if s["mode"] == "mock-boundary"}
    for name in mock_files:
        text = (HERE / name).read_text(encoding="utf-8").lower()
        assert "mock" in text, f"{name} lacks mock labeling"
