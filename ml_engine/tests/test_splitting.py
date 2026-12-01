"""Split allocation, group/temporal isolation and leakage detection tests."""
from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from ml_engine.tests.helpers import BASE_TIME, balanced_records, dataset_records
from ml_engine.training.schema import LeakageError
from ml_engine.training.splitting import (
    SPLIT_NAMES,
    SplitConfig,
    allocate_counts,
    check_leakage,
    group_stratified_split,
    group_temporal_split,
    split_dataset,
    stratified_split,
    temporal_split,
)


def test_allocate_counts_sums_to_total_and_keeps_minimums() -> None:
    for total in range(3, 40):
        counts = allocate_counts(total, (0.70, 0.15, 0.15), min_each=1)
        assert sum(counts) == total
        assert all(count >= 1 for count in counts)
    assert allocate_counts(2, (0.70, 0.15, 0.15)) == (1, 0, 1)
    assert sum(allocate_counts(0, (0.7, 0.15, 0.15))) == 0


def test_split_config_requires_ratios_to_sum_to_one() -> None:
    with pytest.raises(ValidationError):
        SplitConfig(train_ratio=0.8, validation_ratio=0.3, test_ratio=0.1)


def test_stratified_split_is_deterministic_and_class_present() -> None:
    records = balanced_records(per_class=4, unique_groups=True)
    config = SplitConfig(strategy="stratified", seed=11)
    first = stratified_split(records, config)
    second = stratified_split(records, config)
    assert [record.record_id for record in first.train] == [
        record.record_id for record in second.train
    ]
    assert all(first.counts().values())
    for name in SPLIT_NAMES:
        labels = {record.label for record in first.as_mapping()[name]}
        assert len(labels) == 6
    assert sum(first.counts().values()) == len(records)


def test_group_stratified_split_keeps_groups_disjoint() -> None:
    records = balanced_records(per_class=12)
    result = group_stratified_split(records, SplitConfig(seed=3))
    group_sets = {
        name: {record.group_id for record in result.as_mapping()[name]}
        for name in SPLIT_NAMES
    }
    assert not (group_sets["train"] & group_sets["validation"])
    assert not (group_sets["train"] & group_sets["test"])
    assert not (group_sets["validation"] & group_sets["test"])
    assert result.counts() == {"train": 48, "validation": 12, "test": 12}
    report = check_leakage(result.as_mapping(), strategy="group_stratified")
    assert report.clean is True


def test_temporal_split_has_strict_chronological_boundaries() -> None:
    records = dataset_records(40, unique_groups=True)
    result = temporal_split(records, SplitConfig(strategy="temporal", seed=5))
    assert all(result.counts().values())
    assert max(item.event_time for item in result.train) < min(
        item.event_time for item in result.validation
    )
    assert max(item.event_time for item in result.validation) < min(
        item.event_time for item in result.test
    )
    report = check_leakage(result.as_mapping(), strategy="temporal")
    assert report.clean is True


def test_temporal_split_requires_event_time() -> None:
    records = dataset_records(12, unique_groups=True)
    missing = records[0].model_copy(update={"event_time": None})
    patched = (missing, *records[1:])
    with pytest.raises(ValueError, match="requires event_time"):
        temporal_split(patched, SplitConfig(strategy="temporal"))


def test_group_temporal_split_keeps_groups_and_ordering() -> None:
    records = balanced_records(per_class=6)
    result = group_temporal_split(
        records, SplitConfig(strategy="group_temporal", seed=7)
    )
    assert all(result.counts().values())
    group_sets = {
        name: {record.group_id for record in result.as_mapping()[name]}
        for name in SPLIT_NAMES
    }
    assert not (group_sets["train"] & group_sets["validation"])
    assert not (group_sets["train"] & group_sets["test"])
    assert not (group_sets["validation"] & group_sets["test"])
    assert max(item.event_time for item in result.train) < min(
        item.event_time for item in result.validation
    )
    assert max(item.event_time for item in result.validation) < min(
        item.event_time for item in result.test
    )


def test_group_temporal_split_moves_boundary_past_overlapping_group() -> None:
    records = dataset_records(7, unique_groups=True)
    groups = ("a", "a", "b", "c", "d", "e", "f")
    hours = (0, 4, 1, 2, 3, 5, 6)
    patched = tuple(
        record.model_copy(
            update={
                "group_id": group,
                "event_time": BASE_TIME + timedelta(hours=hour),
            }
        )
        for record, group, hour in zip(records, groups, hours, strict=True)
    )
    result = group_temporal_split(
        patched,
        SplitConfig(
            strategy="group_temporal",
            seed=19,
            train_ratio=0.5,
            validation_ratio=0.25,
            test_ratio=0.25,
        ),
    )
    assert {record.group_id for record in result.train} == {"a", "b", "c", "d"}
    assert {record.group_id for record in result.validation} == {"e"}
    assert {record.group_id for record in result.test} == {"f"}
    assert max(item.event_time for item in result.train) < min(
        item.event_time for item in result.validation
    )
    assert max(item.event_time for item in result.validation) < min(
        item.event_time for item in result.test
    )
    assert any("forced split boundaries" in warning for warning in result.warnings)


def test_group_temporal_split_chooses_a_feasible_boundary_pair() -> None:
    records = dataset_records(9, unique_groups=True)
    groups = ("a", "b", "c", "c", "d", "e", "f", "f", "g")
    hours = (0, 1, 2, 4, 3, 5, 6, 7, 7)
    patched = tuple(
        record.model_copy(
            update={
                "group_id": group,
                "event_time": BASE_TIME + timedelta(hours=hour),
            }
        )
        for record, group, hour in zip(records, groups, hours, strict=True)
    )
    result = group_temporal_split(
        patched, SplitConfig(strategy="group_temporal", seed=23)
    )
    assert {record.group_id for record in result.train} == {"a", "b", "c", "d"}
    assert {record.group_id for record in result.validation} == {"e"}
    assert {record.group_id for record in result.test} == {"f", "g"}
    assert max(item.event_time for item in result.train) < min(
        item.event_time for item in result.validation
    )
    assert max(item.event_time for item in result.validation) < min(
        item.event_time for item in result.test
    )
    assert any("forced split boundaries" in warning for warning in result.warnings)


def test_group_temporal_split_rejects_unseparable_overlapping_groups() -> None:
    records = dataset_records(5, unique_groups=True)
    groups = ("a", "a", "b", "c", "d")
    offsets = (0, 10, 1, 2, 3)
    patched = tuple(
        record.model_copy(
            update={
                "group_id": group,
                "event_time": BASE_TIME + timedelta(hours=offset),
            }
        )
        for record, group, offset in zip(records, groups, offsets, strict=True)
    )
    with pytest.raises(ValueError, match="strict temporal boundaries"):
        group_temporal_split(
            patched, SplitConfig(strategy="group_temporal", seed=19)
        )


def test_split_dataset_dispatches_all_strategies() -> None:
    records = balanced_records(per_class=12)
    for strategy in ("stratified", "group_stratified", "temporal", "group_temporal"):
        config = SplitConfig(strategy=strategy, seed=13)
        result = split_dataset(records, config)
        assert result.strategy == strategy
        assert sum(result.counts().values()) == len(records)


def test_leakage_detects_content_overlap() -> None:
    records = dataset_records(9, unique_groups=True)
    shared = records[0]
    splits = {
        "train": (shared,),
        "validation": (shared.model_copy(update={"record_id": "other"}),),
        "test": (),
    }
    report = check_leakage(splits, strategy="group_stratified")
    assert report.clean is False
    assert any(item.code == "content_overlap" for item in report.violations)


def test_leakage_detects_group_overlap_and_can_explicitly_allow_it() -> None:
    records = dataset_records(9)
    same_group = (records[0], records[1])
    splits = {"train": (same_group[0],), "validation": (same_group[1],), "test": ()}
    report = check_leakage(splits, strategy="stratified")
    assert any(item.code == "group_overlap" for item in report.violations)
    allowed = check_leakage(
        splits, strategy="stratified", allow_group_overlap=True
    )
    assert allowed.clean is True


def test_leakage_detects_temporal_overlap() -> None:
    records = dataset_records(9, unique_groups=True)
    splits = {
        "train": (records[5],),
        "validation": (records[1],),
        "test": (records[2],),
    }
    report = check_leakage(splits, strategy="temporal")
    assert any(item.code == "temporal_overlap" for item in report.violations)


def test_leakage_detects_duplicate_id_within_a_split() -> None:
    record = dataset_records(1, unique_groups=True)[0]
    splits = {"train": (record, record), "validation": (), "test": ()}
    report = check_leakage(splits, strategy="group_stratified")
    assert any(
        item.code == "duplicate_record_id_in_split"
        for item in report.violations
    )


def test_leakage_report_raises_with_a_bounded_summary() -> None:
    record = dataset_records(1, unique_groups=True)[0]
    splits = {"train": (record,), "validation": (record,), "test": ()}
    report = check_leakage(splits, strategy="group_stratified")
    with pytest.raises(LeakageError, match="duplicate_record_id"):
        report.assert_clean()
