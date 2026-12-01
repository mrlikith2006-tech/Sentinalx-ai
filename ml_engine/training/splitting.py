"""Stratified, group-aware and temporal dataset splitting with leakage checks.

The splitter never mutates records and never uses global RNG state. Every
shuffle uses a seed derived from the run seed plus an operation label, so the
same manifest/config/input produces the same splits.
"""
from __future__ import annotations

import math
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.training.schema import (
    DatasetRecord,
    LeakageError,
    SecurityCategory,
    sha256_text,
    stable_seed,
)

SplitName = Literal["train", "validation", "test"]
SPLIT_NAMES: tuple[SplitName, ...] = ("train", "validation", "test")


class SplitConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    train_ratio: float = Field(default=0.70, gt=0.0, lt=1.0)
    validation_ratio: float = Field(default=0.15, gt=0.0, lt=1.0)
    test_ratio: float = Field(default=0.15, gt=0.0, lt=1.0)
    strategy: Literal[
        "stratified", "group_stratified", "temporal", "group_temporal"
    ] = "group_stratified"
    seed: int = Field(default=42, ge=0)
    require_non_empty: bool = True

    @model_validator(mode="after")
    def _ratios(self) -> SplitConfig:
        if abs(self.train_ratio + self.validation_ratio + self.test_ratio - 1.0) > 1e-9:
            raise ValueError("split ratios must sum to 1.0")
        return self


@dataclass(frozen=True)
class SplitResult:
    train: tuple[DatasetRecord, ...]
    validation: tuple[DatasetRecord, ...]
    test: tuple[DatasetRecord, ...]
    strategy: str
    seed: int
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def as_mapping(self) -> dict[str, tuple[DatasetRecord, ...]]:
        return {
            "train": self.train,
            "validation": self.validation,
            "test": self.test,
        }

    def counts(self) -> dict[str, int]:
        return {name: len(records) for name, records in self.as_mapping().items()}


class LeakageViolation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    splits: tuple[str, ...] = ()
    record_ids: tuple[str, ...] = ()


class LeakageReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy: str
    clean: bool
    violations: tuple[LeakageViolation, ...] = ()
    warnings: tuple[str, ...] = ()

    def assert_clean(self) -> None:
        if not self.clean:
            detail = "; ".join(
                f"{item.code}: {item.message}" for item in self.violations[:5]
            )
            raise LeakageError(f"dataset split is not leakage-free: {detail}")


def allocate_counts(
    total: int,
    ratios: Sequence[float],
    *,
    min_each: int = 0,
) -> tuple[int, int, int]:
    """Allocate an integer total by largest remainder.

    For two records, the validation slice is sacrificed so train and test both
    receive one record. For totals of three or more, ``min_each=1`` can usually
    keep all three splits non-empty.
    """
    if total <= 0:
        return (0, 0, 0)
    if total == 1:
        return (1, 0, 0)
    if total == 2:
        return (1, 0, 1)
    if len(ratios) != 3:
        raise ValueError("exactly three split ratios are required")
    raw = [total * ratio for ratio in ratios]
    counts = [math.floor(value) for value in raw]
    remaining = total - sum(counts)
    order = sorted(range(3), key=lambda index: (-(raw[index] - counts[index]), index))
    for index in order[:remaining]:
        counts[index] += 1
    if min_each > 0 and total >= 3:
        for index in range(3):
            while counts[index] < min_each:
                donors = [j for j in range(3) if counts[j] > min_each]
                if not donors:
                    break
                donor = max(donors, key=lambda j: (counts[j], -j))
                counts[donor] -= 1
                counts[index] += 1
    return counts[0], counts[1], counts[2]


def _shuffle(values: Iterable[DatasetRecord], seed: int, *parts: str) -> list[DatasetRecord]:
    items = list(values)
    random.Random(stable_seed(seed, *parts)).shuffle(items)
    return items


def _shuffled_groups(
    groups: Iterable[tuple[str, list[DatasetRecord]]], seed: int, *parts: str
) -> list[tuple[str, list[DatasetRecord]]]:
    items = list(groups)
    random.Random(stable_seed(seed, *parts)).shuffle(items)
    return items


def _empty_warnings(splits: Mapping[str, Sequence[DatasetRecord]]) -> tuple[str, ...]:
    return tuple(f"{name} split is empty" for name in SPLIT_NAMES if not splits[name])


def _check_non_empty(splits: Mapping[str, Sequence[DatasetRecord]], config: SplitConfig) -> None:
    if not config.require_non_empty:
        return
    empty = [name for name in SPLIT_NAMES if not splits[name]]
    if empty:
        raise ValueError(
            "split configuration produced empty split(s): " + ", ".join(empty)
        )


def stratified_split(
    records: Sequence[DatasetRecord], config: SplitConfig
) -> SplitResult:
    """Shuffle within each label and allocate each class across all splits."""
    by_label: dict[SecurityCategory, list[DatasetRecord]] = {
        label: [] for label in SecurityCategory
    }
    for record in records:
        by_label[record.label].append(record)

    buckets: dict[str, list[DatasetRecord]] = {name: [] for name in SPLIT_NAMES}
    warnings: list[str] = []
    for label in SecurityCategory:
        group = _shuffle(by_label[label], config.seed, "stratified", label.value)
        if not group:
            warnings.append(f"label {label.value} has no records")
            continue
        counts = allocate_counts(
            len(group),
            (config.train_ratio, config.validation_ratio, config.test_ratio),
            min_each=1 if len(group) >= 3 else 0,
        )
        starts = (0, counts[0], counts[0] + counts[1])
        ends = (counts[0], counts[0] + counts[1], len(group))
        for name, start, end in zip(SPLIT_NAMES, starts, ends, strict=True):
            buckets[name].extend(group[start:end])
    for name in SPLIT_NAMES:
        buckets[name].sort(key=lambda item: item.record_id)
    _check_non_empty(buckets, config)
    warnings.extend(_empty_warnings(buckets))
    return SplitResult(
        train=tuple(buckets["train"]),
        validation=tuple(buckets["validation"]),
        test=tuple(buckets["test"]),
        strategy=config.strategy,
        seed=config.seed,
        warnings=tuple(warnings),
    )


def _records_by_group(records: Sequence[DatasetRecord]) -> dict[str, list[DatasetRecord]]:
    groups: dict[str, list[DatasetRecord]] = {}
    for record in records:
        groups.setdefault(record.group_id, []).append(record)
    return groups


def _primary_label(records: Sequence[DatasetRecord]) -> SecurityCategory:
    counts: dict[SecurityCategory, int] = {}
    for record in records:
        counts[record.label] = counts.get(record.label, 0) + 1
    return min(counts, key=lambda label: (-counts[label], label.value))


def group_stratified_split(
    records: Sequence[DatasetRecord], config: SplitConfig
) -> SplitResult:
    """Assign whole groups, stratified by each group's primary label.

    A group spanning several labels is assigned as a unit to its majority
    label. That preserves group isolation but makes class balance approximate;
    the quality report records the resulting distribution.
    """
    groups = _records_by_group(records)
    by_label: dict[SecurityCategory, list[tuple[str, list[DatasetRecord]]]] = {
        label: [] for label in SecurityCategory
    }
    warnings: list[str] = []
    for group_id, items in groups.items():
        labels = {item.label for item in items}
        primary = _primary_label(items)
        if len(labels) > 1:
            warnings.append(
                f"group {group_id!r} spans {len(labels)} labels; "
                f"assigned wholly to majority label {primary.value}"
            )
        by_label[primary].append((group_id, items))

    buckets: dict[str, list[DatasetRecord]] = {name: [] for name in SPLIT_NAMES}
    for label in SecurityCategory:
        group_items = _shuffled_groups(
            by_label[label], config.seed, "group_stratified", label.value
        )
        if not group_items:
            warnings.append(f"label {label.value} has no groups")
            continue
        counts = allocate_counts(
            len(group_items),
            (config.train_ratio, config.validation_ratio, config.test_ratio),
            min_each=1 if len(group_items) >= 3 else 0,
        )
        starts = (0, counts[0], counts[0] + counts[1])
        ends = (counts[0], counts[0] + counts[1], len(group_items))
        for name, start, end in zip(SPLIT_NAMES, starts, ends, strict=True):
            for _, items in group_items[start:end]:
                buckets[name].extend(items)
    for name in SPLIT_NAMES:
        buckets[name].sort(key=lambda item: item.record_id)
    _check_non_empty(buckets, config)
    warnings.extend(_empty_warnings(buckets))
    return SplitResult(
        train=tuple(buckets["train"]),
        validation=tuple(buckets["validation"]),
        test=tuple(buckets["test"]),
        strategy=config.strategy,
        seed=config.seed,
        warnings=tuple(warnings),
    )


def _require_times(records: Sequence[DatasetRecord]) -> None:
    missing = [record.record_id for record in records if record.event_time is None]
    if missing:
        raise ValueError(
            "temporal splitting requires event_time for every record; "
            f"missing on {len(missing)} record(s), e.g. {missing[0]!r}"
        )


def temporal_split(records: Sequence[DatasetRecord], config: SplitConfig) -> SplitResult:
    """Chronological split with strict boundaries.

    Equal timestamps at a boundary are moved into the earlier split so that
    ``max(train) < min(validation) < min(test)`` remains true.
    """
    _require_times(records)
    ordered = sorted(records, key=lambda item: (item.event_time, item.record_id))
    total = len(ordered)
    counts = allocate_counts(
        total,
        (config.train_ratio, config.validation_ratio, config.test_ratio),
        min_each=1 if total >= 3 else 0,
    )
    train_end = counts[0]
    while 0 < train_end < total and ordered[train_end].event_time == ordered[train_end - 1].event_time:
        train_end += 1
    val_end = train_end + counts[1]
    while train_end < val_end < total and ordered[val_end].event_time == ordered[val_end - 1].event_time:
        val_end += 1
    if train_end <= 0 or val_end <= train_end or val_end >= total:
        raise ValueError("temporal split has no strict boundary between splits")
    buckets = {
        "train": ordered[:train_end],
        "validation": ordered[train_end:val_end],
        "test": ordered[val_end:],
    }
    for name in SPLIT_NAMES:
        buckets[name].sort(key=lambda item: (item.event_time, item.record_id))
    _check_non_empty(buckets, config)
    warnings = list(_empty_warnings(buckets))
    warnings.append("temporal splits are not class-stratified; inspect class balance")
    return SplitResult(
        train=tuple(buckets["train"]),
        validation=tuple(buckets["validation"]),
        test=tuple(buckets["test"]),
        strategy=config.strategy,
        seed=config.seed,
        warnings=tuple(warnings),
    )


def _group_time_windows(
    records: Sequence[DatasetRecord],
) -> list[tuple[datetime, datetime, str, tuple[DatasetRecord, ...]]]:
    """Return whole-group time windows sorted by earliest event."""
    groups = _records_by_group(records)
    windows: list[tuple[datetime, datetime, str, tuple[DatasetRecord, ...]]] = []
    for group_id, items in groups.items():
        times = [
            record.event_time for record in items if record.event_time is not None
        ]
        if len(times) != len(items):
            raise ValueError(
                f"group {group_id!r} contains a record without event_time"
            )
        windows.append((min(times), max(times), group_id, tuple(items)))
    windows.sort(key=lambda item: (item[0], item[1], item[2]))
    return windows


def _valid_temporal_cuts(
    windows: Sequence[tuple[datetime, datetime, str, tuple[DatasetRecord, ...]]],
) -> tuple[int, ...]:
    """Indices where every earlier record is strictly earlier than every later one.

    A cut is valid only when the maximum event time in the prefix is strictly
    less than the minimum event time in the suffix. Any cut inside an
    overlapping group window is therefore rejected rather than splitting a
    group across temporal boundaries.
    """
    if len(windows) < 2:
        return ()
    prefix_max_end: list[datetime] = []
    current: datetime | None = None
    for _, end, _, _ in windows:
        current = end if current is None or end > current else current
        prefix_max_end.append(current)
    return tuple(
        cut
        for cut in range(1, len(windows))
        if prefix_max_end[cut - 1] < windows[cut][0]
    )


def group_temporal_split(
    records: Sequence[DatasetRecord], config: SplitConfig
) -> SplitResult:
    """Assign whole groups in time order without straddling a split boundary.

    A group contributes all its records to exactly one split, and every record
    in an earlier split is strictly earlier than every record in a later split.
    If overlapping group windows leave no valid boundary, the splitter fails
    rather than silently producing temporal leakage.
    """
    _require_times(records)
    windows = _group_time_windows(records)
    total_groups = len(windows)
    counts = allocate_counts(
        total_groups,
        (config.train_ratio, config.validation_ratio, config.test_ratio),
        min_each=1 if total_groups >= 3 else 0,
    )
    valid_cuts = _valid_temporal_cuts(windows)
    target_train_end = counts[0]
    target_validation_end = counts[0] + counts[1]
    first_candidates = [cut for cut in valid_cuts if cut <= total_groups - 2]
    if not first_candidates:
        raise ValueError(
            "group_temporal split cannot place strict temporal boundaries "
            "between group time windows; use group_stratified or separate "
            "the overlapping groups"
        )
    best: tuple[tuple[int, int, int, int, int], int, int] | None = None
    for candidate_train_end in first_candidates:
        later_candidates = [
            cut for cut in valid_cuts if cut > candidate_train_end
        ]
        if not later_candidates:
            continue
        candidate_validation_end = min(
            later_candidates,
            key=lambda cut: (abs(cut - target_validation_end), cut),
        )
        score = (
            abs(candidate_train_end - target_train_end)
            + abs(candidate_validation_end - target_validation_end),
            abs(candidate_train_end - target_train_end),
            abs(candidate_validation_end - target_validation_end),
            candidate_train_end,
            candidate_validation_end,
        )
        if best is None or score < best[0]:
            best = (score, candidate_train_end, candidate_validation_end)
    if best is None:
        raise ValueError(
            "group_temporal split cannot isolate validation and test groups "
            "without straddling a group time window"
        )
    _, train_end, validation_end = best
    buckets: dict[str, list[DatasetRecord]] = {
        "train": [],
        "validation": [],
        "test": [],
    }
    for name, start, end in zip(
        SPLIT_NAMES,
        (0, train_end, validation_end),
        (train_end, validation_end, total_groups),
        strict=True,
    ):
        for _, _, _, items in windows[start:end]:
            buckets[name].extend(items)
    for name in SPLIT_NAMES:
        buckets[name].sort(key=lambda item: (item.event_time, item.record_id))
    _check_non_empty(buckets, config)
    warnings = list(_empty_warnings(buckets))
    if train_end != target_train_end or validation_end != target_validation_end:
        warnings.append(
            "group time windows forced split boundaries away from the ratio target"
        )
    warnings.append("group-temporal splits are not class-stratified; inspect class balance")
    return SplitResult(
        train=tuple(buckets["train"]),
        validation=tuple(buckets["validation"]),
        test=tuple(buckets["test"]),
        strategy=config.strategy,
        seed=config.seed,
        warnings=tuple(warnings),
    )


def split_dataset(
    records: Sequence[DatasetRecord], config: SplitConfig
) -> SplitResult:
    if config.strategy == "stratified":
        return stratified_split(records, config)
    if config.strategy == "group_stratified":
        return group_stratified_split(records, config)
    if config.strategy == "temporal":
        return temporal_split(records, config)
    if config.strategy == "group_temporal":
        return group_temporal_split(records, config)
    raise ValueError(f"unsupported split strategy {config.strategy!r}")


def _limited_ids(values: Iterable[str], limit: int = 20) -> tuple[str, ...]:
    return tuple(sorted(dict.fromkeys(values))[:limit])


def check_leakage(
    splits: Mapping[str, Sequence[DatasetRecord]],
    *,
    strategy: str,
    allow_group_overlap: bool = False,
    allow_temporal_overlap: bool = False,
) -> LeakageReport:
    """Detect identifier, content, group and temporal leakage across splits."""
    violations: list[LeakageViolation] = []
    id_splits: dict[str, set[str]] = {}
    id_occurrences: dict[str, list[str]] = {}
    content_splits: dict[str, set[str]] = {}
    group_splits: dict[str, set[str]] = {}
    for name in SPLIT_NAMES:
        for record in splits.get(name, ()):
            id_splits.setdefault(record.record_id, set()).add(name)
            id_occurrences.setdefault(record.record_id, []).append(name)
            content_splits.setdefault(sha256_text(record.text), set()).add(name)
            group_splits.setdefault(record.group_id, set()).add(name)

    for record_id, names in id_splits.items():
        if len(names) > 1:
            violations.append(
                LeakageViolation(
                    code="duplicate_record_id",
                    message=f"record id {record_id!r} appears in multiple splits",
                    splits=tuple(sorted(names)),
                    record_ids=(record_id,),
                )
            )
        elif id_occurrences[record_id].count(next(iter(names))) > 1:
            violations.append(
                LeakageViolation(
                    code="duplicate_record_id_in_split",
                    message=f"record id {record_id!r} appears more than once in a split",
                    splits=(next(iter(names)),),
                    record_ids=(record_id,),
                )
            )
    for digest, names in content_splits.items():
        if len(names) > 1:
            violations.append(
                LeakageViolation(
                    code="content_overlap",
                    message=f"normalized content {digest[:16]}... appears in multiple splits",
                    splits=tuple(sorted(names)),
                )
            )
    if not allow_group_overlap:
        for group_id, names in group_splits.items():
            if len(names) > 1:
                violations.append(
                    LeakageViolation(
                        code="group_overlap",
                        message=f"group {group_id!r} appears in multiple splits",
                        splits=tuple(sorted(names)),
                    )
                )

    warnings: list[str] = []
    if "temporal" in strategy and not allow_temporal_overlap:
        for previous, following in (("train", "validation"), ("validation", "test")):
            left = [record for record in splits.get(previous, ()) if record.event_time]
            right = [record for record in splits.get(following, ()) if record.event_time]
            if left and right and max(item.event_time for item in left) >= min(
                item.event_time for item in right
            ):
                violations.append(
                    LeakageViolation(
                        code="temporal_overlap",
                        message=f"{previous} does not end before {following} begins",
                        splits=(previous, following),
                    )
                )
        if any(record.event_time is None for name in SPLIT_NAMES for record in splits.get(name, ())):
            violations.append(
                LeakageViolation(
                    code="missing_timestamp",
                    message="temporal leakage check requires an event_time on every record",
                )
            )
    if allow_group_overlap:
        warnings.append("group overlap is explicitly allowed by configuration")
    if allow_temporal_overlap:
        warnings.append("temporal overlap is explicitly allowed by configuration")

    return LeakageReport(
        strategy=strategy,
        clean=not violations,
        violations=tuple(violations),
        warnings=tuple(warnings),
    )
