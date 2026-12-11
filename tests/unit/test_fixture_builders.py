"""Unit tests for synthetic fixture builders and framework mocks."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.synthetic import (  # noqa: E402
    make_agent_identity,
    make_document,
    make_organization,
    make_security_event,
)

pytestmark = pytest.mark.unit


class TestSyntheticBuilders:
    def test_organization_shape(self, synthetic_org: dict) -> None:
        assert synthetic_org["synthetic"] is True
        assert synthetic_org["organization_id"]
        assert synthetic_org["status"] == "active"

    def test_agent_identity_shape(self, synthetic_agent: dict) -> None:
        assert synthetic_agent["principal_kind"] == "agent"
        assert synthetic_agent["session_valid"] is True
        assert "inference.submit" in synthetic_agent["scopes"]
        # No credential material — only an opaque reference.
        assert "credential_ref" in synthetic_agent
        assert "PRIVATE KEY" not in str(synthetic_agent)

    def test_document_shape(self, synthetic_document: dict) -> None:
        assert synthetic_document["synthetic"] is True
        assert len(synthetic_document["content_sha256"]) == 64
        assert "not real data" in synthetic_document["content"]

    def test_security_event_shape(self) -> None:
        event = make_security_event(kind="authorization.denied")
        assert event["schema_version"] == "1.0.0"
        assert event["producer"] == "tests.fixtures.synthetic"
        assert "payload" not in event  # metadata only, per contract


class TestCleanupRegistry:
    def test_cleanup_runs_in_reverse_order(self) -> None:
        from conftest import _cleanup_registry_gen

        gen = _cleanup_registry_gen()
        callbacks = next(gen)
        order: list[str] = []
        callbacks.append(lambda: order.append("first"))
        callbacks.append(lambda: order.append("second"))
        with pytest.raises(StopIteration):
            next(gen)
        assert order == ["second", "first"]

    def test_cleanup_error_surfaces(self) -> None:
        from conftest import _cleanup_registry_gen

        gen = _cleanup_registry_gen()
        callbacks = next(gen)
        callbacks.append(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError, match="cleanup failures"):
            next(gen)


class TestFixturesAreDeterministic:
    def test_org_id_stable_across_calls(self, deterministic_uuid) -> None:
        assert deterministic_uuid("org") == deterministic_uuid("org")

    def test_document_digest_stable(self, deterministic_uuid) -> None:
        d1 = make_document(doc_id=deterministic_uuid("doc"))
        d2 = make_document(doc_id=deterministic_uuid("doc"))
        assert d1["content_sha256"] == d2["content_sha256"]
