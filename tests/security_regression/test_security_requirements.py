"""Contract tests for the centralized security requirements registry.

Validates SR-01..SR-28 completeness: every requirement has a description,
module, expected behavior, valid severity, remediation owner, and at least
one verification path (pytest targets or documented external evidence).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.security_regression.requirements_registry import (
    MANDATORY,
    REQUIREMENTS,
    SEVERITIES,
)

pytestmark = [pytest.mark.integration]

ROOT = Path(__file__).resolve().parents[2]


def test_exactly_28_requirements():
    ids = [r.req_id for r in REQUIREMENTS]
    assert ids == [f"SR-{i:02d}" for i in range(1, 29)]


def test_all_mandatory_have_verification():
    for r in MANDATORY:
        assert r.test_targets or r.external_evidence, (
            f"{r.req_id} has no verification path")


def test_targets_exist_on_disk():
    for r in REQUIREMENTS:
        for target in r.test_targets:
            assert (ROOT / target).exists(), (
                f"{r.req_id}: missing target {target}")


def test_fields_complete_and_severity_valid():
    for r in REQUIREMENTS:
        assert r.description and r.module and r.expected_behavior
        assert r.severity_if_failed in SEVERITIES, r.req_id
        assert r.remediation_owner, r.req_id


def test_external_evidence_is_documented():
    for r in REQUIREMENTS:
        if not r.test_targets:
            assert r.external_evidence, r.req_id
            # Referenced evidence docs must exist.
            for token in r.external_evidence.replace(",", " ").split():
                if token.endswith(".md"):
                    assert (ROOT / "docs" / "developer" / token).exists() or \
                           (ROOT / token).exists(), (r.req_id, token)
