"""Dataset adapter for transformer fine-tuning.

The adapter reuses the approved Phase 3 preprocessing pipeline, so the
transformer experiment sees exactly the same normalized records and the same
group-isolated 48/12/12 split as the baseline experiment. No external dataset
is fetched, and the held-out test split is exposed only to the final evaluator.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ml_engine.training.preprocessing import (
    PreprocessingPipeline,
    PreprocessingResult,
)
from ml_engine.training.schema import PreprocessingConfig, ProcessedRecord
from ml_engine.training.splitting import SPLIT_NAMES, check_leakage
from ml_engine.training.synthetic import SyntheticSecurityEventSource

REFERENCE_DATASET_ID = "synthetic-security-events"
REFERENCE_DATASET_VERSION = "1.0.0"
REFERENCE_SPLIT_COUNTS: Mapping[str, int] = {
    "train": 48,
    "validation": 12,
    "test": 12,
}
REFERENCE_PER_CLASS_COUNTS: Mapping[str, int] = {
    "train": 8,
    "validation": 2,
    "test": 2,
}
REFERENCE_LABELS: tuple[str, ...] = (
    "BEHAVIORAL_ANOMALY",
    "BENIGN",
    "POLICY_VIOLATION",
    "PRIVACY_RISK",
    "SUSPICIOUS_INPUT",
    "UNKNOWN",
)


class TransformerDataError(ValueError):
    """The dataset cannot support the pre-registered transformer protocol."""


@dataclass(frozen=True)
class TransformerSplit:
    """Read-only view over one split."""

    name: str
    records: tuple[ProcessedRecord, ...]

    @property
    def texts(self) -> tuple[str, ...]:
        return tuple(record.text for record in self.records)

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(record.label.value for record in self.records)

    @property
    def groups(self) -> tuple[str, ...]:
        return tuple(record.group_id for record in self.records)

    @property
    def record_ids(self) -> tuple[str, ...]:
        return tuple(record.record_id for record in self.records)

    def label_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for label in self.labels:
            counts[label] = counts.get(label, 0) + 1
        return dict(sorted(counts.items()))

    def group_count(self) -> int:
        return len(set(self.groups))


@dataclass(frozen=True)
class TransformerDataset:
    """The approved preprocessing result with split accessors."""

    result: PreprocessingResult
    splits: Mapping[str, TransformerSplit] = field(init=False)

    def __post_init__(self) -> None:
        splits = {
            name: TransformerSplit(name=name, records=tuple(self.result.split(name)))
            for name in SPLIT_NAMES
        }
        object.__setattr__(self, "splits", splits)

    @property
    def train(self) -> TransformerSplit:
        return self.splits["train"]

    @property
    def validation(self) -> TransformerSplit:
        return self.splits["validation"]

    @property
    def test(self) -> TransformerSplit:
        return self.splits["test"]

    def split(self, name: str) -> TransformerSplit:
        try:
            return self.splits[name]
        except KeyError as exc:
            raise KeyError(f"unknown split {name!r}") from exc

    @property
    def classes(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.train.labels)))

    def assert_isolated(self) -> None:
        report = check_leakage(
            {name: view.records for name, view in self.splits.items()},
            strategy=self.result.config.split_strategy,
            allow_group_overlap=self.result.config.allow_group_overlap,
            allow_temporal_overlap=self.result.config.allow_temporal_overlap,
        )
        report.assert_clean()
        for left, right in (
            ("train", "validation"),
            ("train", "test"),
            ("validation", "test"),
        ):
            if set(self.split(left).groups) & set(self.split(right).groups):
                raise TransformerDataError(
                    f"group overlap between {left} and {right}"
                )
            if set(self.split(left).record_ids) & set(self.split(right).record_ids):
                raise TransformerDataError(
                    f"record overlap between {left} and {right}"
                )

    def assert_reference_split(self) -> None:
        """Fail if the pre-registered synthetic split changed."""
        manifest = self.result.manifest
        if manifest.dataset_id != REFERENCE_DATASET_ID:
            raise TransformerDataError(
                f"expected dataset {REFERENCE_DATASET_ID!r}, got {manifest.dataset_id!r}"
            )
        if manifest.version != REFERENCE_DATASET_VERSION:
            raise TransformerDataError(
                f"expected dataset version {REFERENCE_DATASET_VERSION!r}, "
                f"got {manifest.version!r}"
            )
        for name, expected in REFERENCE_SPLIT_COUNTS.items():
            actual = len(self.split(name).records)
            if actual != expected:
                raise TransformerDataError(
                    f"expected {expected} {name} records, got {actual}"
                )
            labels = self.split(name).label_counts()
            if set(labels) != set(REFERENCE_LABELS):
                raise TransformerDataError(
                    f"{name} split does not contain the full label taxonomy"
                )
            expected_per_class = REFERENCE_PER_CLASS_COUNTS[name]
            if set(labels.values()) != {expected_per_class}:
                raise TransformerDataError(
                    f"{name} split is not balanced at {expected_per_class} "
                    f"records per class: {labels}"
                )
        self.assert_isolated()

    def summary(self) -> dict[str, Any]:
        manifest = self.result.manifest
        return {
            "dataset_id": manifest.dataset_id,
            "dataset_version": manifest.version,
            "content_hash": manifest.content_hash,
            "config_hash": manifest.pipeline.config_hash,
            "label_taxonomy": manifest.label_taxonomy,
            "split_strategy": self.result.config.split_strategy,
            "seed": self.result.config.seed,
            "licence_id": manifest.research_reference.license_id,
            "splits": {
                name: {
                    "records": len(view.records),
                    "groups": view.group_count(),
                    "labels": view.label_counts(),
                }
                for name, view in self.splits.items()
            },
            "leakage_clean": self.result.leakage.clean,
        }


def load_transformer_dataset(
    config: PreprocessingConfig | None = None,
    *,
    require_reference_split: bool = True,
) -> TransformerDataset:
    """Run the approved synthetic source through the Phase 3 pipeline."""
    resolved = config or PreprocessingConfig(seed=42)
    result = PreprocessingPipeline(resolved).run(SyntheticSecurityEventSource())
    dataset = TransformerDataset(result=result)
    dataset.assert_isolated()
    if require_reference_split:
        dataset.assert_reference_split()
    return dataset
