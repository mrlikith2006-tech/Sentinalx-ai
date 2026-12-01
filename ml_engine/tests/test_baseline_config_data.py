"""Configuration, dataset-boundary and group-aware fold tests."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from ml_engine.models.baseline.config import (
    FORBIDDEN_FEATURE_KEYS,
    FeatureSet,
    ModelFamily,
    NumericFeatureConfig,
    default_experiment_config,
)
from ml_engine.models.baseline.data import (
    BaselineDataset,
    fold_class_coverage,
    make_group_folds,
)
from ml_engine.training.schema import SecurityCategory
from ml_engine.training.splitting import SPLIT_NAMES


def test_default_experiment_is_preregistered_and_stable() -> None:
    config = default_experiment_config()
    assert len(config.models) == 15
    assert len({spec.model_id for spec in config.models}) == 15
    assert config.preprocessing.seed == config.seed == 42
    assert config.fingerprint() == (
        "sha256:27ad12936a5275bc891872e651efdade29cc70cc3651ed4a0b170a8d78468e97"
    )
    assert {spec.family for spec in config.models} == set(ModelFamily)
    assert {spec.feature_set for spec in config.models} == set(FeatureSet)
    assert not any(
        spec.family is ModelFamily.GRADIENT_BOOSTING
        and spec.feature_set is FeatureSet.TFIDF
        for spec in config.models
    )
    assert config.selected_models() == config.models


def test_forbidden_metadata_keys_are_rejected() -> None:
    for key in sorted(FORBIDDEN_FEATURE_KEYS):
        with pytest.raises(ValidationError):
            NumericFeatureConfig(allow_metadata_keys=(key,))
    with pytest.raises(ValidationError):
        NumericFeatureConfig(allow_metadata_keys=("safe_signal", "label"))
    allowed = NumericFeatureConfig(allow_metadata_keys=("safe_signal",))
    assert allowed.allow_metadata_keys == ("safe_signal",)


def test_synthetic_splits_are_isolated_and_balanced(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    dataset.assert_isolated()
    expected_counts = {"train": 48, "validation": 12, "test": 12}
    expected_labels = {category.value for category in SecurityCategory}
    for name in SPLIT_NAMES:
        view = dataset.split(name)
        assert len(view.records) == expected_counts[name]
        assert set(view.label_counts()) == expected_labels
        assert set(view.label_counts().values()) == {
            expected_counts[name] // len(expected_labels)
        }
    for left, right in (
        ("train", "validation"),
        ("train", "test"),
        ("validation", "test"),
    ):
        assert set(dataset.split(left).groups).isdisjoint(
            set(dataset.split(right).groups)
        )
        assert set(dataset.split(left).record_ids).isdisjoint(
            set(dataset.split(right).record_ids)
        )
        assert {
            record.content_hash for record in dataset.split(left).records
        }.isdisjoint(
            {record.content_hash for record in dataset.split(right).records}
        )
    content_hashes = [record.content_hash for record in dataset.all_records()]
    assert len(content_hashes) == len(set(content_hashes))
    summary = dataset.summary()
    assert summary["dataset_id"] == "synthetic-security-events"
    assert summary["split_strategy"] == "group_stratified"
    assert summary["seed"] == 42


def test_group_folds_are_deterministic_and_group_disjoint(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    first = make_group_folds(
        dataset.train.labels, dataset.train.groups, max_splits=4, seed=42
    )
    second = make_group_folds(
        dataset.train.labels, dataset.train.groups, max_splits=4, seed=42
    )
    assert first == second
    assert first.n_splits == 4
    assert len(first.folds) == 4
    all_labels = set(dataset.train.labels)
    for fold in first.folds:
        assert fold.train_indices
        assert fold.validation_indices
        assert set(fold.train_indices).isdisjoint(fold.validation_indices)
        assert set(fold.train_groups).isdisjoint(fold.validation_groups)
        assert {
            dataset.train.labels[index] for index in fold.validation_indices
        } == all_labels
        assert max(fold.train_indices + fold.validation_indices) < len(
            dataset.train.records
        )
    coverage = fold_class_coverage(dataset.train.labels, first)
    assert all(not item["missing_validation_classes"] for item in coverage)
    assert [item["fold"] for item in coverage] == [0, 1, 2, 3]


def test_group_folds_reject_degenerate_inputs() -> None:
    with pytest.raises(ValueError):
        make_group_folds(["a", "b"], ["g1", "g2"], max_splits=2)
    with pytest.raises(ValueError):
        make_group_folds(["a", "a", "a"], ["g1", "g2", "g3"], max_splits=2)
