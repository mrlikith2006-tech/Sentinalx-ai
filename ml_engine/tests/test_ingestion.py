"""Local ingestion adapter tests; all fixtures are synthetic."""
from __future__ import annotations

import json

import pytest

from ml_engine.tests.helpers import make_source, raw_record
from ml_engine.training.normalization import redact_sensitive
from ml_engine.training.sources import (
    CsvDatasetSource,
    IngestionError,
    JsonlDatasetSource,
)
from ml_engine.training.synthetic import SyntheticSecurityEventSource


def _metadata():
    return make_source([]).metadata


def test_jsonl_source_reads_objects(tmp_path) -> None:
    path = tmp_path / "records.jsonl"
    rows = [raw_record(1), raw_record(2)]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    source = JsonlDatasetSource(path, _metadata())
    assert [row["record_id"] for row in source.iter_records()] == [
        "fixture-0001",
        "fixture-0002",
    ]


def test_jsonl_source_rejects_invalid_json_with_line_number(tmp_path) -> None:
    path = tmp_path / "records.jsonl"
    path.write_text('{"record_id": "one"}\nnot-json\n', encoding="utf-8")
    source = JsonlDatasetSource(path, _metadata())
    with pytest.raises(IngestionError, match=":2: invalid JSON"):
        list(source.iter_records())


def test_jsonl_source_rejects_non_object(tmp_path) -> None:
    path = tmp_path / "records.jsonl"
    path.write_text("[]\n", encoding="utf-8")
    source = JsonlDatasetSource(path, _metadata())
    with pytest.raises(IngestionError, match="expected a JSON object"):
        list(source.iter_records())


def test_csv_source_maps_columns_and_reports_missing_mapping(tmp_path) -> None:
    path = tmp_path / "records.csv"
    path.write_text(
        "id,body,category\n1,abstract event,benign\n2,another event,unknown\n",
        encoding="utf-8",
    )
    source = CsvDatasetSource(
        path,
        _metadata(),
        field_map={"record_id": "id", "text": "body", "label": "category"},
    )
    rows = list(source.iter_records())
    assert rows[0]["record_id"] == "1"
    assert rows[0]["text"] == "abstract event"
    assert rows[1]["label"] == "unknown"

    bad = CsvDatasetSource(path, _metadata(), field_map={"text": "missing"})
    with pytest.raises(IngestionError, match="mapped column"):
        list(bad.iter_records())


def test_synthetic_source_has_balanced_taxonomy_and_groups() -> None:
    source = SyntheticSecurityEventSource()
    records = list(source.iter_records())
    assert len(records) == 72
    assert source.metadata.record_count_hint == 72
    counts: dict[str, int] = {}
    for record in records:
        counts[record["label"]] = counts.get(record["label"], 0) + 1
    assert len(counts) == 6
    assert set(counts.values()) == {12}
    assert len({record["group_id"] for record in records}) == 36
    assert source.metadata.provenance.source_type == "synthetic"
    assert source.metadata.provenance.license.license_id.startswith("LicenseRef-")


def test_synthetic_texts_have_no_detectable_common_secrets_or_identifiers() -> None:
    source = SyntheticSecurityEventSource()
    for record in source.iter_records():
        result = redact_sensitive(record["text"])
        assert result.total == 0, (record["record_id"], result.counts)
