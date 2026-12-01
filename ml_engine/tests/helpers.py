"""Shared synthetic fixtures for the ML preprocessing unit tests."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from ml_engine.training.catalog import SYNTHETIC_LICENSE
from ml_engine.training.schema import (
    DatasetRecord,
    LicenseInfo,
    Provenance,
    SecurityCategory,
    SourceMetadata,
)
from ml_engine.training.sources import InMemoryDatasetSource

BASE_TIME = datetime(2025, 1, 1, tzinfo=UTC)


def make_source(
    records: Sequence[Mapping[str, Any]],
    *,
    license_info: LicenseInfo = SYNTHETIC_LICENSE,
    source_id: str = "test-source",
    source_type: str = "abstract_event_metadata",
) -> InMemoryDatasetSource:
    metadata = SourceMetadata(
        source_id=source_id,
        name=f"test source {source_id}",
        description="Synthetic test fixture.",
        provenance=Provenance(
            source_type=source_type,  # type: ignore[arg-type]
            source_name="test fixture",
            source_uri="test://fixture",
            creator="unit test",
            collected_at=BASE_TIME,
            license=license_info,
            notes=("Synthetic unit-test fixture.",),
        ),
        record_count_hint=len(records),
    )
    return InMemoryDatasetSource(metadata=metadata, records=tuple(records))


def raw_record(
    index: int,
    *,
    label: str | SecurityCategory = SecurityCategory.BENIGN,
    group: str | None = None,
    text: str | None = None,
    event_time: datetime | str | None = None,
    metadata: Mapping[str, Any] | None = None,
    include_label: bool = True,
    include_text: bool = True,
    include_group: bool = True,
    include_time: bool = True,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "record_id": f"fixture-{index:04d}",
        "text": text if text is not None else f"abstract synthetic event number {index}",
        "group_id": group if group is not None else f"group-{index // 2:03d}",
        "event_time": (
            event_time
            if event_time is not None
            else (BASE_TIME + timedelta(hours=index)).isoformat()
        ),
        "metadata": dict(metadata or {"family": "fixture"}),
        "label": label.value if isinstance(label, SecurityCategory) else label,
    }
    if not include_label:
        value.pop("label")
    if not include_text:
        value.pop("text")
    if not include_group:
        value.pop("group_id")
    if not include_time:
        value.pop("event_time")
    return value


def dataset_records(
    count: int,
    *,
    labels: Sequence[SecurityCategory] | None = None,
    unique_groups: bool = False,
) -> tuple[DatasetRecord, ...]:
    categories = labels or tuple(SecurityCategory)
    records: list[DatasetRecord] = []
    for index in range(count):
        category = categories[index % len(categories)]
        records.append(
            DatasetRecord(
                record_id=f"record-{index:04d}",
                text=f"abstract synthetic event number {index} for {category.value.lower()}",
                label=category,
                group_id=f"group-{index:04d}" if unique_groups else f"group-{index // 2:03d}",
                source_id="test-source",
                event_time=BASE_TIME + timedelta(hours=index),
            )
        )
    return tuple(records)


def balanced_records(per_class: int = 12, *, unique_groups: bool = False) -> tuple[DatasetRecord, ...]:
    records: list[DatasetRecord] = []
    for category in SecurityCategory:
        for index in range(per_class):
            serial = len(records)
            records.append(
                DatasetRecord(
                    record_id=f"record-{serial:04d}",
                    text=f"{category.value.lower()} abstract event {index}",
                    label=category,
                    group_id=(
                        f"group-{serial:04d}"
                        if unique_groups
                        else f"group-{category.value.lower()}-{index // 2:02d}"
                    ),
                    source_id="test-source",
                    event_time=BASE_TIME + timedelta(hours=serial),
                )
            )
    return tuple(records)
