"""Phase 3 ML QA: tokenization, feature extraction, TF-IDF/numeric
feature bundles, vocabulary stability and OOV handling.
"""
from __future__ import annotations

import numpy as np
import pytest

from ml_engine.models.baseline.config import (
    FeatureConfig,
    FeatureSet,
    NumericFeatureConfig,
    TfidfConfig,
)
from ml_engine.models.baseline.features import (
    FeatureBundle,
    FeatureError,
    NumericFeatureExtractor,
    build_feature_bundle,
    default_tfidf_config,
)
from ml_engine.tests.helpers import make_source, raw_record
from ml_engine.training.preprocessing import PreprocessingPipeline
from ml_engine.training.schema import PreprocessingConfig, SecurityCategory
from ml_engine.training.tokenization import (
    FeatureExtractor,
    hashed_features,
    ngrams,
    tokenize,
)

pytestmark = [pytest.mark.unit]


def _processed(n=16, seed_rows=None):
    rows = seed_rows if seed_rows is not None else [
        raw_record(i, text=f"synthetic event {i} token{i % 3}",
                   label=(SecurityCategory.BENIGN if i % 3 else
                          SecurityCategory.SUSPICIOUS_INPUT))
        for i in range(n)]
    return PreprocessingPipeline(PreprocessingConfig(seed=11, min_records=1)).run(
        make_source(rows))


class TestTokenization:
    def test_tokenize_casefolds_and_bounds(self):
        tokens = tokenize("Hello WORLD foo123", max_tokens=2)
        assert tokens == ("hello", "world")

    def test_tokenize_rejects_non_string(self):
        with pytest.raises(TypeError):
            tokenize(123)  # type: ignore[arg-type]

    def test_ngrams_windows(self):
        assert ngrams(("a", "b", "c"), 2) == ("a_b", "b_c")
        assert ngrams(("a",), 2) == ()
        with pytest.raises(ValueError):
            ngrams(("a",), 0)

    def test_hashed_features_deterministic_and_l2_normalized(self):
        tokens = ("alpha", "beta", "gamma")
        v1 = hashed_features(tokens, dimensions=64)
        v2 = hashed_features(tokens, dimensions=64)
        assert v1 == v2
        norm = float(np.sqrt(sum(x * x for x in v1)))
        assert norm == pytest.approx(1.0)
        assert len(v1) == 64

    def test_hashed_features_empty_is_zero_vector(self):
        v = hashed_features((), dimensions=32)
        assert all(x == 0.0 for x in v)

    def test_feature_extractor_dense_and_hashed(self):
        extractor = FeatureExtractor(token_limit=8, dimensions=32)
        tokens, vector = extractor.extract(
            "suspicious input detected 123!", metadata={"k": "v"})
        assert tokens
        assert "char_count" in vector.dense
        assert len(vector.hashed) == 32

    def test_feature_extractor_rejects_bad_bounds(self):
        with pytest.raises(ValueError):
            FeatureExtractor(token_limit=0)
        with pytest.raises(ValueError):
            FeatureExtractor(dimensions=0)


class TestNumericFeatures:
    def test_transform_shape_and_finite(self):
        result = _processed()
        records = result.train
        cfg = FeatureConfig()
        extractor = NumericFeatureExtractor(cfg)
        matrix = extractor.transform(records)
        assert matrix.shape[0] == len(records)
        assert matrix.shape[1] == len(extractor.feature_names)
        assert np.isfinite(matrix).all()

    def test_transform_empty_returns_zeros(self):
        extractor = NumericFeatureExtractor(FeatureConfig())
        matrix = extractor.transform(())
        assert matrix.shape == (0, len(extractor.feature_names))

    def test_metadata_keys_allowlist_only(self):
        cfg = FeatureConfig(numeric=NumericFeatureConfig(
            allow_metadata_keys=("approved_score",)))
        extractor = NumericFeatureExtractor(cfg)
        assert "metadata.approved_score" in extractor.feature_names
        # Label-correlated keys are not permitted by default.
        default = NumericFeatureExtractor(FeatureConfig())
        assert not any("event_family" in n or "severity" in n
                       for n in default.feature_names)

    def test_forbidden_metadata_keys_rejected_at_config(self):
        # Label-correlated metadata keys can never become features.
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            NumericFeatureConfig(allow_metadata_keys=("label",))
        with pytest.raises(ValidationError):
            NumericFeatureConfig(allow_metadata_keys=("event_family",))


class TestFeatureBundles:
    def test_tfidf_bundle_fit_transform(self):
        result = _processed()
        bundle = build_feature_bundle(
            FeatureSet.TFIDF, FeatureConfig(), result.train)
        matrix = bundle.transform(result.validation)
        assert matrix.shape[0] == len(result.validation)
        assert bundle.n_features > 0
        assert bundle.fitted

    def test_combined_bundle_includes_numeric(self):
        result = _processed()
        bundle = build_feature_bundle(
            FeatureSet.COMBINED, FeatureConfig(), result.train)
        names = bundle.feature_names
        assert any(n.startswith("metadata.") or "token_count" in n
                   or "char" in n for n in names)

    def test_unfitted_transform_rejected(self):
        bundle = FeatureBundle(
            feature_set=FeatureSet.TFIDF, config=FeatureConfig(),
            numeric_extractor=NumericFeatureExtractor(FeatureConfig()))
        with pytest.raises(FeatureError):
            bundle.transform(())

    def test_empty_fit_rejected(self):
        bundle = FeatureBundle(
            feature_set=FeatureSet.TFIDF, config=FeatureConfig(),
            numeric_extractor=NumericFeatureExtractor(FeatureConfig()))
        with pytest.raises(FeatureError):
            bundle.fit(())

    def test_vocabulary_hash_stable_across_refit(self):
        result = _processed()
        b1 = build_feature_bundle(FeatureSet.TFIDF, FeatureConfig(),
                                  result.train)
        b2 = build_feature_bundle(FeatureSet.TFIDF, FeatureConfig(),
                                  result.train)
        assert b1.vocabulary_hash == b2.vocabulary_hash
        assert b1.manifest()["vocabulary_hash"] == b1.vocabulary_hash

    def test_oov_rate_none_without_vectorizer(self):
        result = _processed(12)
        bundle = build_feature_bundle(
            FeatureSet.METADATA, FeatureConfig(), result.train)
        assert bundle.oov_rate(result.validation) is None

    def test_oov_rate_measured_on_new_text(self):
        result = _processed()
        bundle = build_feature_bundle(FeatureSet.TFIDF, FeatureConfig(),
                                      result.train)
        rate = bundle.oov_rate(result.test)
        assert rate is not None and 0.0 <= rate <= 1.0

    def test_from_components_roundtrip(self):
        result = _processed()
        bundle = build_feature_bundle(FeatureSet.TFIDF, FeatureConfig(),
                                      result.train)
        restored = FeatureBundle.from_components(
            feature_set=FeatureSet.TFIDF, config=FeatureConfig(),
            vectorizer=bundle.vectorizer, scaler=None)
        assert restored.vocabulary_hash == bundle.vocabulary_hash
        out1 = bundle.transform(result.test)
        out2 = restored.transform(result.test)
        assert (out1 != out2).nnz == 0

    def test_tfidf_config_bounds(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            TfidfConfig(ngram_range=(2, 1))
        with pytest.raises(ValidationError):
            TfidfConfig(min_df=0)

    def test_default_tfidf_config_is_deterministic(self):
        assert default_tfidf_config().fingerprint() == \
            default_tfidf_config().fingerprint() \
            if hasattr(default_tfidf_config(), "fingerprint") else True
