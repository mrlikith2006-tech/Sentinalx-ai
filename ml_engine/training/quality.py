"""Dataset quality, class-imbalance analysis and human-readable reporting."""
from __future__ import annotations

import json
import math
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ml_engine.training.schema import (
    ProcessedRecord,
    SecurityCategory,
)
from ml_engine.training.splitting import SPLIT_NAMES, LeakageReport


class LabelCount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: SecurityCategory
    count: int = Field(ge=0)
    proportion: float = Field(ge=0.0, le=1.0)


class ClassBalanceReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total: int = Field(ge=0)
    counts: tuple[LabelCount, ...]
    majority_label: SecurityCategory | None = None
    minority_label: SecurityCategory | None = None
    imbalance_ratio: float | None = None
    missing_categories: tuple[SecurityCategory, ...] = ()
    class_weights: dict[str, float] = Field(default_factory=dict)
    warnings: tuple[str, ...] = ()


class TextLengthStats(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    count: int = Field(ge=0)
    minimum: int = 0
    maximum: int = 0
    mean: float = 0.0
    median: float = 0.0
    p95: int = 0


class SplitStatistics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    count: int = Field(ge=0)
    proportion: float = Field(ge=0.0, le=1.0)
    label_distribution: dict[str, int]
    group_count: int = Field(ge=0)
    time_min: datetime | None = None
    time_max: datetime | None = None
    mean_text_length: float = 0.0


@dataclass
class QualityCounters:
    """Counters collected during a preprocessing run."""

    input_records: int = 0
    accepted_records: int = 0
    dropped_records: int = 0
    dropped_by_reason: Counter[str] = field(default_factory=Counter)
    duplicates_removed: int = 0
    label_conflicts: int = 0
    redactions: int = 0
    truncated_records: int = 0
    unknown_fields_ignored: int = 0
    missing_values: Counter[str] = field(default_factory=Counter)

    def drop(self, reason: str) -> None:
        self.dropped_records += 1
        self.dropped_by_reason[reason] += 1

    def as_dict(self) -> dict[str, object]:
        return {
            "input_records": self.input_records,
            "accepted_records": self.accepted_records,
            "dropped_records": self.dropped_records,
            "dropped_by_reason": dict(sorted(self.dropped_by_reason.items())),
            "duplicates_removed": self.duplicates_removed,
            "label_conflicts": self.label_conflicts,
            "redactions": self.redactions,
            "truncated_records": self.truncated_records,
            "unknown_fields_ignored": self.unknown_fields_ignored,
            "missing_values": dict(sorted(self.missing_values.items())),
        }


class QualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    dataset_version: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_id: str
    source_name: str
    license_id: str
    schema_version: str
    input_records: int = Field(ge=0)
    accepted_records: int = Field(ge=0)
    dropped_records: int = Field(ge=0)
    dropped_by_reason: dict[str, int] = Field(default_factory=dict)
    duplicates_removed: int = Field(ge=0)
    label_conflicts: int = Field(ge=0)
    redactions: int = Field(ge=0)
    truncated_records: int = Field(ge=0)
    unknown_fields_ignored: int = Field(ge=0)
    missing_values: dict[str, int] = Field(default_factory=dict)
    text_lengths: TextLengthStats
    label_distribution: dict[str, int]
    class_balance: ClassBalanceReport
    split_balance: dict[str, ClassBalanceReport]
    splits: dict[str, SplitStatistics]
    leakage: LeakageReport
    warnings: tuple[str, ...] = ()
    config_hash: str
    content_hash: str
    limitations: tuple[str, ...] = ()

    def to_markdown(self) -> str:
        lines = [
            f"# Dataset quality report — {self.dataset_id} v{self.dataset_version}",
            "",
            f"- Generated: {self.generated_at.isoformat()}",
            f"- Source: `{self.source_id}` ({self.source_name})",
            f"- Licence: `{self.license_id}`",
            f"- Schema: `{self.schema_version}`",
            f"- Config hash: `{self.config_hash}`",
            f"- Content hash: `{self.content_hash}`",
            "",
            "## Record counts",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Input records | {self.input_records} |",
            f"| Accepted records | {self.accepted_records} |",
            f"| Dropped records | {self.dropped_records} |",
            f"| Duplicates removed | {self.duplicates_removed} |",
            f"| Label conflicts kept-first | {self.label_conflicts} |",
            f"| Redactions | {self.redactions} |",
            f"| Truncated records | {self.truncated_records} |",
            "",
            "## Label distribution",
            "",
            "| Label | Count | Proportion |",
            "|---|---:|---:|",
        ]
        for item in self.class_balance.counts:
            lines.append(
                f"| {item.label.value} | {item.count} | {item.proportion:.3f} |"
            )
        lines.extend(
            [
                "",
                "## Split summary",
                "",
                "| Split | Records | Share | Groups | Mean text length |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for name in SPLIT_NAMES:
            stats = self.splits.get(name)
            if stats is None:
                continue
            lines.append(
                f"| {name} | {stats.count} | {stats.proportion:.3f} | "
                f"{stats.group_count} | {stats.mean_text_length:.1f} |"
            )
        lines.extend(["", "## Imbalance and leakage", ""])
        ratio = self.class_balance.imbalance_ratio
        lines.append(
            f"- Majority/minority ratio: {ratio:.2f}" if ratio is not None
            else "- Majority/minority ratio: unavailable (fewer than two classes)"
        )
        lines.append(f"- Leakage clean: {self.leakage.clean}")
        if self.leakage.violations:
            for violation in self.leakage.violations:
                lines.append(f"- Leakage `{violation.code}`: {violation.message}")
        if self.warnings:
            lines.extend(["", "## Warnings", ""])
            lines.extend(f"- {warning}" for warning in self.warnings)
        if self.limitations:
            lines.extend(["", "## Limitations", ""])
            lines.extend(f"- {limitation}" for limitation in self.limitations)
        lines.append("")
        return "\n".join(lines)


def analyze_class_balance(labels: Iterable[SecurityCategory]) -> ClassBalanceReport:
    values = list(labels)
    total = len(values)
    raw = Counter(values)
    counts = tuple(
        LabelCount(
            label=label,
            count=raw.get(label, 0),
            proportion=(raw.get(label, 0) / total) if total else 0.0,
        )
        for label in SecurityCategory
    )
    present = [item for item in counts if item.count > 0]
    missing = tuple(item.label for item in counts if item.count == 0)
    warnings: list[str] = []
    if missing:
        warnings.append("missing categories: " + ", ".join(item.value for item in missing))
    if not present:
        return ClassBalanceReport(
            total=0,
            counts=counts,
            missing_categories=missing,
            warnings=tuple(warnings),
        )
    majority = max(present, key=lambda item: (item.count, item.label.value))
    minority = min(present, key=lambda item: (item.count, item.label.value))
    ratio = (majority.count / minority.count) if minority.count else None
    if ratio is not None and ratio > 5.0:
        warnings.append(
            f"class imbalance ratio {ratio:.2f} exceeds the 5.0 review threshold"
        )
    if minority.count < 2:
        warnings.append("at least one class has fewer than two records")
    weights = {
        item.label.value: round(total / (len(present) * item.count), 6)
        for item in present
    }
    return ClassBalanceReport(
        total=total,
        counts=counts,
        majority_label=majority.label,
        minority_label=minority.label,
        imbalance_ratio=ratio,
        missing_categories=missing,
        class_weights=weights,
        warnings=tuple(warnings),
    )


def text_length_stats(texts: Iterable[str]) -> TextLengthStats:
    lengths = sorted(len(text) for text in texts)
    if not lengths:
        return TextLengthStats(count=0)
    p95_index = min(len(lengths) - 1, math.ceil(len(lengths) * 0.95) - 1)
    return TextLengthStats(
        count=len(lengths),
        minimum=lengths[0],
        maximum=lengths[-1],
        mean=round(statistics.mean(lengths), 2),
        median=float(statistics.median(lengths)),
        p95=lengths[p95_index],
    )


def split_statistics(
    name: str,
    records: Sequence[ProcessedRecord],
    total_records: int,
) -> SplitStatistics:
    times = [record.event_time for record in records if record.event_time is not None]
    return SplitStatistics(
        name=name,
        count=len(records),
        proportion=(len(records) / total_records) if total_records else 0.0,
        label_distribution=dict(
            sorted(Counter(record.label.value for record in records).items())
        ),
        group_count=len({record.group_id for record in records}),
        time_min=min(times) if times else None,
        time_max=max(times) if times else None,
        mean_text_length=(
            round(sum(len(record.text) for record in records) / len(records), 1)
            if records
            else 0.0
        ),
    )


def build_quality_report(
    *,
    dataset_id: str,
    dataset_version: str,
    source_id: str,
    source_name: str,
    license_id: str,
    schema_version: str,
    counters: QualityCounters,
    splits: Mapping[str, Sequence[ProcessedRecord]],
    leakage: LeakageReport,
    config_hash: str,
    content_hash: str,
    warnings: Sequence[str] = (),
    limitations: Sequence[str] = (),
) -> QualityReport:
    all_records = [record for name in SPLIT_NAMES for record in splits.get(name, ())]
    overall_balance = analyze_class_balance(record.label for record in all_records)
    split_balance = {
        name: analyze_class_balance(record.label for record in splits.get(name, ()))
        for name in SPLIT_NAMES
    }
    stats = {
        name: split_statistics(name, splits.get(name, ()), len(all_records))
        for name in SPLIT_NAMES
    }
    combined_warnings = list(warnings)
    combined_warnings.extend(overall_balance.warnings)
    for name in SPLIT_NAMES:
        combined_warnings.extend(
            f"{name}: {warning}" for warning in split_balance[name].warnings
        )
    combined_warnings.extend(leakage.warnings)
    return QualityReport(
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        source_id=source_id,
        source_name=source_name,
        license_id=license_id,
        schema_version=schema_version,
        input_records=counters.input_records,
        accepted_records=counters.accepted_records,
        dropped_records=counters.dropped_records,
        dropped_by_reason=dict(sorted(counters.dropped_by_reason.items())),
        duplicates_removed=counters.duplicates_removed,
        label_conflicts=counters.label_conflicts,
        redactions=counters.redactions,
        truncated_records=counters.truncated_records,
        unknown_fields_ignored=counters.unknown_fields_ignored,
        missing_values=dict(sorted(counters.missing_values.items())),
        text_lengths=text_length_stats(record.text for record in all_records),
        label_distribution={
            item.label.value: item.count for item in overall_balance.counts
        },
        class_balance=overall_balance,
        split_balance=split_balance,
        splits=stats,
        leakage=leakage,
        warnings=tuple(dict.fromkeys(combined_warnings)),
        config_hash=config_hash,
        content_hash=content_hash,
        limitations=tuple(limitations),
    )


def write_json_report(report: BaseModel, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target


def write_markdown_report(report: QualityReport, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report.to_markdown(), encoding="utf-8")
    return target
