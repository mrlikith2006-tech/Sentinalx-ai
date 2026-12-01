"""Leakage-aware TF-IDF and numeric event-feature pipelines.

The TF-IDF vocabulary and numeric scaler are fit on the training split only.
The numeric extractor intentionally ignores labels, group identifiers, event
timestamps and the synthetic ``event_family``/``severity`` metadata fields.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import StandardScaler

from ml_engine.models.baseline.config import (
    FORBIDDEN_FEATURE_KEYS,
    FeatureConfig,
    FeatureSet,
    TfidfConfig,
)
from ml_engine.training.schema import ProcessedRecord, canonical_json

_WORD_PATTERN = re.compile(r"[A-Za-z0-9']+")


class FeatureError(ValueError):
    """A feature pipeline is invalid or was used before fitting."""


def _safe_ratio(numerator: float, denominator: float) -> float:
    return float(numerator / denominator) if denominator else 0.0


def _text_statistics(text: str) -> dict[str, float]:
    words = _WORD_PATTERN.findall(text)
    word_lengths = [len(word) for word in words]
    characters = len(text)
    digits = sum(character.isdigit() for character in text)
    uppercase = sum(character.isupper() for character in text)
    punctuation = sum(
        1 for character in text if not character.isalnum() and not character.isspace()
    )
    unique_words = len({word.casefold() for word in words})
    return {
        "word_count": float(len(words)),
        "unique_word_ratio": _safe_ratio(unique_words, len(words)),
        "digit_ratio": _safe_ratio(digits, characters),
        "uppercase_ratio": _safe_ratio(uppercase, characters),
        "punctuation_ratio": _safe_ratio(punctuation, characters),
        "mean_word_length": _safe_ratio(sum(word_lengths), len(words)),
        "max_word_length": float(max(word_lengths, default=0)),
    }


class NumericFeatureExtractor:
    """Stateless, deterministic numeric features for processed records."""

    def __init__(self, config: FeatureConfig) -> None:
        self.config = config
        self.numeric_config = config.numeric
        self.feature_names = self._feature_names()

    def _feature_names(self) -> tuple[str, ...]:
        cfg = self.numeric_config
        names: list[str] = []
        if cfg.token_count:
            names.append("token_count_scaled")
        if cfg.character_count:
            names.append("character_count_scaled")
        if cfg.word_count:
            names.append("word_count_scaled")
        if cfg.unique_word_ratio:
            names.append("unique_word_ratio")
        if cfg.digit_ratio:
            names.append("digit_ratio")
        if cfg.uppercase_ratio:
            names.append("uppercase_ratio")
        if cfg.punctuation_ratio:
            names.append("punctuation_ratio")
        if cfg.mean_word_length:
            names.append("mean_word_length_scaled")
        if cfg.max_word_length:
            names.append("max_word_length_scaled")
        if cfg.redactions:
            names.append("redactions_scaled")
        if cfg.truncated:
            names.append("truncated")
        if cfg.metadata_count:
            names.append("metadata_count_scaled")
        for key in cfg.allow_metadata_keys:
            names.append(f"metadata.{key}")
        return tuple(names)

    def transform_one(self, record: ProcessedRecord) -> np.ndarray:
        cfg = self.numeric_config
        stats = _text_statistics(record.text)
        values: list[float] = []
        if cfg.token_count:
            values.append(record.token_count / 100.0)
        if cfg.character_count:
            values.append(len(record.text) / 1_000.0)
        if cfg.word_count:
            values.append(stats["word_count"] / 100.0)
        if cfg.unique_word_ratio:
            values.append(stats["unique_word_ratio"])
        if cfg.digit_ratio:
            values.append(stats["digit_ratio"])
        if cfg.uppercase_ratio:
            values.append(stats["uppercase_ratio"])
        if cfg.punctuation_ratio:
            values.append(stats["punctuation_ratio"])
        if cfg.mean_word_length:
            values.append(stats["mean_word_length"] / 20.0)
        if cfg.max_word_length:
            values.append(stats["max_word_length"] / 50.0)
        if cfg.redactions:
            values.append(record.redactions / 10.0)
        if cfg.truncated:
            values.append(1.0 if record.truncated else 0.0)
        if cfg.metadata_count:
            values.append(len(record.metadata) / 32.0)
        for key in cfg.allow_metadata_keys:
            raw = record.metadata.get(key)
            try:
                parsed = float(raw) if raw is not None and raw != "" else 0.0
            except (TypeError, ValueError):
                parsed = 0.0
            values.append(parsed if math.isfinite(parsed) else 0.0)
        if len(values) != len(self.feature_names):
            raise FeatureError("numeric feature count does not match feature names")
        return np.asarray(values, dtype=np.float64)

    def transform(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        if not records:
            return np.zeros((0, len(self.feature_names)), dtype=np.float64)
        matrix = np.vstack([self.transform_one(record) for record in records])
        if not np.isfinite(matrix).all():
            raise FeatureError("numeric features contain a non-finite value")
        return matrix


@dataclass
class FeatureBundle:
    """Fitted text/numeric feature pipeline plus its reproducibility metadata."""

    feature_set: FeatureSet
    config: FeatureConfig
    numeric_extractor: NumericFeatureExtractor
    vectorizer: TfidfVectorizer | None = None
    scaler: StandardScaler | None = None
    n_features: int = 0
    feature_names: tuple[str, ...] = ()
    fitted: bool = False

    def fit(self, records: Sequence[ProcessedRecord]) -> FeatureBundle:
        if not records:
            raise FeatureError("cannot fit features on an empty split")
        texts = [record.text for record in records]
        if self.feature_set in (FeatureSet.TFIDF, FeatureSet.COMBINED):
            self.vectorizer = TfidfVectorizer(**self.config.tfidf.to_sklearn())
            self.vectorizer.fit(texts)
        numeric = self.numeric_extractor.transform(records)
        if (
            self.feature_set in (FeatureSet.METADATA, FeatureSet.COMBINED)
            and self.config.scale_numeric
        ):
            self.scaler = StandardScaler()
            self.scaler.fit(numeric)
        self.fitted = True
        transformed = self.transform(records)
        self.n_features = int(transformed.shape[1])
        self.feature_names = self._compute_feature_names()
        self._assert_safe_feature_names()
        return self

    def transform(self, records: Sequence[ProcessedRecord]):
        if not self.fitted:
            raise FeatureError("feature bundle must be fitted before transform")
        text_matrix = None
        if self.feature_set in (FeatureSet.TFIDF, FeatureSet.COMBINED):
            if self.vectorizer is None:
                raise FeatureError("TF-IDF feature set has no fitted vectorizer")
            text_matrix = self.vectorizer.transform([record.text for record in records])
        numeric_matrix = None
        if self.feature_set in (FeatureSet.METADATA, FeatureSet.COMBINED):
            numeric_matrix = self.numeric_extractor.transform(records)
            if self.config.scale_numeric:
                if self.scaler is None:
                    raise FeatureError("numeric feature set has no fitted scaler")
                numeric_matrix = self.scaler.transform(numeric_matrix)
        if text_matrix is not None and numeric_matrix is not None:
            return sparse.hstack(
                [text_matrix, sparse.csr_matrix(numeric_matrix)], format="csr"
            )
        if text_matrix is not None:
            return text_matrix
        if numeric_matrix is not None:
            return numeric_matrix
        raise FeatureError("feature set has no component")

    def _compute_feature_names(self) -> tuple[str, ...]:
        names: list[str] = []
        if self.feature_set in (FeatureSet.TFIDF, FeatureSet.COMBINED):
            if self.vectorizer is None:
                raise FeatureError("TF-IDF feature set has no fitted vectorizer")
            names.extend(str(item) for item in self.vectorizer.get_feature_names_out())
        if self.feature_set in (FeatureSet.METADATA, FeatureSet.COMBINED):
            names.extend(self.numeric_extractor.feature_names)
        return tuple(names)

    def _assert_safe_feature_names(self) -> None:
        # TF-IDF tokens are observed text, not metadata fields. Only the numeric
        # extractor's configured names can accidentally encode identifiers or
        # labels, so the forbidden-key policy applies there.
        forbidden = FORBIDDEN_FEATURE_KEYS
        for name in self.numeric_extractor.feature_names:
            normalized = name.casefold()
            if normalized in forbidden:
                raise FeatureError(f"numeric feature {name!r} is forbidden")
            if normalized.startswith("metadata."):
                key = normalized.split(".", 1)[1]
                if key in forbidden:
                    raise FeatureError(f"metadata feature {name!r} is forbidden")

    @property
    def vocabulary_hash(self) -> str:
        payload = {
            "feature_set": self.feature_set.value,
            "n_features": self.n_features,
            "feature_names": list(self.feature_names),
        }
        return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()

    @property
    def tfidf_vocabulary_size(self) -> int:
        if self.vectorizer is None:
            return 0
        return len(self.vectorizer.vocabulary_)

    def oov_rate(self, records: Sequence[ProcessedRecord]) -> float | None:
        """Mean fraction of analyzed terms absent from the training vocabulary."""
        if self.vectorizer is None or not records:
            return None
        vocabulary = set(self.vectorizer.vocabulary_)
        analyzer = self.vectorizer.build_analyzer()
        rates: list[float] = []
        for record in records:
            terms = analyzer(record.text)
            if not terms:
                rates.append(0.0)
                continue
            missing = sum(1 for term in terms if term not in vocabulary)
            rates.append(missing / len(terms))
        return float(np.mean(rates)) if rates else None

    def manifest(self) -> dict[str, Any]:
        return {
            "feature_set": self.feature_set.value,
            "feature_config": self.config.model_dump(mode="json"),
            "n_features": self.n_features,
            "vocabulary_hash": self.vocabulary_hash,
            "tfidf_vocabulary_size": self.tfidf_vocabulary_size,
            "numeric_feature_names": list(self.numeric_extractor.feature_names),
            "has_vectorizer": self.vectorizer is not None,
            "has_scaler": self.scaler is not None,
        }

    @classmethod
    def from_components(
        cls,
        *,
        feature_set: FeatureSet,
        config: FeatureConfig,
        vectorizer: TfidfVectorizer | None,
        scaler: StandardScaler | None,
    ) -> FeatureBundle:
        bundle = cls(
            feature_set=feature_set,
            config=config,
            numeric_extractor=NumericFeatureExtractor(config),
            vectorizer=vectorizer,
            scaler=scaler,
            fitted=True,
        )
        if feature_set in (FeatureSet.TFIDF, FeatureSet.COMBINED) and vectorizer is None:
            raise FeatureError("TF-IDF artifact is missing its vectorizer")
        if (
            feature_set in (FeatureSet.METADATA, FeatureSet.COMBINED)
            and config.scale_numeric
            and scaler is None
        ):
            raise FeatureError("scaled numeric artifact is missing its scaler")
        # Resolve dimensions and names without needing training records.
        if vectorizer is not None:
            text_dimensions = len(vectorizer.get_feature_names_out())
        else:
            text_dimensions = 0
        numeric_dimensions = len(bundle.numeric_extractor.feature_names)
        bundle.n_features = (
            text_dimensions + numeric_dimensions
            if feature_set is FeatureSet.COMBINED
            else text_dimensions if feature_set is FeatureSet.TFIDF else numeric_dimensions
        )
        bundle.feature_names = bundle._compute_feature_names()
        bundle._assert_safe_feature_names()
        return bundle


def build_feature_bundle(
    feature_set: FeatureSet,
    config: FeatureConfig,
    train_records: Sequence[ProcessedRecord],
) -> FeatureBundle:
    bundle = FeatureBundle(
        feature_set=feature_set,
        config=config,
        numeric_extractor=NumericFeatureExtractor(config),
    )
    return bundle.fit(train_records)


def default_tfidf_config() -> TfidfConfig:
    return TfidfConfig()
