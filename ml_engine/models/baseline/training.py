"""Model construction, group-aware tuning, fitting and calibration.

The training split is the only data used to fit features and select
hyperparameters. The validation split is used for post-hoc temperature
calibration. The test split is not referenced here.
"""
from __future__ import annotations

import hashlib
import time
import tracemalloc
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import sparse
from sklearn.base import BaseEstimator, ClassifierMixin, clone
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, log_loss
from sklearn.model_selection import ParameterGrid
from sklearn.naive_bayes import MultinomialNB
from sklearn.svm import SVC

from ml_engine.models.baseline.config import (
    CalibrationMethod,
    ModelFamily,
    ModelSpec,
)
from ml_engine.models.baseline.data import FoldAssignment
from ml_engine.models.baseline.features import FeatureBundle, build_feature_bundle
from ml_engine.models.baseline.rules import RuleBasedClassifier
from ml_engine.training.schema import ProcessedRecord

PROBABILITY_SCORE = "probability"
DECISION_SCORE = "decision_function"


class TrainingError(RuntimeError):
    """A baseline model could not be trained or scored."""


def balanced_sample_weights(labels: Sequence[str]) -> np.ndarray:
    """Return n_samples / (n_classes * class_count) for every sample."""
    y = np.asarray(labels, dtype=object)
    classes, counts = np.unique(y, return_counts=True)
    if len(classes) < 2:
        raise TrainingError("class weighting requires at least two classes")
    mapping = {
        label: len(y) / (len(classes) * int(count))
        for label, count in zip(classes, counts, strict=True)
    }
    return np.asarray([mapping[label] for label in y], dtype=np.float64)


class BalancedWeightClassifier(BaseEstimator, ClassifierMixin):
    """Apply balanced sample weights inside one training partition.

    The wrapper computes weights from each fold's own labels, so class
    weighting never uses validation or test labels. If an estimator rejects
    sample_weight, the fallback is recorded rather than hidden.
    """

    def __init__(self, estimator: BaseEstimator | None = None) -> None:
        self.estimator = estimator

    def fit(self, X, y) -> BalancedWeightClassifier:
        if self.estimator is None:
            raise TrainingError("BalancedWeightClassifier requires an estimator")
        self.estimator_ = clone(self.estimator)
        weights = balanced_sample_weights(y)
        self.weighting_applied_ = True
        try:
            self.estimator_.fit(X, y, sample_weight=weights)
        except TypeError:
            self.estimator_.fit(X, y)
            self.weighting_applied_ = False
        self.classes_ = self.estimator_.classes_
        self.n_features_in_ = int(getattr(self.estimator_, "n_features_in_", X.shape[1]))
        return self

    def predict(self, X):
        return self.estimator_.predict(X)

    def predict_proba(self, X):
        if not hasattr(self.estimator_, "predict_proba"):
            raise AttributeError("fitted estimator has no predict_proba")
        return self.estimator_.predict_proba(X)

    def decision_function(self, X):
        if not hasattr(self.estimator_, "decision_function"):
            raise AttributeError("fitted estimator has no decision_function")
        return self.estimator_.decision_function(X)

    @property
    def feature_importances_(self):
        return getattr(self.estimator_, "feature_importances_", None)


def build_estimator(spec: ModelSpec) -> BaseEstimator:
    """Construct an unfitted sklearn estimator for one model specification."""
    if spec.family is ModelFamily.LOGISTIC_REGRESSION:
        return LogisticRegression(max_iter=2_000, solver="lbfgs", random_state=spec.random_state)
    if spec.family is ModelFamily.NAIVE_BAYES:
        return MultinomialNB()
    if spec.family is ModelFamily.RANDOM_FOREST:
        return RandomForestClassifier(random_state=spec.random_state, n_jobs=1)
    if spec.family is ModelFamily.SVM:
        # The baseline uses decision_function, so resampling-based probability
        # estimates are unnecessary (and deprecated in scikit-learn 1.9).
        return SVC(
            kernel="linear",
            random_state=spec.random_state,
            cache_size=256,
        )
    if spec.family is ModelFamily.GRADIENT_BOOSTING:
        return GradientBoostingClassifier(random_state=spec.random_state)
    raise TrainingError(f"no sklearn estimator for family {spec.family.value!r}")


def score_kind_for(spec: ModelSpec) -> str:
    if spec.family is ModelFamily.SVM:
        return DECISION_SCORE
    return PROBABILITY_SCORE


@dataclass(frozen=True)
class TuningResult:
    estimator: Any
    best_params: dict[str, Any]
    cv_mean: float | None
    cv_std: float | None
    cv_scores: tuple[float, ...]
    n_candidates: int
    n_splits: int
    weighting_applied: bool
    fit_peak_bytes: int
    search_seconds: float
    cv_results: tuple[dict[str, Any], ...]
    warnings: tuple[str, ...] = ()
    cv_feature_fits: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "best_params": dict(self.best_params),
            "cv_mean_macro_f1": self.cv_mean,
            "cv_std_macro_f1": self.cv_std,
            "cv_scores": list(self.cv_scores),
            "n_candidates": self.n_candidates,
            "n_splits": self.n_splits,
            "weighting_applied": self.weighting_applied,
            "fit_peak_bytes": self.fit_peak_bytes,
            "search_seconds": self.search_seconds,
            "cv_results": list(self.cv_results),
            "warnings": list(self.warnings),
            "cv_feature_fits": list(self.cv_feature_fits),
        }


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def tune_model(
    features: FeatureBundle,
    records: Sequence[ProcessedRecord],
    labels: Sequence[str],
    folds: FoldAssignment,
    spec: ModelSpec,
) -> TuningResult:
    """Tune with fold-local preprocessing, then refit on all training records.

    TF-IDF vocabulary/IDF and numeric scaling are learned independently inside
    each CV training fold. The already-fitted ``features`` bundle is used only
    for the final selected estimator fit on the complete training split.
    """
    if spec.family is ModelFamily.RULE_BASED:
        rule = RuleBasedClassifier().fit(records)
        return TuningResult(
            estimator=rule,
            best_params={},
            cv_mean=None,
            cv_std=None,
            cv_scores=(),
            n_candidates=1,
            n_splits=0,
            weighting_applied=False,
            fit_peak_bytes=0,
            search_seconds=0.0,
            cv_results=(),
            warnings=(),
        )

    y = np.asarray(labels, dtype=object)
    if not folds.folds:
        raise TrainingError("at least one group-aware fold is required for tuning")

    candidates = list(ParameterGrid(spec.param_grid))
    rows: list[dict[str, Any]] = [
        {"params": _jsonable(params), "split_scores": []} for params in candidates
    ]
    feature_fits: list[dict[str, Any]] = []
    fold_matrices: list[tuple[Any, Any, np.ndarray, np.ndarray]] = []
    warnings: list[str] = []
    tracemalloc.start()
    start = time.perf_counter()
    try:
        for fold in folds.folds:
            fold_train = [records[index] for index in fold.train_indices]
            fold_validation = [records[index] for index in fold.validation_indices]
            fold_labels = y[np.asarray(fold.train_indices, dtype=int)]
            validation_labels = y[np.asarray(fold.validation_indices, dtype=int)]
            fold_features = build_feature_bundle(
                features.feature_set, features.config, fold_train
            )
            X_train = fold_features.transform(fold_train)
            X_validation = fold_features.transform(fold_validation)
            fold_matrices.append(
                (X_train, X_validation, fold_labels, validation_labels)
            )
            feature_fits.append(
                {
                    "fold": fold.index,
                    "training_records": len(fold_train),
                    "validation_records": len(fold_validation),
                    "training_groups": len(fold.train_groups),
                    "validation_groups": len(fold.validation_groups),
                    "feature_set": fold_features.feature_set.value,
                    "n_features": fold_features.n_features,
                    "tfidf_vocabulary_size": fold_features.tfidf_vocabulary_size,
                    "vocabulary_hash": fold_features.vocabulary_hash,
                    "fit_record_ids_sha256": hashlib.sha256(
                        "\n".join(record.record_id for record in fold_train).encode(
                            "utf-8"
                        )
                    ).hexdigest(),
                }
            )

        for candidate_index, params in enumerate(candidates):
            for fold_index, (
                X_train,
                X_validation,
                fold_labels,
                validation_labels,
            ) in enumerate(fold_matrices):
                estimator = build_estimator(spec)
                estimator.set_params(**params)
                weighted = BalancedWeightClassifier(estimator).fit(
                    X_train, fold_labels
                )
                if not getattr(weighted, "weighting_applied_", False):
                    warnings.append(
                        "estimator rejected sample_weight in at least one CV fold"
                    )
                prediction = weighted.predict(X_validation)
                score = f1_score(
                    validation_labels, prediction, average="macro", zero_division=0
                )
                rows[candidate_index]["split_scores"].append(float(score))

        means: list[float] = []
        for row in rows:
            scores = np.asarray(row["split_scores"], dtype=np.float64)
            row["mean_test_score"] = float(scores.mean())
            row["std_test_score"] = float(scores.std())
            means.append(float(scores.mean()))
        best_index = max(range(len(means)), key=means.__getitem__)
        ordered_means = sorted(set(means), reverse=True)
        for row, mean in zip(rows, means, strict=True):
            row["rank_test_score"] = ordered_means.index(mean) + 1

        X_full = features.transform(records)
        best_estimator = build_estimator(spec)
        best_estimator.set_params(**candidates[best_index])
        refit = BalancedWeightClassifier(best_estimator).fit(X_full, y)
        if not getattr(refit, "weighting_applied_", False):
            warnings.append("estimator rejected sample_weight during final refit")
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    chosen = rows[best_index]
    cv_rows = tuple(
        {
            "params": row["params"],
            "mean_test_score": row["mean_test_score"],
            "std_test_score": row["std_test_score"],
            "rank_test_score": row["rank_test_score"],
            "split_scores": list(row["split_scores"]),
        }
        for row in rows
    )
    return TuningResult(
        estimator=refit.estimator_,
        best_params=dict(candidates[best_index]),
        cv_mean=means[best_index],
        cv_std=float(chosen["std_test_score"]),
        cv_scores=tuple(float(item) for item in chosen["split_scores"]),
        n_candidates=len(candidates),
        n_splits=len(folds.folds),
        weighting_applied=bool(getattr(refit, "weighting_applied_", False)),
        fit_peak_bytes=int(peak),
        search_seconds=elapsed,
        cv_results=cv_rows,
        warnings=tuple(dict.fromkeys(warnings)),
        cv_feature_fits=tuple(feature_fits),
    )


@dataclass(frozen=True)
class TemperatureCalibration:
    temperature: float = 1.0
    score_kind: str = PROBABILITY_SCORE
    status: str = "not_fitted"
    validation_log_loss_before: float | None = None
    validation_log_loss_after: float | None = None

    def apply(self, raw_scores: np.ndarray) -> np.ndarray:
        logits = _to_logits(raw_scores, self.score_kind)
        return _softmax(logits / self.temperature)

    def to_dict(self) -> dict[str, Any]:
        return {
            "temperature": self.temperature,
            "score_kind": self.score_kind,
            "status": self.status,
            "validation_log_loss_before": self.validation_log_loss_before,
            "validation_log_loss_after": self.validation_log_loss_after,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TemperatureCalibration:
        return cls(
            temperature=float(payload.get("temperature", 1.0)),
            score_kind=str(payload.get("score_kind", PROBABILITY_SCORE)),
            status=str(payload.get("status", "not_fitted")),
            validation_log_loss_before=(
                float(payload["validation_log_loss_before"])
                if payload.get("validation_log_loss_before") is not None
                else None
            ),
            validation_log_loss_after=(
                float(payload["validation_log_loss_after"])
                if payload.get("validation_log_loss_after") is not None
                else None
            ),
        )


def _normalize_rows(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(probabilities.astype(np.float64), 1e-12, None)
    totals = clipped.sum(axis=1, keepdims=True)
    if np.any(totals <= 0):
        raise TrainingError("probability rows must have positive mass")
    return clipped / totals


def _to_logits(raw_scores: np.ndarray, score_kind: str) -> np.ndarray:
    if score_kind == DECISION_SCORE:
        return np.asarray(raw_scores, dtype=np.float64)
    probabilities = _normalize_rows(np.asarray(raw_scores, dtype=np.float64))
    return np.log(probabilities)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exponentiated = np.exp(shifted)
    return exponentiated / exponentiated.sum(axis=1, keepdims=True)


def fit_temperature(
    raw_scores: np.ndarray,
    labels: Sequence[str],
    classes: Sequence[str],
    *,
    score_kind: str,
    method: CalibrationMethod = CalibrationMethod.TEMPERATURE,
) -> TemperatureCalibration:
    """Fit a single temperature on validation scores by minimizing log loss."""
    if method is CalibrationMethod.NONE:
        return TemperatureCalibration(
            temperature=1.0,
            score_kind=score_kind,
            status="disabled",
        )
    y = np.asarray(labels, dtype=object)
    if len(y) < 3 or len(set(y.tolist())) < 2:
        return TemperatureCalibration(
            temperature=1.0,
            score_kind=score_kind,
            status="skipped_insufficient_validation_classes",
        )
    logits = _to_logits(np.asarray(raw_scores, dtype=np.float64), score_kind)
    baseline = _softmax(logits)
    before = float(log_loss(y, baseline, labels=list(classes)))
    candidates = np.unique(
        np.concatenate(([1.0], np.geomspace(0.05, 20.0, 200)))
    )
    best_temperature = 1.0
    best_loss = before
    for temperature in candidates:
        probabilities = _softmax(logits / float(temperature))
        loss = float(log_loss(y, probabilities, labels=list(classes)))
        if loss < best_loss - 1e-12:
            best_loss = loss
            best_temperature = float(temperature)
    if best_loss >= before - 1e-9:
        return TemperatureCalibration(
            temperature=1.0,
            score_kind=score_kind,
            status="not_needed",
            validation_log_loss_before=before,
            validation_log_loss_after=before,
        )
    return TemperatureCalibration(
        temperature=best_temperature,
        score_kind=score_kind,
        status="fitted",
        validation_log_loss_before=before,
        validation_log_loss_after=best_loss,
    )


class ModelPredictor:
    """A fitted estimator plus its feature pipeline and calibration."""

    def __init__(
        self,
        *,
        estimator: Any,
        classes: Sequence[str],
        score_kind: str,
        features: FeatureBundle,
        calibration: TemperatureCalibration | None = None,
    ) -> None:
        self.estimator = estimator
        self.classes = tuple(classes)
        self.score_kind = score_kind
        self.features = features
        self.calibration = calibration or TemperatureCalibration(
            temperature=1.0, score_kind=score_kind, status="not_fitted"
        )

    def raw_scores(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        if not records:
            return np.zeros((0, len(self.classes)), dtype=np.float64)
        if isinstance(self.estimator, RuleBasedClassifier):
            return np.asarray(self.estimator.predict_proba(records), dtype=np.float64)
        X = self.features.transform(records)
        if self.score_kind == DECISION_SCORE:
            scores = np.asarray(self.estimator.decision_function(X), dtype=np.float64)
            if scores.ndim == 1:
                if len(self.classes) != 2:
                    raise TrainingError(
                        "one-dimensional decision scores require exactly two classes"
                    )
                scores = np.column_stack([-scores, scores])
            if scores.shape != (len(records), len(self.classes)):
                raise TrainingError(
                    f"decision score shape {scores.shape} does not match "
                    f"({len(records)}, {len(self.classes)})"
                )
            return scores
        if not hasattr(self.estimator, "predict_proba"):
            raise TrainingError("estimator does not expose predict_proba")
        probabilities = np.asarray(self.estimator.predict_proba(X), dtype=np.float64)
        estimator_classes = tuple(str(item) for item in getattr(self.estimator, "classes_", ()))
        if estimator_classes and estimator_classes != self.classes:
            if set(estimator_classes) != set(self.classes):
                raise TrainingError("estimator classes do not match predictor classes")
            order = [estimator_classes.index(label) for label in self.classes]
            probabilities = probabilities[:, order]
        if probabilities.shape != (len(records), len(self.classes)):
            raise TrainingError(
                f"probability shape {probabilities.shape} does not match "
                f"({len(records)}, {len(self.classes)})"
            )
        return _normalize_rows(probabilities)

    def predict_proba(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        if not records:
            return np.zeros((0, len(self.classes)), dtype=np.float64)
        return self.calibration.apply(self.raw_scores(records))

    def predict(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        if not records:
            return np.asarray([], dtype=object)
        probabilities = self.predict_proba(records)
        return np.asarray(
            [self.classes[index] for index in np.argmax(probabilities, axis=1)],
            dtype=object,
        )

    def fit_calibration(
        self,
        validation_records: Sequence[ProcessedRecord],
        validation_labels: Sequence[str],
        *,
        method: CalibrationMethod,
    ) -> TemperatureCalibration:
        raw = self.raw_scores(validation_records)
        self.calibration = fit_temperature(
            raw,
            validation_labels,
            self.classes,
            score_kind=self.score_kind,
            method=method,
        )
        return self.calibration


def make_predictor(
    *,
    tuning: TuningResult,
    spec: ModelSpec,
    features: FeatureBundle,
    classes: Sequence[str],
) -> ModelPredictor:
    return ModelPredictor(
        estimator=tuning.estimator,
        classes=classes,
        score_kind=score_kind_for(spec),
        features=features,
    )


def is_sparse(matrix) -> bool:
    return sparse.issparse(matrix)
