"""Structural guard for the acceptance workflow registry.

Runs WITHOUT an integrated system — it only validates that the 18 workflow
contracts are complete and well-formed. The workflow tests themselves are
in test_acceptance_workflows.py (gated on SENTINEL_E2E_URL).
"""

from __future__ import annotations

import pytest

from tests.end_to_end.acceptance_registry import WORKFLOWS

pytestmark = [pytest.mark.integration]


def test_registry_covers_all_18_workflows() -> None:
    ids = sorted(w.workflow_id for w in WORKFLOWS)
    assert ids == [f"ACC-{i:02d}" for i in range(1, 19)]


def test_every_workflow_contract_is_complete() -> None:
    for w in WORKFLOWS:
        assert w.title and w.objective
        assert w.required_services, w.workflow_id
        assert w.required_fixtures, w.workflow_id
        assert w.initial_state, w.workflow_id
        assert w.expected_application_behavior, w.workflow_id
        assert w.expected_authorization_outcome, w.workflow_id
        assert w.expected_audit_metadata, w.workflow_id
        assert w.expected_ui_outcome, w.workflow_id
        assert w.cleanup, w.workflow_id
        assert len(w.pass_fail_criteria) >= 3, w.workflow_id
