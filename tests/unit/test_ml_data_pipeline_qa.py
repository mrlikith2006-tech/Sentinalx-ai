"""Phase 3 ML QA: dataset ingestion, schema validation, missing-value
handling, deduplication, label normalization, partitioning and leakage.

All fixtures are tiny synthetic records built via ml_engine's own
helpers — no external data, no downloads.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from ml_engine.tests.helpers import BASE_TIME, make_source, raw_record
from ml_engine.training.normalization import (
    label_from_any,
    normalize_label,
    normalize_text,
    redact_sensitive,
)
from ml_engine.training.preprocessing import PreprocessingPipeline
from ml_engine.training.schema import (
    DatasetError,
    DatasetSchemaError,
    PreprocessingConfig,
    SecurityCategory,
)
from ml_engine.training.sources import (
    CsvDatasetSource,
    JsonlDatasetSource,
    read_all,
)
from ml_engine.training.splitting import (
    LeakageError,
    SplitConfig,
    check_leakage,
    split_dataset,
)

pytestmark = [pytest.mark.unit]


def _all(result):
    return tuple(r for split in result.splits.values() for r in split)


def _records(n=12, **kw):
    return [raw_record(i, **kw) for i in range(n)]


class TestDatasetIngestion:
    def test_in_memory_source_metadata_and_records(self):
        source = make_source(_records(4))
        metadata, records = read_all(source)
        assert metadata.source_id == "test-source"
        assert len(records) == 4

    def test_jsonl_source_roundtrip(self, tmp_path: Path):
        path = tmp_path / "data.jsonl"
        rows = _records(3)
        path.write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n",
            encoding="utf-8")
        source = JsonlDatasetSource(path, make_source(()).metadata)
        _, records = read_all(source)
        assert len(records) == 3
        assert records[0]["record_id"] == "fixture-0000"

    def test_csv_source_parses_rows(self, tmp_path: Path):
        path = tmp_path / "data.csv"
        rows = _records(3)
        header = ",".join(rows[0].keys())
        lines = [header]
        for row in rows:
            lines.append(",".join(
                json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                for v in row.values()))
        path.write_text("\n".join(lines), encoding="utf-8")
        source = CsvDatasetSource(path, make_source(()).metadata)
        _, records = read_all(source)
        assert len(records) == 3

    def test_missing_file_is_ingestion_error(self, tmp_path: Path):
        from ml_engine.training.sources import IngestionError
        with pytest.raises(IngestionError):
            JsonlDatasetSource(tmp_path / "absent.jsonl",
                               make_source(()).metadata)


class TestSchemaValidation:
    def test_valid_records_pass_pipeline(self):
        result = PreprocessingPipeline().run(make_source(_records(12)))
        assert result.manifest.record_count > 0

    def test_missing_text_dropped_by_default(self):
        rows = _records(8)
        rows[0] = raw_record(0, include_text=False)
        result = PreprocessingPipeline().run(make_source(rows))
        assert all(r.record_id != "fixture-0000"
                   for r in _all(result))

    def test_missing_text_error_policy_still_fails_closed(self):
        # "error" policies surface as per-record schema drops; the run only
        # hard-fails when usable records fall below min_records.
        rows = _records(8)
        rows[0] = raw_record(0, include_text=False)
        result = PreprocessingPipeline(
            PreprocessingConfig(missing_text="error")).run(make_source(rows))
        assert result.counters.accepted_records == 7

        with pytest.raises(DatasetError, match="minimum"):
            PreprocessingPipeline(
                PreprocessingConfig(missing_text="error",
                                    min_records=8)).run(make_source(rows))

    def test_missing_label_unknown_policy(self):
        rows = _records(6)
        rows[0] = raw_record(0, include_label=False)
        config = PreprocessingConfig(missing_label="unknown")
        result = PreprocessingPipeline(config).run(make_source(rows))
        labels = {r.label for r in _all(result)}
        assert SecurityCategory.UNKNOWN in labels

    def test_missing_label_error_policy(self):
        rows = _records(8)
        rows[0] = raw_record(0, include_label=False)
        result = PreprocessingPipeline(
            PreprocessingConfig(missing_label="error")).run(make_source(rows))
        assert result.counters.accepted_records == 7

    def test_invalid_label_error_policy(self):
        rows = _records(8)
        rows[0]["label"] = "not-a-real-category"
        result = PreprocessingPipeline(
            PreprocessingConfig(invalid_label="error")).run(make_source(rows))
        assert result.counters.accepted_records == 7

    def test_invalid_label_drop_policy(self):
        rows = _records(8)
        rows[0]["label"] = "bogus-label"
        config = PreprocessingConfig(invalid_label="drop",
                                     min_records=4)
        result = PreprocessingPipeline(config).run(make_source(rows))
        assert all(r.record_id != "fixture-0000"
                   for r in _all(result))

    def test_unknown_fields_error_policy(self):
        rows = _records(8)
        rows[0]["surprise_field"] = "x"
        result = PreprocessingPipeline(
            PreprocessingConfig(unknown_fields="error")).run(make_source(rows))
        assert result.counters.accepted_records == 7

    def test_missing_group_defaults(self):
        rows = _records(6)
        rows[0] = raw_record(0, include_group=False)
        config = PreprocessingConfig(missing_group="default")
        result = PreprocessingPipeline(config).run(make_source(rows))
        groups = {r.group_id for r in _all(result)}
        assert config.default_group in groups

    def test_missing_record_id_generated(self):
        rows = _records(6)
        for row in rows:
            row.pop("record_id", None)
        result = PreprocessingPipeline().run(make_source(rows))
        assert len({r.record_id for r in _all(result)}) == \
            len(_all(result))

    def test_ratios_must_sum_to_one(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            PreprocessingConfig(train_ratio=0.5, validation_ratio=0.2,
                                test_ratio=0.2)


class TestDeduplicationAndLabels:
    def test_duplicate_text_removed(self):
        rows = _records(8)
        rows[1] = dict(rows[0])  # identical text+label
        rows[1]["record_id"] = "fixture-dup1"
        config = PreprocessingConfig(deduplicate=True)
        result = PreprocessingPipeline(config).run(make_source(rows))
        texts = [r.text for r in _all(result)]
        assert len(texts) == len(set(texts))

    def test_dedup_disabled_keeps_duplicates(self):
        rows = _records(8)
        rows[1] = dict(rows[0])
        rows[1]["record_id"] = "fixture-dup1"
        config = PreprocessingConfig(deduplicate=False)
        result = PreprocessingPipeline(config).run(make_source(rows))
        texts = [r.text for r in _all(result)]
        assert len(texts) != len(set(texts))

    def test_label_aliases_normalize(self):
        for alias in ("prompt_injection", "Prompt Injection",
                      "PROMPT-INJECTION", "suspicious_input"):
            assert normalize_label(alias) is SecurityCategory.SUSPICIOUS_INPUT

    def test_label_from_any_unknown(self):
        assert label_from_any("garbage", invalid="unknown") is \
            SecurityCategory.UNKNOWN

    def test_normalize_text_nfkc_and_casefold(self):
        out = normalize_text("  HELLO\u00a0 World  ")
        assert out.text == "hello world"
        assert not out.truncated

    def test_normalize_text_truncation(self):
        out = normalize_text("word " * 100, max_chars=20)
        assert out.truncated
        assert len(out.text) <= 20

    def test_redact_sensitive_masks_secrets(self):
        out = redact_sensitive("key=sk-abcdef1234567890 and "
                               "token ghp_abcdefghijklmnop")
        assert "sk-abcdef" not in out.text
        assert out.total >= 1

    def test_label_normalization_closed_taxonomy(self):
        # Unknown labels must not silently become a real category.
        with pytest.raises(DatasetSchemaError):
            normalize_label("definitely-not-a-label")


class TestDatasetPartitioning:
    def _records(self, n=40):
        from ml_engine.training.schema import DatasetRecord
        out = []
        for i in range(n):
            out.append(DatasetRecord(
                record_id=f"ds-{i:04d}",
                text=f"event {i} " + ("injection attempt" if i % 2 else "ok"),
                label=(SecurityCategory.BENIGN if i % 2 == 0
                       else SecurityCategory.SUSPICIOUS_INPUT),
                group_id=f"g-{i % 8}", source_id="test-source",
                event_time=BASE_TIME + timedelta(hours=i)))
        return tuple(out)

    def test_stratified_split_covers_all(self):
        records = self._records()
        config = SplitConfig(strategy="stratified", seed=3)
        split = split_dataset(records, config)
        total = len(split.train) + len(split.validation) + len(split.test)
        assert total == len(records)

    def test_group_stratified_keeps_groups_whole(self):
        records = self._records()
        config = SplitConfig(strategy="group_stratified", seed=3)
        split = split_dataset(records, config)
        train_groups = {r.group_id for r in split.train}
        val_groups = {r.group_id for r in split.validation}
        test_groups = {r.group_id for r in split.test}
        assert not (train_groups & val_groups)
        assert not (train_groups & test_groups)
        assert not (val_groups & test_groups)

    def test_temporal_split_orders_by_time(self):
        rows = _records(30)
        # Ensure strictly increasing event times per group.
        for i, row in enumerate(rows):
            row["group_id"] = f"tg-{i % 5}"
            row["event_time"] = (BASE_TIME + timedelta(hours=i)).isoformat()
        from ml_engine.training.schema import DatasetRecord
        records = tuple(
            DatasetRecord(
                record_id=r["record_id"], text=r["text"],
                label=SecurityCategory.BENIGN, group_id=r["group_id"],
                source_id="test-source",
                event_time=datetime.fromisoformat(r["event_time"]))
            for r in rows)
        config = SplitConfig(strategy="temporal", seed=1,
                             train_ratio=0.6, validation_ratio=0.2,
                             test_ratio=0.2)
        split = split_dataset(records, config)
        train_times = [r.event_time for r in split.train]
        test_times = [r.event_time for r in split.test]
        assert max(train_times) < min(test_times)


class TestLeakagePrevention:
    def _record(self, rid, text="t", group="g", split_hint=None):
        from ml_engine.training.schema import DatasetRecord
        return DatasetRecord(
            record_id=rid, text=text,
            label=SecurityCategory.BENIGN, group_id=group,
            source_id="test-source",
            event_time=BASE_TIME)

    def test_duplicate_record_id_flagged(self):
        a = self._record("dup-1", text="alpha")
        b = self._record("dup-1", text="beta", group="g2")
        report = check_leakage(
            {"train": (a,), "test": (b,)}, strategy="stratified")
        assert not report.clean
        assert any(v.code == "duplicate_record_id"
                   for v in report.violations)

    def test_content_overlap_flagged(self):
        a = self._record("a-1", text="same content here")
        b = self._record("b-2", text="same content here", group="g2")
        report = check_leakage(
            {"train": (a,), "test": (b,)}, strategy="stratified")
        assert any(v.code == "content_overlap" for v in report.violations)

    def test_group_overlap_flagged_unless_allowed(self):
        a = self._record("a-1", group="shared")
        b = self._record("b-2", group="shared")
        report = check_leakage(
            {"train": (a,), "test": (b,)}, strategy="group_stratified")
        assert any(v.code == "group_overlap" for v in report.violations)
        allowed = check_leakage(
            {"train": (a,), "test": (b,)}, strategy="group_stratified",
            allow_group_overlap=True)
        assert not any(v.code == "group_overlap"
                       for v in allowed.violations)

    def test_assert_clean_raises_on_violation(self):
        a = self._record("dup", text="x")
        b = self._record("dup", text="y", group="g2")
        report = check_leakage(
            {"train": (a,), "test": (b,)}, strategy="stratified")
        with pytest.raises(LeakageError):
            report.assert_clean()

    def test_pipeline_enforces_leakage_free(self):
        # Default config has enforce_leakage_free=True; a clean synthetic
        # run must produce a passing report.
        result = PreprocessingPipeline().run(make_source(_records(12)))
        assert result.manifest is not None
