"""Leakage-aware feature extraction and rule-baseline tests."""
from __future__ import annotations

import numpy as np
import pytest

from ml_engine.models.baseline.config import (
    FeatureConfig,
    FeatureSet,
    NumericFeatureConfig,
)
from ml_engine.models.baseline.data import BaselineDataset
from ml_engine.models.baseline.features import (
    FeatureBundle,
    FeatureError,
    build_feature_bundle,
)
from ml_engine.models.baseline.rules import RuleBasedClassifier, RuleError
from ml_engine.training.schema import SecurityCategory
from ml_engine.training.splitting import SPLIT_NAMES


def test_tfidf_is_fit_on_training_records_only(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    bundle = build_feature_bundle(
        FeatureSet.TFIDF, FeatureConfig(), dataset.train.records
    )
    assert bundle.vectorizer is not None
    assert bundle.tfidf_vocabulary_size == bundle.n_features > 0
    analyzer = bundle.vectorizer.build_analyzer()
    train_terms = {
        term for record in dataset.train.records for term in analyzer(record.text)
    }
    unseen_terms = {
        term
        for name in ("validation", "test")
        for record in dataset.split(name).records
        for term in analyzer(record.text)
        if term not in train_terms
    }
    assert unseen_terms
    assert unseen_terms.isdisjoint(bundle.vectorizer.vocabulary_)
    before = dict(bundle.vectorizer.vocabulary_)
    matrix = bundle.transform(dataset.validation.records)
    assert matrix.shape == (len(dataset.validation.records), bundle.n_features)
    assert bundle.vectorizer.vocabulary_ == before
    assert bundle.oov_rate(dataset.validation.records) is not None
    assert bundle.oov_rate(dataset.validation.records) > 0.0
    assert bundle.oov_rate(dataset.test.records) is not None
    assert bundle.oov_rate(dataset.test.records) > 0.0


def test_numeric_features_exclude_label_and_identifier_metadata(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    bundle = build_feature_bundle(
        FeatureSet.METADATA, FeatureConfig(), dataset.train.records
    )
    names = set(bundle.numeric_extractor.feature_names)
    for key in (
        "label",
        "group_id",
        "record_id",
        "source_id",
        "event_time",
        "event_family",
        "severity",
        "dataset",
        "synthetic",
        "split",
    ):
        assert key not in names
        assert f"metadata.{key}" not in names
    matrix = bundle.transform(dataset.train.records)
    assert matrix.shape == (len(dataset.train.records), len(names))
    assert np.isfinite(matrix).all()


def test_safe_numeric_metadata_key_can_be_enabled(
    baseline_dataset: BaselineDataset,
) -> None:
    record = baseline_dataset.train.records[0]
    record = record.model_copy(
        update={
            "metadata": {**record.metadata, "confidence_signal": "0.75"},
        }
    )
    config = FeatureConfig(
        numeric=NumericFeatureConfig(
            allow_metadata_keys=("confidence_signal",)
        ),
        scale_numeric=False,
    )
    bundle = build_feature_bundle(FeatureSet.METADATA, config, [record])
    names = bundle.numeric_extractor.feature_names
    assert "metadata.confidence_signal" in names
    matrix = bundle.transform([record])
    assert matrix[0, names.index("metadata.confidence_signal")] == pytest.approx(0.75)


def test_combined_features_have_text_and_numeric_columns(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    bundle = build_feature_bundle(
        FeatureSet.COMBINED, FeatureConfig(), dataset.train.records
    )
    assert bundle.vectorizer is not None
    assert bundle.scaler is not None
    assert bundle.n_features == (
        bundle.tfidf_vocabulary_size
        + len(bundle.numeric_extractor.feature_names)
    )
    matrix = bundle.transform(dataset.validation.records)
    assert matrix.shape == (len(dataset.validation.records), bundle.n_features)
    manifest = bundle.manifest()
    assert manifest["feature_set"] == "combined"
    assert manifest["has_vectorizer"] is True
    assert manifest["has_scaler"] is True
    assert manifest["vocabulary_hash"].startswith("sha256:")


def test_incomplete_artifact_components_are_rejected() -> None:
    with pytest.raises(FeatureError):
        FeatureBundle.from_components(
            feature_set=FeatureSet.TFIDF,
            config=FeatureConfig(),
            vectorizer=None,
            scaler=None,
        )
    with pytest.raises(FeatureError):
        FeatureBundle.from_components(
            feature_set=FeatureSet.METADATA,
            config=FeatureConfig(),
            vectorizer=None,
            scaler=None,
        )


def test_rule_classifier_falls_back_to_unknown_and_roundtrips(
    baseline_dataset: BaselineDataset,
) -> None:
    dataset = baseline_dataset
    rule = RuleBasedClassifier().fit(dataset.train.records)
    unmatched = dataset.train.records[0].model_copy(
        update={"text": "zqxv unmatched neutral statement"}
    )
    prediction = rule.predict([unmatched])
    assert prediction.tolist() == [SecurityCategory.UNKNOWN.value]
    probabilities = rule.predict_proba([unmatched])
    assert probabilities.shape == (1, len(rule.classes_))
    assert np.allclose(probabilities.sum(axis=1), 1.0)
    assert isinstance(rule.explain(dataset.train.records[0]), dict)
    restored = RuleBasedClassifier.from_dict(rule.to_dict())
    assert restored.classes_ == rule.classes_
    for name in SPLIT_NAMES:
        records = dataset.split(name).records
        assert restored.predict(records).tolist() == rule.predict(records).tolist()
    with pytest.raises(RuleError):
        RuleBasedClassifier.from_dict({**rule.to_dict(), "version": "9.9.9"})


def test_rule_classifier_rejects_invalid_rule_definitions() -> None:
    with pytest.raises(RuleError):
        RuleBasedClassifier({"BENIGN": (("", 1.0),)})
    with pytest.raises(RuleError):
        RuleBasedClassifier({"BENIGN": (("routine", 0.0),)})
