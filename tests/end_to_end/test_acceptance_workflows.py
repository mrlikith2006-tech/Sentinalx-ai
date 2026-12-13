"""Full-system acceptance suite — 18 workflows (ACC-01..ACC-18).

Every test is gated on ``requires_integrated_system`` AND ``SENTINEL_E2E_URL``.
Until Claude Code implements each workflow against the assembled Phase 8
system, the test FAILS LOUDLY with the workflow contract — it can never be
mistaken for a pass, and mock execution is never substituted.

Execution (Claude Code, Phase 8):
    SENTINEL_E2E_URL=http://localhost:8080 \
    SENTINEL_E2E_TOKEN=<test-principal-token> \
    pytest tests/end_to_end/test_acceptance_workflows.py -v

See docs/developer/acceptance-test-instructions.md for the full runbook.
"""

from __future__ import annotations

import os

import pytest

from tests.end_to_end.acceptance_registry import BY_ID

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.requires_integrated_system,
    pytest.mark.skipif(
        not os.environ.get("SENTINEL_E2E_URL"),
        reason="no integrated system configured (set SENTINEL_E2E_URL in an "
        "authorized environment; acceptance suite executes in Phase 8)",
    ),
]

E2E_URL = os.environ.get("SENTINEL_E2E_URL", "").rstrip("/")


def _pending(workflow_id: str) -> None:
    """Loud failure until the real workflow is implemented for Phase 8."""
    w = BY_ID[workflow_id]
    pytest.fail(
        f"{workflow_id} '{w.title}' awaits Phase 8 implementation by "
        f"Claude Code. Contract: {w.objective} "
        f"Pass criteria: {'; '.join(w.pass_fail_criteria)}. "
        "Do not substitute mocks — implement against SENTINEL_E2E_URL."
    )


# ---------------------------------------------------------------- ACC-01


def test_acc_01_verified_session_dashboard() -> None:
    """Verified user session and dashboard access."""
    _pending("ACC-01")


# ---------------------------------------------------------------- ACC-02


def test_acc_02_agent_registration_lifecycle() -> None:
    """AI agent registration and lifecycle management."""
    _pending("ACC-02")


# ---------------------------------------------------------------- ACC-03


def test_acc_03_authorized_synthetic_request() -> None:
    """Independent authorization of an approved synthetic request."""
    _pending("ACC-03")


# ---------------------------------------------------------------- ACC-04


def test_acc_04_safe_denial() -> None:
    """Safe denial of a synthetic request lacking required permissions."""
    _pending("ACC-04")


# ---------------------------------------------------------------- ACC-05


def test_acc_05_human_approval_flow() -> None:
    """Human approval of an authorized fictional operation."""
    _pending("ACC-05")


# ---------------------------------------------------------------- ACC-06


def test_acc_06_ml_assessment_risk_aggregation() -> None:
    """Defensive ML assessment and central risk aggregation."""
    _pending("ACC-06")


# ---------------------------------------------------------------- ACC-07


def test_acc_07_behavioral_trust() -> None:
    """Behavioral assessment and agent trust metadata."""
    _pending("ACC-07")


# ---------------------------------------------------------------- ACC-08


def test_acc_08_graph_risk_visualization() -> None:
    """Graph risk assessment and visualization."""
    _pending("ACC-08")


# ---------------------------------------------------------------- ACC-09


def test_acc_09_mock_mcp_tool() -> None:
    """Approved mock MCP tool processing."""
    _pending("ACC-09")


# ---------------------------------------------------------------- ACC-10


def test_acc_10_authorized_rag_retrieval() -> None:
    """Authorized RAG retrieval with document integrity assessment."""
    _pending("ACC-10")


# ---------------------------------------------------------------- ACC-11


def test_acc_11_pii_detection_redaction() -> None:
    """Synthetic sensitive information detection and redaction."""
    _pending("ACC-11")


# ---------------------------------------------------------------- ACC-12


def test_acc_12_multimodal_document_assessment() -> None:
    """Multimodal document assessment."""
    _pending("ACC-12")


# ---------------------------------------------------------------- ACC-13


def test_acc_13_twin_simulation() -> None:
    """Security digital twin simulation execution."""
    _pending("ACC-13")


# ---------------------------------------------------------------- ACC-14


def test_acc_14_research_experiment_visualization() -> None:
    """Research experiment and benchmark visualization."""
    _pending("ACC-14")


# ---------------------------------------------------------------- ACC-15


def test_acc_15_event_publication_realtime() -> None:
    """Security event publication and real-time dashboard updates."""
    _pending("ACC-15")


# ---------------------------------------------------------------- ACC-16


def test_acc_16_audit_integrity() -> None:
    """Audit record creation and integrity verification."""
    _pending("ACC-16")


# ---------------------------------------------------------------- ACC-17


def test_acc_17_failure_safe_recovery() -> None:
    """Controlled local service failure and safe recovery."""
    _pending("ACC-17")


# ---------------------------------------------------------------- ACC-18


def test_acc_18_report_generation_export() -> None:
    """Authorized report generation and export."""
    _pending("ACC-18")
