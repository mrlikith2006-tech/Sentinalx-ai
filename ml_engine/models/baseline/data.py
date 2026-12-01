"""Dataset adapter and group-aware cross-validation folds.

The adapter preserves the Phase 3 boundary: the held-out test split is never
used to fit a feature pipeline, select hyperparameters or calibrate a model.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

from ml_engine.models.baseline.config import BaselineConfigError
from ml_engine.training.preprocessing import PreprocessingPipeline, PreprocessingResult
from ml_engine.training.schema import PreprocessingConfig, ProcessedRecord
from ml_engine.training.splitting import SPLIT_NAMES, check_leakage
from ml_engine.training.synthetic import SyntheticSecurityEventSource


@dataclass(frozen=True)
class SplitView:
    """Read-only view over one processed split."""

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
class Fold:
    """One group-disjoint train/validation fold of the training split."""

    index: int
    train_indices: tuple[int, ...]
    validation_indices: tuple[int, ...]
    train_groups: tuple[str, ...]
    validation_groups: tuple[str, ...]


@dataclass(frozen=True)
class FoldAssignment:
    folds: tuple[Fold, ...]
    n_splits: int
    warnings: tuple[str, ...] = ()

    def as_sklearn(self) -> tuple[tuple[np.ndarray, np.ndarray], ...]:
        return tuple(
            (
                np.asarray(fold.train_indices, dtype=int),
                np.asarray(fold.validation_indices, dtype=int),
            )
            for fold in self.folds
        )


@dataclass(frozen=True)
class BaselineDataset:
    """The canonical Phase 3 result with convenient split accessors."""

    result: PreprocessingResult
    split_views: dict[str, SplitView] = field(init=False)

    def __post_init__(self) -> None:
        views = {
            name: SplitView(name=name, records=tuple(self.result.split(name)))
            for name in SPLIT_NAMES
        }
        object.__setattr__(self, "split_views", views)

    @property
    def train(self) -> SplitView:
        return self.split_views["train"]

    @property
    def validation(self) -> SplitView:
        return self.split_views["validation"]

    @property
    def test(self) -> SplitView:
        return self.split_views["test"]

    def split(self, name: str) -> SplitView:
        try:
            return self.split_views[name]
        except KeyError as exc:
            raise KeyError(f"unknown split {name!r}") from exc

    def all_records(self) -> tuple[ProcessedRecord, ...]:
        return tuple(
            record for name in SPLIT_NAMES for record in self.split_views[name].records
        )

    def assert_isolated(self) -> None:
        """Fail if the split violates group, content or identifier isolation."""
        report = check_leakage(
            {name: view.records for name, view in self.split_views.items()},
            strategy=self.result.config.split_strategy,
        )
        report.assert_clean()
        train_groups = set(self.train.groups)
        validation_groups = set(self.validation.groups)
        test_groups = set(self.test.groups)
        for left_name, left, right_name, right in (
            ("train", train_groups, "validation", validation_groups),
            ("train", train_groups, "test", test_groups),
            ("validation", validation_groups, "test", test_groups),
        ):
            overlap = left & right
            if overlap:
                raise BaselineConfigError(
                    f"group overlap between {left_name} and {right_name}: "
                    f"{sorted(overlap)[:5]}"
                )

    def summary(self) -> dict[str, object]:
        return {
            "dataset_id": self.result.manifest.dataset_id,
            "dataset_version": self.result.manifest.version,
            "content_hash": self.result.manifest.content_hash,
            "config_hash": self.result.manifest.pipeline.config_hash,
            "split_strategy": self.result.config.split_strategy,
            "seed": self.result.config.seed,
            "splits": {
                name: {
                    "records": len(view.records),
                    "groups": view.group_count(),
                    "labels": view.label_counts(),
                }
                for name, view in self.split_views.items()
            },
        }


def load_synthetic_dataset(config: PreprocessingConfig | None = None) -> BaselineDataset:
    """Run the approved synthetic source through the Phase 3 pipeline."""
    resolved = config or PreprocessingConfig(seed=42)
    result = PreprocessingPipeline(resolved).run(SyntheticSecurityEventSource())
    dataset = BaselineDataset(result=result)
    dataset.assert_isolated()
    return dataset


def make_group_folds(
    labels: Sequence[str],
    groups: Sequence[str],
    *,
    max_splits: int = 4,
    seed: int = 42,
) -> FoldAssignment:
    """Build deterministic, group-disjoint, class-aware CV folds.

    ``StratifiedGroupKFold`` is asked for the largest feasible number of folds.
    A candidate is preferred when every class is represented in both the
    training and validation side of every fold. The function never receives the
    held-out test records.
    """
    if len(labels) != len(groups):
        raise ValueError("labels and groups must have the same length")
    if len(labels) < 3:
        raise ValueError("at least three training records are required for CV")
    if len(set(labels)) < 2:
        raise ValueError("at least two classes are required for CV")

    y = np.asarray(labels, dtype=object)
    group_array = np.asarray(groups, dtype=object)
    target = min(max_splits, len(y))
    best: tuple[tuple[int, int, int], int, tuple[Fold, ...]] | None = None
    warnings: list[str] = []
    last_error: Exception | None = None

    for n_splits in range(target, 1, -1):
        try:
            splitter = StratifiedGroupKFold(
                n_splits=n_splits, shuffle=True, random_state=seed
            )
            raw_folds = list(splitter.split(np.zeros(len(y)), y, groups=group_array))
        except ValueError as exc:  # pragma: no cover - sklearn version dependent
            last_error = exc
            continue
        folds: list[Fold] = []
        all_val_classes = True
        minimum_validation_class = len(y)
        groups_disjoint = True
        for index, (train_idx, validation_idx) in enumerate(raw_folds):
            train_set = set(train_idx.tolist())
            validation_set = set(validation_idx.tolist())
            if not train_set or not validation_set or train_set & validation_set:
                groups_disjoint = False
                break
            train_groups = {str(group_array[i]) for i in train_set}
            validation_groups = {str(group_array[i]) for i in validation_set}
            if train_groups & validation_groups:
                groups_disjoint = False
                break
            validation_labels = {str(y[i]) for i in validation_set}
            if validation_labels != set(y.tolist()):
                all_val_classes = False
            counts = [
                sum(1 for i in validation_set if str(y[i]) == label)
                for label in set(y.tolist())
            ]
            minimum_validation_class = min(minimum_validation_class, min(counts, default=0))
            folds.append(
                Fold(
                    index=index,
                    train_indices=tuple(sorted(train_set)),
                    validation_indices=tuple(sorted(validation_set)),
                    train_groups=tuple(sorted(train_groups)),
                    validation_groups=tuple(sorted(validation_groups)),
                )
            )
        if not groups_disjoint or not folds:
            continue
        if any(
            not set(fold.train_groups).isdisjoint(fold.validation_groups)
            for fold in folds
        ):
            continue
        score = (
            1 if all_val_classes else 0,
            minimum_validation_class,
            n_splits,
        )
        if best is None or score > best[0]:
            best = (score, n_splits, tuple(folds))
            if all_val_classes:
                break

    if best is None:
        detail = f": {last_error}" if last_error else ""
        raise BaselineConfigError(
            f"could not build group-aware cross-validation folds{detail}"
        )
    score, n_splits, folds = best
    if not score[0]:
        warnings.append(
            "at least one CV fold has a class missing from its validation side; "
            "macro-F1 is computed over labels present in that fold"
        )
    if any(len(fold.validation_groups) < 2 for fold in folds):
        warnings.append("a CV fold contains fewer than two validation groups")
    return FoldAssignment(folds=folds, n_splits=n_splits, warnings=tuple(warnings))


def fold_class_coverage(
    labels: Sequence[str], assignment: FoldAssignment
) -> list[dict[str, object]]:
    """Describe class coverage for reporting, not for model selection."""
    y = np.asarray(labels, dtype=object)
    coverage: list[dict[str, object]] = []
    for fold in assignment.folds:
        train_labels = {str(y[i]) for i in fold.train_indices}
        validation_labels = {str(y[i]) for i in fold.validation_indices}
        coverage.append(
            {
                "fold": fold.index,
                "train_records": len(fold.train_indices),
                "validation_records": len(fold.validation_indices),
                "train_classes": sorted(train_labels),
                "validation_classes": sorted(validation_labels),
                "missing_validation_classes": sorted(
                    set(y.tolist()) - validation_labels
                ),
            }
        )
    return coverage


def sorted_unique(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))
