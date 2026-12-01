"""Provenance, public metadata and licence policy tests."""
from __future__ import annotations

import pytest

from ml_engine.training.catalog import (
    CC_BY_NC_4_LICENSE,
    MIT_LICENSE,
    ApprovalStatus,
    LicensePolicy,
    PublicDatasetRegistry,
    default_catalog,
)
from ml_engine.training.schema import LicenseInfo, LicenseViolation, Purpose


def test_default_catalog_has_one_approved_synthetic_entry() -> None:
    catalog = default_catalog()
    approved = catalog.list(approval=ApprovalStatus.APPROVED)
    assert [entry.key for entry in approved] == ["synthetic-security-events"]
    entry = catalog.require_usable(
        "synthetic-security-events", purpose=Purpose.TRAINING
    )
    assert entry.license.license_id.startswith("LicenseRef-")
    assert entry.contains_adversarial_content is False


def test_public_benchmarks_are_metadata_only_not_training_approved() -> None:
    catalog = default_catalog()
    for key in ("jailbreakbench-behaviors", "xstest"):
        entry = catalog.get(key)
        assert entry.approval_status is ApprovalStatus.METADATA_ONLY
        assert entry.requires_manual_download is True
        assert entry.contains_adversarial_content is True
        with pytest.raises(LicenseViolation, match="not approved"):
            catalog.require_usable(key, purpose=Purpose.TRAINING)


def test_toxicchat_is_explicitly_prohibited() -> None:
    entry = default_catalog().get("toxicchat")
    assert entry.approval_status is ApprovalStatus.PROHIBITED
    assert entry.contains_sensitive_content is True
    assert entry.license.commercial_use_allowed is False
    assert "Do not ingest" in entry.notes[1]


def test_duplicate_catalog_registration_is_rejected() -> None:
    entry = default_catalog().get("xstest")
    with pytest.raises(ValueError, match="already registered"):
        PublicDatasetRegistry([entry, entry])


def test_mit_licence_passes_internal_training_policy() -> None:
    decision = LicensePolicy.default().validate(
        MIT_LICENSE, purpose=Purpose.TRAINING, redistribution=False
    )
    assert decision.approved is True
    assert "preserve the required attribution notice" in decision.obligations


def test_noncommercial_licence_blocks_commercial_use() -> None:
    decision = LicensePolicy.default().validate(
        CC_BY_NC_4_LICENSE, purpose=Purpose.COMMERCIAL, redistribution=False
    )
    assert decision.approved is False
    assert any("commercial" in reason for reason in decision.reasons)


def test_redistribution_requires_explicit_permission() -> None:
    licence = LicenseInfo(
        license_id="CC-BY-4.0",
        license_uri="https://creativecommons.org/licenses/by/4.0/",
        redistribution_allowed=False,
        commercial_use_allowed=True,
        attribution_required=True,
    )
    decision = LicensePolicy.default().validate(
        licence, purpose=Purpose.TRAINING, redistribution=True
    )
    assert decision.approved is False
    assert any("redistribution" in reason for reason in decision.reasons)


def test_unlisted_licence_is_rejected_by_default() -> None:
    licence = LicenseInfo(
        license_id="LicenseRef-Unknown-1.0",
        redistribution_allowed=True,
        commercial_use_allowed=True,
    )
    with pytest.raises(LicenseViolation, match="allowlist"):
        LicensePolicy.default().validate_or_raise(
            licence, purpose=Purpose.RESEARCH
        )
    decision = LicensePolicy(allow_unlisted=True).validate(
        licence, purpose=Purpose.RESEARCH
    )
    assert decision.approved is True


def test_catalog_summary_reports_availability_and_review_status() -> None:
    summary = default_catalog().summary()
    keys = {item["key"] for item in summary}
    assert keys == {
        "synthetic-security-events",
        "jailbreakbench-behaviors",
        "xstest",
        "toxicchat",
    }
    assert all("availability" in item for item in summary)
    assert all("license_review_status" in item for item in summary)
