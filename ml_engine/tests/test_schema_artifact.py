"""Validate the published JSON Schema artifact against canonical records."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from ml_engine.training.schema import SecurityCategory
from ml_engine.training.synthetic import (
    synthetic_records,
    synthetic_source_metadata,
)

SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "training"
    / "dataset_schema_v1.json"
)


def _schema() -> dict[str, object]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _validator() -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(
        _schema(), format_checker=jsonschema.FormatChecker()
    )


def _canonical_record(index: int = 0) -> dict[str, object]:
    source_id = synthetic_source_metadata().source_id
    return {**synthetic_records()[index], "source_id": source_id}


def test_schema_artifact_matches_the_closed_taxonomy() -> None:
    schema = _schema()
    assert schema["$id"].endswith(":1.0.0")
    assert set(schema["$defs"]["SecurityCategory"]["enum"]) == set(
        SecurityCategory.values()
    )


def test_schema_artifact_validates_all_synthetic_records() -> None:
    validator = _validator()
    records = synthetic_records()
    source_id = synthetic_source_metadata().source_id
    assert len(records) == 72
    for record in records:
        validator.validate({**record, "source_id": source_id})


def test_schema_artifact_rejects_unknown_label_and_extra_field() -> None:
    validator = _validator()
    record = _canonical_record()
    record["label"] = "NOT_A_CATEGORY"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)

    record = _canonical_record()
    record["unexpected"] = "must be rejected"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)


def test_schema_artifact_rejects_missing_text_and_oversized_metadata() -> None:
    validator = _validator()
    record = _canonical_record()
    record.pop("text")
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)

    record = _canonical_record()
    record["metadata"] = {f"field_{index:02d}": "value" for index in range(33)}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)
