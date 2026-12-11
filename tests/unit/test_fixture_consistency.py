"""Fixture consistency tests — every builder is deterministic, synthetic,
and free of credential/payload material.

Iterates every public ``make_*`` builder across tests/fixtures/ and asserts
the shared invariants. This is the automated guard for the fixture
contract described in tests/fixtures/README.md.
"""

from __future__ import annotations

import importlib
import inspect
import json
import pkgutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixtures  # noqa: E402

pytestmark = [pytest.mark.unit]

FIXTURE_MODULES = ["synthetic", "assessments", "research"]

FORBIDDEN_SUBSTRINGS = (
    "PRIVATE KEY",
    "BEGIN RSA",
    "password",
    "secret=",
    "api_key=",
)


def _builders() -> dict[str, callable]:
    builders: dict[str, callable] = {}
    for mod_name in FIXTURE_MODULES:
        module = importlib.import_module(f"fixtures.{mod_name}")
        for name, fn in vars(module).items():
            if name.startswith("make_") and callable(fn):
                builders[f"{mod_name}.{name}"] = fn
    return builders


BUILDERS = _builders()


class TestBuilderInventory:
    def test_expected_builders_present(self) -> None:
        names = {k.split(".", 1)[1] for k in BUILDERS}
        expected = {
            # tenancy / identity
            "make_organization", "make_user", "make_virtual_agent",
            "make_agent_identity", "make_agent_permissions", "make_agent_session",
            "make_security_policy", "make_approval_request",
            # knowledge / audit / events
            "make_document", "make_knowledge_document", "make_audit_record",
            "make_security_event",
            # assessments
            "make_risk_assessment", "make_behavioral_assessment",
            "make_graph_assessment", "make_model_prediction",
            "make_model_explanation", "make_vector_result",
            "make_privacy_assessment", "make_redaction_result",
            # research
            "make_simulation_config", "make_benchmark_result",
            "make_experiment_metadata",
        }
        missing = expected - names
        assert not missing, f"missing fixture builders: {sorted(missing)}"


class TestDeterminism:
    @pytest.mark.parametrize("builder_name", sorted(BUILDERS))
    def test_builder_is_deterministic(self, builder_name: str) -> None:
        fn = BUILDERS[builder_name]
        first = fn()
        second = fn()
        assert first == second, f"{builder_name} produced different results across calls"


class TestSyntheticLabeling:
    @pytest.mark.parametrize("builder_name", sorted(BUILDERS))
    def test_result_marked_synthetic(self, builder_name: str) -> None:
        result = BUILDERS[builder_name]()
        assert isinstance(result, dict)
        assert result.get("synthetic") is True, (
            f"{builder_name} result lacks synthetic=True"
        )


class TestNoSensitiveMaterial:
    @pytest.mark.parametrize("builder_name", sorted(BUILDERS))
    def test_no_credentials_or_payloads(self, builder_name: str) -> None:
        result = BUILDERS[builder_name]()
        text = json.dumps(result, sort_keys=True)
        for needle in FORBIDDEN_SUBSTRINGS:
            assert needle not in text, (
                f"{builder_name} output contains forbidden material: {needle!r}"
            )

    def test_emails_use_example_domain(self) -> None:
        user = fixtures.synthetic.make_user()
        assert user["email"].endswith("@example.com")

    def test_event_has_no_payload_field(self) -> None:
        event = fixtures.synthetic.make_security_event()
        assert "payload" not in event
        assert "prompt" not in event
        assert "content" not in event
