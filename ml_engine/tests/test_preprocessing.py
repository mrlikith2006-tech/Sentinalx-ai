"""End-to-end preprocessing pipeline tests using only synthetic fixtures."""
from __future__ import annotations

import json

import pytest

from ml_engine.tests.helpers import make_source, raw_record
from ml_engine.training.preprocessing import (
    PreprocessingPipeline,
    build_local_jsonl_source,
)
from ml_engine.training.quality import write_json_report, write_markdown_report
from ml_engine.training.schema import (
    DatasetError,
    LeakageError,
    LicenseInfo,
    LicenseViolation,
    PreprocessingConfig,
    SecurityCategory,
)
from ml_engine.training.synthetic import SyntheticSecurityEventSource
from ml_engine.training.versioning import manifest_digest


def test_synthetic_pipeline_produces_balanced_leakage_free_splits() -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    assert result.manifest.record_count == 72
    assert result.manifest.split_counts == {"train": 48, "validation": 12, "test": 12}
    assert result.leakage.clean is True
    assert result.quality.accepted_records == 72
    assert result.quality.duplicates_removed == 0
    for name in ("train", "validation", "test"):
        labels = {record.label for record in result.split(name)}
        assert labels == set(SecurityCategory)
    assert all(record.token_count > 0 for record in result.train)
    assert all(len(record.features.hashed) == 256 for record in result.train)


def test_pipeline_is_reproducible_for_the_same_seed() -> None:
    first = PreprocessingPipeline(PreprocessingConfig(seed=99)).run(
        SyntheticSecurityEventSource()
    )
    second = PreprocessingPipeline(PreprocessingConfig(seed=99)).run(
        SyntheticSecurityEventSource()
    )
    for name in ("train", "validation", "test"):
        assert [item.record_id for item in first.split(name)] == [
            item.record_id for item in second.split(name)
        ]
    assert first.manifest.content_hash == second.manifest.content_hash
    assert manifest_digest(first.manifest) == manifest_digest(second.manifest)


def test_missing_text_is_dropped_and_reported() -> None:
    records = [raw_record(index) for index in range(10)]
    records[0].pop("text")
    source = make_source(records)
    result = PreprocessingPipeline(PreprocessingConfig(min_records=1)).run(source)
    assert result.counters.input_records == 10
    assert result.counters.dropped_by_reason["missing_text"] == 1
    assert result.counters.accepted_records == 9


def test_missing_label_becomes_unknown() -> None:
    records = [raw_record(index) for index in range(6)]
    records[0].pop("label")
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1, missing_label="unknown")
    ).run(make_source(records))
    accepted = result.train + result.validation + result.test
    assert any(record.label is SecurityCategory.UNKNOWN for record in accepted)
    assert result.counters.missing_values["label"] == 1


def test_invalid_label_can_drop_or_become_unknown() -> None:
    records = [raw_record(index) for index in range(7)]
    records[0]["label"] = "not-a-real-category"
    dropped = PreprocessingPipeline(
        PreprocessingConfig(min_records=1, invalid_label="drop")
    ).run(make_source(records))
    assert dropped.counters.dropped_by_reason["invalid_label"] == 1
    assert dropped.counters.accepted_records == 6

    unknown = PreprocessingPipeline(
        PreprocessingConfig(min_records=1, invalid_label="unknown")
    ).run(make_source(records))
    assert any(
        record.label is SecurityCategory.UNKNOWN
        for record in unknown.split("train")
    )


def test_duplicate_text_is_removed_and_label_conflict_is_recorded() -> None:
    records = [raw_record(index) for index in range(6)]
    records[1]["text"] = records[0]["text"]
    records[1]["label"] = "privacy_risk"
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records))
    assert result.counters.duplicates_removed == 1
    assert result.counters.label_conflicts == 1
    assert result.quality.label_conflicts == 1


def test_sensitive_text_is_redacted_before_retention() -> None:
    records = [raw_record(index) for index in range(6)]
    records[0]["text"] = "abstract event with contact user@example.test"
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records))
    processed = [
        record
        for record in result.train + result.validation + result.test
        if record.record_id == records[0]["record_id"]
    ]
    assert len(processed) == 1
    assert "user@example.test" not in processed[0].text
    assert processed[0].redactions >= 1
    assert result.counters.redactions >= 1


def test_group_overlap_in_stratified_split_is_a_hard_failure() -> None:
    records = [raw_record(index, group="shared-group") for index in range(3)]
    source = make_source(records)
    with pytest.raises(LeakageError, match="group_overlap"):
        PreprocessingPipeline(
            PreprocessingConfig(
                min_records=3,
                split_strategy="stratified",
                enforce_leakage_free=True,
            )
        ).run(source)


def test_group_overlap_can_be_explicitly_allowed() -> None:
    records = [raw_record(index, group="shared-group") for index in range(3)]
    result = PreprocessingPipeline(
        PreprocessingConfig(
            min_records=3,
            split_strategy="stratified",
            allow_group_overlap=True,
        )
    ).run(make_source(records))
    assert result.leakage.clean is True
    assert any("group overlap" in warning for warning in result.leakage.warnings)


def test_unapproved_licence_is_rejected_before_ingestion() -> None:
    licence = LicenseInfo(
        license_id="LicenseRef-Not-Approved",
        redistribution_allowed=False,
        commercial_use_allowed=False,
    )
    with pytest.raises(LicenseViolation, match="allowlist"):
        PreprocessingPipeline(PreprocessingConfig(min_records=1)).run(
            make_source([raw_record(0)], license_info=licence)
        )


def test_manifest_reference_excludes_text_and_records_provenance() -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    reference = result.manifest.research_reference.model_dump(mode="json")
    assert "text" not in reference
    assert reference["dataset_id"] == "synthetic-security-events"
    assert reference["label_taxonomy"] == "security-category-v1"
    assert reference["record_count"] == 72
    assert result.manifest.provenance.transformations


def test_quality_report_can_be_written_without_raw_text() -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    sample_text = result.train[0].text
    markdown = result.quality.to_markdown()
    assert sample_text not in markdown
    assert "Leakage clean: True" in markdown
    assert "synthetic-security-events" in markdown


def test_quality_json_and_markdown_files_are_written(tmp_path) -> None:
    result = PreprocessingPipeline().run(SyntheticSecurityEventSource())
    json_path = write_json_report(result.quality, tmp_path / "quality.json")
    md_path = write_markdown_report(result.quality, tmp_path / "quality.md")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["accepted_records"] == 72
    assert md_path.read_text(encoding="utf-8").startswith("# Dataset quality report")


def test_temporal_pipeline_requires_timestamps() -> None:
    records = [raw_record(index) for index in range(8)]
    records[0].pop("event_time")
    with pytest.raises(ValueError, match="requires event_time"):
        PreprocessingPipeline(
            PreprocessingConfig(min_records=1, split_strategy="temporal")
        ).run(make_source(records))


def test_group_temporal_pipeline_is_leakage_free_on_synthetic_dataset() -> None:
    result = PreprocessingPipeline(
        PreprocessingConfig(split_strategy="group_temporal")
    ).run(SyntheticSecurityEventSource())
    assert result.leakage.clean is True
    assert sum(result.manifest.split_counts.values()) == 72
    group_sets = {
        name: {record.group_id for record in result.split(name)}
        for name in ("train", "validation", "test")
    }
    assert not (group_sets["train"] & group_sets["validation"])
    assert not (group_sets["train"] & group_sets["test"])
    assert not (group_sets["validation"] & group_sets["test"])
    assert max(record.event_time for record in result.train) < min(
        record.event_time for record in result.validation
    )
    assert max(record.event_time for record in result.validation) < min(
        record.event_time for record in result.test
    )


def test_unknown_fields_are_counted_or_rejected() -> None:
    records = [raw_record(index) for index in range(7)]
    for record in records:
        record["unexpected_column"] = "ignored"
    ignored = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records))
    assert ignored.counters.unknown_fields_ignored == 7

    with pytest.raises(DatasetError, match="minimum"):
        PreprocessingPipeline(
            PreprocessingConfig(min_records=7, unknown_fields="error")
        ).run(make_source(records))


def test_long_text_is_truncated_and_counted() -> None:
    records = [raw_record(index) for index in range(6)]
    records[0]["text"] = "alpha " * 100
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1, max_text_chars=40)
    ).run(make_source(records))
    assert result.counters.truncated_records == 1
    processed = next(
        record
        for record in result.train + result.validation + result.test
        if record.record_id == records[0]["record_id"]
    )
    assert len(processed.text) <= 40
    assert processed.truncated is True


def test_missing_record_id_is_generated_deterministically() -> None:
    records = [raw_record(index) for index in range(6)]
    records[0].pop("record_id")
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records))
    generated = [
        record
        for record in result.train + result.validation + result.test
        if record.record_id.startswith("test-source-")
    ]
    assert len(generated) == 1
    assert result.counters.missing_values["record_id"] == 1


def test_record_source_id_cannot_spoof_provenance() -> None:
    records = [raw_record(index) for index in range(6)]
    for index, record in enumerate(records):
        record["source_id"] = f"spoofed-{index}"
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(make_source(records))
    assert {record.source_id for record in result.train} == {"test-source"}


def test_local_jsonl_source_has_explicit_licence_and_provenance(tmp_path) -> None:
    path = tmp_path / "local.jsonl"
    path.write_text(
        "\n".join(json.dumps(raw_record(index)) for index in range(6)) + "\n",
        encoding="utf-8",
    )
    source = build_local_jsonl_source(
        path,
        license_id="MIT",
        license_uri="https://opensource.org/license/mit",
        redistribution_allowed=True,
        commercial_use_allowed=True,
    )
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1)
    ).run(source)
    assert result.source.source_id == "local-jsonl"
    assert result.manifest.provenance.license.license_id == "MIT"


def test_redaction_disabled_keeps_text_but_is_explicit() -> None:
    records = [raw_record(index) for index in range(6)]
    records[0]["text"] = "contact user@example.test"
    result = PreprocessingPipeline(
        PreprocessingConfig(min_records=1, redact_sensitive=False)
    ).run(make_source(records))
    processed = next(
        record
        for record in result.train + result.validation + result.test
        if record.record_id == records[0]["record_id"]
    )
    assert "user@example.test" in processed.text
    assert processed.redactions == 0
