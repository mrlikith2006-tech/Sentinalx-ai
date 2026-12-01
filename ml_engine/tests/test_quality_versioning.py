"""Quality reporting, content addressing, bundle export and tamper checks."""
from __future__ import annotations

import json

import pytest

from ml_engine.tests.helpers import make_source, raw_record
from ml_engine.training.preprocessing import PreprocessingPipeline
from ml_engine.training.quality import analyze_class_balance
from ml_engine.training.schema import (
    LicenseInfo,
    LicenseViolation,
    PreprocessingConfig,
    SecurityCategory,
    bump_version,
)
from ml_engine.training.synthetic import SyntheticSecurityEventSource
from ml_engine.training.versioning import (
    read_manifest,
    reference_json,
    verify_bundle,
    write_bundle,
)


def test_class_balance_reports_ratio_weights_and_warnings() -> None:
    report = analyze_class_balance(
        [SecurityCategory.BENIGN] * 20 + [SecurityCategory.UNKNOWN] * 2
    )
    assert report.total == 22
    assert report.imbalance_ratio == 10.0
    assert report.majority_label is SecurityCategory.BENIGN
    assert report.minority_label is SecurityCategory.UNKNOWN
    assert any("imbalance" in warning for warning in report.warnings)
    assert set(report.class_weights) == {"BENIGN", "UNKNOWN"}
    assert sum(
        item.count for item in report.counts
    ) == 22


def test_bundle_export_has_manifest_quality_and_checksums(tmp_path) -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    bundle = write_bundle(
        tmp_path / "bundle",
        manifest=result.manifest,
        splits=result.splits,
        quality=result.quality,
        include_text=True,
    )
    assert (bundle.directory / "manifest.json").is_file()
    assert (bundle.directory / "quality_report.json").is_file()
    assert (bundle.directory / "quality_report.md").is_file()
    assert (bundle.directory / "checksums.json").is_file()
    for name in ("train", "validation", "test"):
        assert (bundle.directory / f"{name}.jsonl").is_file()
    verification = verify_bundle(bundle.directory)
    assert verification["ok"] is True
    manifest = read_manifest(bundle.directory)
    assert manifest.content_hash == result.manifest.content_hash
    assert manifest.split_counts == result.manifest.split_counts


def test_bundle_can_export_features_without_text(tmp_path) -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    bundle = write_bundle(
        tmp_path / "metadata-only",
        manifest=result.manifest,
        splits=result.splits,
        quality=result.quality,
        include_text=False,
    )
    line = (bundle.directory / "train.jsonl").read_text(encoding="utf-8").splitlines()[0]
    payload = json.loads(line)
    assert "text" not in payload
    assert "features" in payload
    assert payload["content_hash"].startswith("sha256:")
    assert verify_bundle(bundle.directory)["ok"] is True


def test_text_export_requires_redistribution_permission(tmp_path) -> None:
    licence = LicenseInfo(
        license_id="CC-BY-4.0",
        license_uri="https://creativecommons.org/licenses/by/4.0/",
        redistribution_allowed=False,
        commercial_use_allowed=True,
        attribution_required=True,
    )
    records = [raw_record(index) for index in range(6)]
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records, license_info=licence))
    with pytest.raises(LicenseViolation, match="redistribution"):
        write_bundle(
            tmp_path / "blocked",
            manifest=result.manifest,
            splits=result.splits,
            quality=result.quality,
            include_text=True,
        )
    metadata_bundle = write_bundle(
        tmp_path / "allowed-metadata",
        manifest=result.manifest,
        splits=result.splits,
        quality=result.quality,
        include_text=False,
    )
    assert verify_bundle(metadata_bundle.directory)["ok"] is True


def test_bundle_verification_detects_tampering(tmp_path) -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    bundle = write_bundle(
        tmp_path / "tamper",
        manifest=result.manifest,
        splits=result.splits,
        quality=result.quality,
        include_text=True,
    )
    path = bundle.directory / "test.jsonl"
    original = path.read_text(encoding="utf-8")
    path.write_text(original.replace('"label": "BENIGN"', '"label": "UNKNOWN"', 1), encoding="utf-8")
    verification = verify_bundle(bundle.directory)
    assert verification["ok"] is False
    assert any("checksum mismatch" in error for error in verification["errors"])


def test_research_reference_json_has_no_content(tmp_path) -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    payload = json.loads(reference_json(result.manifest))
    assert "text" not in payload
    assert payload["dataset_id"] == result.manifest.dataset_id
    assert payload["content_hash"] == result.manifest.content_hash


def test_version_bump_is_semantic() -> None:
    assert bump_version("1.2.3") == "1.2.4"
    assert bump_version("1.2.3", part="minor") == "1.3.0"
    assert bump_version("1.2.3", part="major") == "2.0.0"
