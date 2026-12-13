"""Validate the committed contract compatibility matrix artifact."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = [pytest.mark.contract]

MATRIX_PATH = Path(__file__).parent / "compatibility_matrix.yaml"

VALID_STATUSES = {"compatible", "incompatible", "unverified", "placeholder"}
OWNERS = {"Codex", "Devin", "DeepSeek", "Qwen", "Cline", "OpenCode",
          "Copilot", "Claude Code", "n/a", "all"}
REQUIRED_FIELDS = {
    "provider", "provider_agent", "consumer", "consumer_agent",
    "interface", "contract_version", "expected", "actual",
    "status", "blocking_issue",
}


@pytest.fixture(scope="module")
def matrix() -> dict:
    assert MATRIX_PATH.exists(), "compatibility_matrix.yaml missing — run build_matrix.py"
    return yaml.safe_load(MATRIX_PATH.read_text(encoding="utf-8"))


class TestMatrixStructure:
    def test_schema_version(self, matrix):
        assert matrix["schema"] == "sentinelai-x/contract-compatibility-matrix/1"

    def test_entries_nonempty(self, matrix):
        assert len(matrix["entries"]) >= 8

    def test_required_fields_present(self, matrix):
        for i, e in enumerate(matrix["entries"]):
            missing = REQUIRED_FIELDS - set(e)
            assert not missing, f"entry {i} missing {missing}"

    def test_statuses_valid(self, matrix):
        for e in matrix["entries"]:
            assert e["status"] in VALID_STATUSES, e["status"]

    def test_owners_valid(self, matrix):
        for e in matrix["entries"]:
            assert e["provider_agent"] in OWNERS, e["provider_agent"]
            assert e["consumer_agent"] in OWNERS, e["consumer_agent"]

    def test_incompatible_entries_have_blocking_issue(self, matrix):
        for e in matrix["entries"]:
            if e["status"] == "incompatible":
                assert e["blocking_issue"], "incompatible entry lacks blocking_issue"
                assert "D-CONTRACT" in e["blocking_issue"] or "O-" in e["blocking_issue"]

    def test_placeholder_entries_identified(self, matrix):
        placeholders = [e for e in matrix["entries"] if e["status"] == "placeholder"]
        assert placeholders, "expected at least the integration placeholder entry"

    def test_no_silent_contract_edits(self, matrix):
        """Matrix must not claim compatibility where a pinned test
        documents divergence — cross-check the two known incompatibles."""
        statuses = {(e["provider"], e["consumer"]): e["status"]
                    for e in matrix["entries"]}
        assert statuses.get(("backend", "security")) == "incompatible"
        assert statuses.get(("backend", "digital_twin")) == "incompatible"

    def test_matrix_covers_all_owned_services(self, matrix):
        agents = {e["provider_agent"] for e in matrix["entries"]} | \
                 {e["consumer_agent"] for e in matrix["entries"]}
        for owner in ("Codex", "Devin", "DeepSeek", "Qwen", "Cline",
                      "OpenCode", "Claude Code"):
            assert owner in agents, f"{owner} absent from matrix"
