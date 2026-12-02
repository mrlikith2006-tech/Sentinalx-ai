"""Global feature importance, stability measurement and fidelity testing.

Two questions are kept strictly apart here:

* **Importance** — how much does this model's output depend on a feature,
  averaged over a background sample? Measured by permutation, by mean absolute
  Shapley value, or from linear coefficients.
* **Fidelity** — does the importance ranking actually describe the model? Measured
  by deleting the top-*k* features and comparing the score drop against random
  *k*-subsets, and by sufficiency (keeping only top-*k*).

Neither is a causal question. Permuting a feature severs its correlation with
the others, so the substituted rows can be off-distribution; that inflates or
deflates the measured dependence depending on the model. Every report carries
``causal_claim=False`` and an explicit interpretation string rather than leaving
the reader to infer causality from a bar chart.
"""
from __future__ import annotations

import math
import time
from collections.abc import Sequence
from enum import Enum
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.explainable_ai.shap_explainer import (
    ADVISORY_EFFECT,
    HASH_PATTERN,
    LocalExplanation,
    ScalarModel,
    ValueBucket,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

IMPORTANCE_SCHEMA_VERSION = "1.0.0"
_UNSET_HASH = "sha256:" + "0" * 64
EXPLANATION_LIMITATIONS = (
    (
        "Feature importance measures dependence of this model's output on its "
        "inputs. It is not a causal effect and does not state what would happen "
        "if a feature were changed in the real system."
    ),
    (
        "Permutation breaks the correlation between a feature and its partners "
        "and can produce rows that never occur in the data, which biases the "
        "measured importance in either direction."
    ),
    (
        "Importance is relative to a background distribution. A different "
        "population gives different values for the same model."
    ),
    "Importance never grants, denies or modifies a permission.",
)


class ImportanceError(ValueError):
    """The importance request is invalid."""


class ImportanceMethod(str, Enum):
    """Supported global importance estimators."""

    PERMUTATION = "permutation"
    MEAN_ABS_SHAP = "mean_abs_shap"
    LINEAR_COEFFICIENT = "linear_coefficient"
    OCCLUSION = "occlusion"


class ImportanceConfig(BaseModel):
    """Importance policy; reproducible for a fixed seed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: ImportanceMethod = ImportanceMethod.PERMUTATION
    repeats: int = Field(default=5, ge=1, le=50)
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    top_k: int = Field(default=3, ge=1, le=256)
    random_subsets: int = Field(default=25, ge=1, le=500)
    fidelity_samples: int = Field(default=32, ge=1, le=2_048)
    causal_claim: Literal[False] = False

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class FeatureImportance(BaseModel):
    """One feature's global importance with dispersion across repeats."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    feature: str
    importance: float = Field(ge=0.0)
    std: float = Field(ge=0.0)
    share: float = Field(ge=0.0, le=1.0)
    direction: Literal["increases", "decreases", "neutral"]
    rank: int = Field(ge=1)


class StabilityReport(BaseModel):
    """Agreement of the ranking across independent repeats."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    available: bool
    repeats: int = Field(ge=0)
    mean_pairwise_spearman: float | None = Field(default=None, ge=-1.0, le=1.0)
    min_pairwise_spearman: float | None = Field(default=None, ge=-1.0, le=1.0)
    mean_top_k_jaccard: float | None = Field(default=None, ge=0.0, le=1.0)
    top_k: int = Field(ge=1)
    interpretation: str


class FidelityReport(BaseModel):
    """Whether the ranking predicts the model's actual sensitivity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    available: bool
    k: int = Field(ge=1)
    comprehensiveness: float | None = None
    random_comprehensiveness: float | None = None
    sufficiency: float | None = None
    fidelity_ratio: float | None = None
    instances: int = Field(ge=0)
    interpretation: str


class ImportanceReport(BaseModel):
    """Global explanation of one model, versioned and reproducible."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = IMPORTANCE_SCHEMA_VERSION
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=64)
    method: ImportanceMethod
    target_label: str = Field(min_length=1, max_length=128)
    baseline_score: float
    features: tuple[FeatureImportance, ...] = Field(min_length=1)
    stability: StabilityReport
    fidelity: FidelityReport
    n_model_evaluations: int = Field(ge=1)
    elapsed_ms: float = Field(ge=0.0)
    seed: int = Field(ge=0)
    causal_claim: Literal[False] = False
    association_only: Literal[True] = True
    interpretation: str = Field(min_length=1, max_length=2048)
    limitations: tuple[str, ...] = EXPLANATION_LIMITATIONS
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT
    report_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def _consistent(self) -> ImportanceReport:
        if self.advisory is not True or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("importance reports are advisory")
        if self.causal_claim is not False:
            raise ValueError("importance is not a causal claim")
        computed = self.digest()
        if self.report_hash == _UNSET_HASH:
            object.__setattr__(self, "report_hash", computed)
        elif self.report_hash != computed:
            raise ValueError("report_hash does not match the content")
        return self

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "method": self.method.value,
            "target_label": self.target_label,
            "baseline_score": round(self.baseline_score, 10),
            "features": [
                {
                    "feature": item.feature,
                    "importance": round(item.importance, 10),
                    "direction": item.direction,
                }
                for item in self.features
            ],
            "stability": {
                "mean_pairwise_spearman": self.stability.mean_pairwise_spearman,
                "mean_top_k_jaccard": self.stability.mean_top_k_jaccard,
            },
            "fidelity": {
                "comprehensiveness": self.fidelity.comprehensiveness,
                "fidelity_ratio": self.fidelity.fidelity_ratio,
            },
        }

    def digest(self) -> str:
        return sha256_bytes(canonical_json(self._payload()))

    def with_hash(self) -> ImportanceReport:
        return self.model_copy(update={"report_hash": self.digest()})

    def top(self, k: int = 3) -> tuple[FeatureImportance, ...]:
        return tuple(self.features[: max(0, k)])

    def to_bars(self, *, max_items: int = 10) -> list[dict[str, Any]]:
        """Dashboard-ready importance bars."""
        return [
            {
                "feature": item.feature,
                "importance": round(item.importance, 6),
                "share": round(item.share, 6),
                "direction": item.direction,
                "rank": item.rank,
            }
            for item in self.features[:max_items]
        ]


# ---------------------------------------------------------------------------
# Rank statistics
# ---------------------------------------------------------------------------


def _average_ranks(values: np.ndarray) -> np.ndarray:
    """Ranks with ties averaged, so Spearman handles flat importances."""
    order = np.argsort(values, kind="stable")
    ranks = np.empty(values.size, dtype=np.float64)
    sorted_values = values[order]
    index = 0
    while index < values.size:
        end = index
        while end + 1 < values.size and sorted_values[end + 1] == sorted_values[index]:
            end += 1
        ranks[order[index : end + 1]] = 0.5 * (index + end) + 1.0
        index = end + 1
    return ranks


def spearman_rank_correlation(
    left: Sequence[float], right: Sequence[float]
) -> float | None:
    """Spearman correlation with averaged tie ranks; ``None`` when undefined."""
    a = np.asarray(list(left), dtype=np.float64)
    b = np.asarray(list(right), dtype=np.float64)
    if a.size != b.size:
        raise ImportanceError("rank correlation needs equal-length vectors")
    if a.size < 2:
        return None
    ranked_a = _average_ranks(a)
    ranked_b = _average_ranks(b)
    centered_a = ranked_a - ranked_a.mean()
    centered_b = ranked_b - ranked_b.mean()
    denominator = float(np.sqrt(np.sum(centered_a**2) * np.sum(centered_b**2)))
    if denominator <= 1e-12:
        return None
    return float(np.clip(np.sum(centered_a * centered_b) / denominator, -1.0, 1.0))


def top_k_jaccard(left: Sequence[float], right: Sequence[float], k: int) -> float:
    """Overlap of the top-*k* index sets under two importance vectors."""
    if k < 1:
        raise ImportanceError("k must be positive")
    a = np.asarray(list(left), dtype=np.float64)
    b = np.asarray(list(right), dtype=np.float64)
    if a.size != b.size:
        raise ImportanceError("top-k overlap needs equal-length vectors")
    width = min(k, a.size)
    left_top = set(np.argsort(-a, kind="stable")[:width].tolist())
    right_top = set(np.argsort(-b, kind="stable")[:width].tolist())
    union = left_top | right_top
    if not union:
        return 0.0
    return float(len(left_top & right_top) / len(union))


# ---------------------------------------------------------------------------
# Importance estimators
# ---------------------------------------------------------------------------


def _score_matrix(
    model: ScalarModel, matrix: np.ndarray, target_label: str
) -> np.ndarray:
    scores = np.asarray(model.score(matrix, target_label), dtype=np.float64)
    if scores.shape != (matrix.shape[0],):
        raise ImportanceError("model.score returned the wrong shape")
    return scores


def permutation_importance(
    model: ScalarModel,
    matrix: Sequence[Sequence[float]] | np.ndarray,
    *,
    target_label: str,
    config: ImportanceConfig | None = None,
) -> ImportanceReport:
    """Model-agnostic importance from shuffled-column score changes.

    Each repeat shuffles one column across rows, keeping the marginal
    distribution and multi-feature joint structure otherwise intact. The score
    drop relative to the unshuffled baseline is the importance for that repeat.
    """
    active = config or ImportanceConfig()
    data = np.asarray(matrix, dtype=np.float64)
    if data.ndim != 2 or data.shape[0] < 2:
        raise ImportanceError("permutation importance needs a 2-D sample of rows")
    if data.shape[1] != len(model.feature_names):
        raise ImportanceError("matrix width does not match feature_names")
    if not np.all(np.isfinite(data)):
        raise ImportanceError("matrix must contain only finite values")
    started = time.perf_counter()
    baseline = _score_matrix(model, data, target_label)
    baseline_mean = float(baseline.mean())
    evaluations = data.shape[0]
    per_repeat: list[np.ndarray] = []
    rng = np.random.default_rng(active.seed)
    for _ in range(active.repeats):
        importances = np.zeros(data.shape[1], dtype=np.float64)
        for column in range(data.shape[1]):
            shuffled = data.copy()
            shuffled[:, column] = shuffled[rng.permutation(data.shape[0]), column]
            importances[column] = baseline_mean - float(
                _score_matrix(model, shuffled, target_label).mean()
            )
            evaluations += shuffled.shape[0]
        per_repeat.append(importances)
    stacked = np.vstack(per_repeat)
    mean_importance = stacked.mean(axis=0)
    std_importance = stacked.std(axis=0, ddof=0) if stacked.shape[0] > 1 else np.zeros(
        data.shape[1], dtype=np.float64
    )
    stability = _stability_from_repeats(per_repeat, active)
    fidelity = deletion_fidelity(
        model,
        data,
        target_label=target_label,
        importance=mean_importance,
        config=active,
    )
    evaluations += fidelity.pop("_evaluations")
    elapsed_ms = (time.perf_counter() - started) * 1_000.0
    report = _build_report(
        model=model,
        target_label=target_label,
        method=ImportanceMethod.PERMUTATION,
        baseline_score=baseline_mean,
        mean_importance=mean_importance,
        std_importance=std_importance,
        config=active,
        stability=stability,
        fidelity=fidelity,
        evaluations=evaluations,
        elapsed_ms=elapsed_ms,
    )
    return report


def mean_abs_shap_importance(
    explanations: Sequence[LocalExplanation],
    *,
    model_id: str,
    model_version: str,
    target_label: str,
    config: ImportanceConfig | None = None,
) -> ImportanceReport:
    """Aggregate local attributions into a global ranking.

    This is the standard ``mean(|SHAP|)`` global score. It inherits whatever
    sampling error the local explanations carry, which is why the stability block
    reports the spread across the supplied explanations.
    """
    active = config or ImportanceConfig()
    if not explanations:
        raise ImportanceError("at least one local explanation is required")
    names = explanations[0].feature_names
    for explanation in explanations:
        if explanation.feature_names != names:
            raise ImportanceError("all explanations must share a feature order")
        if explanation.model_id != model_id:
            raise ImportanceError("all explanations must belong to the same model")
    vectors = np.asarray(
        [
            [item.abs_contribution for item in explanation.attributions]
            for explanation in explanations
        ],
        dtype=np.float64,
    )
    signed = np.asarray(
        [
            [item.contribution for item in explanation.attributions]
            for explanation in explanations
        ],
        dtype=np.float64,
    )
    mean_importance = vectors.mean(axis=0)
    std_importance = vectors.std(axis=0, ddof=0) if vectors.shape[0] > 1 else np.zeros(
        vectors.shape[1], dtype=np.float64
    )
    stability = _bootstrap_importance_stability(vectors, active)
    baseline = float(
        np.mean([explanation.baseline_score for explanation in explanations])
    )
    fidelity = FidelityReport(
        available=False,
        k=min(active.top_k, len(names)),
        instances=len(explanations),
        interpretation=(
            "Fidelity is not recomputed from attributions alone; run "
            "deletion_fidelity against the model to test the ranking."
        ),
    )
    report = _build_report(
        model=None,
        model_id=model_id,
        model_version=model_version,
        feature_names=names,
        target_label=target_label,
        method=ImportanceMethod.MEAN_ABS_SHAP,
        baseline_score=baseline,
        mean_importance=mean_importance,
        std_importance=std_importance,
        signed=signed.mean(axis=0),
        config=active,
        stability=stability,
        fidelity=fidelity,
        evaluations=1,
        elapsed_ms=0.0,
    )
    return report


def linear_coefficient_importance(
    *,
    model_id: str,
    model_version: str,
    feature_names: Sequence[str],
    coefficients: Sequence[float],
    feature_scales: Sequence[float],
    target_label: str,
    intercept: float = 0.0,
    config: ImportanceConfig | None = None,
) -> ImportanceReport:
    """Importance from standardized linear coefficients.

    ``|w_i| * sd(x_i)`` is the exact contribution scale for an additive model, so
    no sampling is needed. It is still an association, not a causal effect.
    """
    active = config or ImportanceConfig()
    weights = np.asarray(list(coefficients), dtype=np.float64)
    scales = np.asarray(list(feature_scales), dtype=np.float64)
    if weights.size != len(feature_names) or scales.size != weights.size:
        raise ImportanceError("coefficients and scales must match feature_names")
    if np.any(scales <= 0.0):
        raise ImportanceError("feature scales must be positive")
    importance = np.abs(weights) * scales
    stability = StabilityReport(
        available=True,
        repeats=1,
        mean_pairwise_spearman=1.0,
        min_pairwise_spearman=1.0,
        mean_top_k_jaccard=1.0,
        top_k=min(active.top_k, weights.size),
        interpretation="Closed-form importance has no sampling variance.",
    )
    fidelity = FidelityReport(
        available=False,
        k=min(active.top_k, weights.size),
        instances=0,
        interpretation=(
            "Coefficient importance is definitionally faithful for an additive "
            "model; deletion testing is not applicable."
        ),
    )
    report = _build_report(
        model=None,
        model_id=model_id,
        model_version=model_version,
        feature_names=tuple(feature_names),
        target_label=target_label,
        method=ImportanceMethod.LINEAR_COEFFICIENT,
        baseline_score=float(intercept),
        mean_importance=importance,
        std_importance=np.zeros_like(importance),
        config=active,
        stability=stability,
        fidelity=fidelity,
        evaluations=1,
        elapsed_ms=0.0,
    )
    return report


# ---------------------------------------------------------------------------
# Fidelity
# ---------------------------------------------------------------------------


def deletion_fidelity(
    model: ScalarModel,
    matrix: Sequence[Sequence[float]] | np.ndarray,
    *,
    target_label: str,
    importance: Sequence[float],
    background_mean: Sequence[float] | None = None,
    config: ImportanceConfig | None = None,
) -> dict[str, Any]:
    """Measure whether the ranking predicts the model's sensitivity.

    * ``comprehensiveness`` — mean score drop when the top-*k* features are
      replaced by their background means.
    * ``random_comprehensiveness`` — the same drop for random *k*-subsets, which
      is the null the top-*k* drop must beat.
    * ``sufficiency`` — score retained when *only* the top-*k* features are kept
      on the instance and the rest are reset. Higher means the short list is
      enough to reproduce the score.
    * ``fidelity_ratio`` — top-*k* drop divided by the random drop.
    """
    active = config or ImportanceConfig()
    data = np.asarray(matrix, dtype=np.float64)
    ranked = np.asarray(list(importance), dtype=np.float64)
    if data.ndim != 2 or data.shape[1] != ranked.size:
        raise ImportanceError("importance width must match the data")
    if data.shape[1] != len(model.feature_names):
        raise ImportanceError("matrix width does not match feature_names")
    means = (
        np.asarray(list(background_mean), dtype=np.float64)
        if background_mean is not None
        else data.mean(axis=0)
    )
    if means.size != ranked.size:
        raise ImportanceError("background_mean width must match the data")
    sample = data[: active.fidelity_samples]
    k = min(active.top_k, ranked.size)
    order = np.argsort(-ranked, kind="stable")
    top_k = order[:k]
    baseline = _score_matrix(model, sample, target_label)
    evaluations = sample.shape[0]
    removed = sample.copy()
    removed[:, top_k] = means[top_k]
    top_drop = float(np.mean(baseline - _score_matrix(model, removed, target_label)))
    evaluations += sample.shape[0]
    rng = np.random.default_rng(active.seed + 1)
    random_drops: list[float] = []
    for _ in range(active.random_subsets):
        subset = rng.choice(ranked.size, size=k, replace=False)
        counterfactual = sample.copy()
        counterfactual[:, subset] = means[subset]
        random_drops.append(
            float(np.mean(baseline - _score_matrix(model, counterfactual, target_label)))
        )
        evaluations += sample.shape[0]
    random_mean = float(np.mean(random_drops))
    kept = np.tile(means, (sample.shape[0], 1))
    kept[:, top_k] = sample[:, top_k]
    sufficiency = float(
        1.0 - np.mean(np.abs(baseline - _score_matrix(model, kept, target_label)))
        / max(float(np.mean(np.abs(baseline))), 1e-12)
    )
    evaluations += sample.shape[0]
    ratio = (
        float(top_drop / random_mean)
        if abs(random_mean) > 1e-9
        else (float("inf") if top_drop > 0.0 else 0.0)
    )
    if not math.isfinite(ratio):
        ratio = 1_000.0
    interpretation = (
        f"Removing the top-{k} features changed the mean score by {top_drop:.4f}; "
        f"random {k}-subsets changed it by {random_mean:.4f}, a ratio of "
        f"{ratio:.2f}. A ratio above 1 means the ranking tracks the model's own "
        "sensitivity rather than noise."
    )
    return {
        "available": True,
        "k": k,
        "comprehensiveness": top_drop,
        "random_comprehensiveness": random_mean,
        "sufficiency": sufficiency,
        "fidelity_ratio": ratio,
        "instances": int(sample.shape[0]),
        "interpretation": interpretation,
        "_evaluations": evaluations,
    }


def _bootstrap_importance_stability(
    vectors: np.ndarray, config: ImportanceConfig
) -> StabilityReport:
    """Resample instances and measure agreement of the aggregate ranking.

    ``vectors`` holds one non-negative importance row per explained instance.
    Signed per-instance attributions are *not* repeats: they answer different
    questions and their ranks legitimately disagree. Stability of a global
    mean-|SHAP| ranking is therefore measured by resampling instances, which is
    what this function does.
    """
    if vectors.shape[0] < 2:
        return StabilityReport(
            available=False,
            repeats=vectors.shape[0],
            top_k=min(config.top_k, vectors.shape[1]),
            interpretation=(
                "Fewer than two explanations cannot establish aggregate "
                "stability; supply more instances."
            ),
        )
    rng = np.random.default_rng(config.seed + 7)
    resamples = max(2, config.repeats)
    repeats = [
        vectors[rng.integers(0, vectors.shape[0], vectors.shape[0])].mean(axis=0)
        for _ in range(resamples)
    ]
    stability = _stability_from_repeats(repeats, config)
    mean_rho = stability.mean_pairwise_spearman
    summary = (
        "rank correlation was undefined because a resample had a constant ranking"
        if mean_rho is None
        else f"mean Spearman was {mean_rho:.3f}"
    )
    return stability.model_copy(
        update={
            "interpretation": (
                "Instance-bootstrap resampling of the mean absolute attribution "
                f"across {resamples} resamples: {summary}. This measures ranking "
                "stability to the explained sample, not to model retraining."
            )
        }
    )


def _stability_from_repeats(
    repeats: Sequence[np.ndarray], config: ImportanceConfig
) -> StabilityReport:
    k = min(config.top_k, repeats[0].size)
    if len(repeats) < 2:
        return StabilityReport(
            available=False,
            repeats=len(repeats),
            top_k=k,
            interpretation=(
                "A single repeat cannot establish stability; increase repeats to "
                "measure rank agreement."
            ),
        )
    spearman_values: list[float] = []
    jaccard_values: list[float] = []
    for left in range(len(repeats)):
        for right in range(left + 1, len(repeats)):
            value = spearman_rank_correlation(repeats[left], repeats[right])
            if value is not None:
                spearman_values.append(value)
            jaccard_values.append(top_k_jaccard(repeats[left], repeats[right], k))
    mean_spearman = (
        float(np.mean(spearman_values)) if spearman_values else None
    )
    min_spearman = float(np.min(spearman_values)) if spearman_values else None
    interpretation = (
        "Ranks agree across repeats (mean Spearman "
        f"{mean_spearman:.3f}); the ordering is reproducible for this seed."
        if mean_spearman is not None and mean_spearman >= 0.8
        else "Rank agreement across repeats is imperfect; treat close ranks as "
        "interchangeable."
    )
    return StabilityReport(
        available=True,
        repeats=len(repeats),
        mean_pairwise_spearman=mean_spearman,
        min_pairwise_spearman=min_spearman,
        mean_top_k_jaccard=float(np.mean(jaccard_values)) if jaccard_values else None,
        top_k=k,
        interpretation=interpretation,
    )


def _build_report(
    *,
    model: ScalarModel | None = None,
    model_id: str | None = None,
    model_version: str | None = None,
    feature_names: Sequence[str] | None = None,
    target_label: str,
    method: ImportanceMethod,
    baseline_score: float,
    mean_importance: np.ndarray,
    std_importance: np.ndarray,
    config: ImportanceConfig,
    stability: StabilityReport,
    fidelity: FidelityReport,
    evaluations: int,
    elapsed_ms: float,
    signed: np.ndarray | None = None,
) -> ImportanceReport:
    names = tuple(feature_names or (model.feature_names if model else ()))
    if not names:
        raise ImportanceError("feature names are required")
    if names.__len__() != mean_importance.size:
        raise ImportanceError("feature name count must match importance width")
    total = float(np.abs(mean_importance).sum())
    order = np.argsort(-mean_importance, kind="stable")
    ranks = {int(index): position + 1 for position, index in enumerate(order)}
    directions = signed if signed is not None else mean_importance
    feature_rows = tuple(
        FeatureImportance(
            feature=names[index],
            importance=float(max(0.0, mean_importance[index])),
            std=float(std_importance[index]),
            share=(float(max(0.0, mean_importance[index]) / total) if total > 0 else 0.0),
            direction=(
                "increases"
                if directions[index] > 1e-12
                else ("decreases" if directions[index] < -1e-12 else "neutral")
            ),
            rank=ranks[index],
        )
        for index in range(mean_importance.size)
    )
    ordered = tuple(sorted(feature_rows, key=lambda item: item.rank))
    top = ordered[0]
    interpretation = (
        f"The most influential feature is {top.feature!r} "
        f"({top.share:.0%} of measured importance). This is a statistical "
        "attribution of the model's output, not evidence that the feature causes "
        "the outcome."
    )
    return ImportanceReport(
        model_id=model.model_id if model is not None else str(model_id),
        model_version=model.model_version if model is not None else str(model_version),
        method=method,
        target_label=target_label,
        baseline_score=baseline_score,
        features=ordered,
        stability=stability,
        fidelity=fidelity,
        n_model_evaluations=max(1, evaluations),
        elapsed_ms=elapsed_ms,
        seed=config.seed,
        interpretation=interpretation,
    ).with_hash()


def causal_boundary() -> dict[str, Any]:
    """Machine-readable statement of what an importance report may be used for."""
    return {
        "association_only": True,
        "causal_claim": False,
        "allowed_uses": (
            "Model debugging",
            "Feature screening for review",
            "Monitoring input dependence over time",
        ),
        "prohibited_uses": (
            "Claiming a feature causes the outcome",
            "Justifying a policy change",
            "Granting or denying permissions",
        ),
        "basis": (
            "Permutation and Shapley values quantify the model's dependence on "
            "an input under a background distribution. They are not identified "
            "causal effects and do not account for unmeasured confounding."
        ),
    }


__all__ = [
    "EXPLANATION_LIMITATIONS",
    "FeatureImportance",
    "FidelityReport",
    "ImportanceConfig",
    "ImportanceError",
    "ImportanceMethod",
    "ImportanceReport",
    "StabilityReport",
    "ValueBucket",
    "causal_boundary",
    "deletion_fidelity",
    "linear_coefficient_importance",
    "mean_abs_shap_importance",
    "permutation_importance",
    "spearman_rank_correlation",
    "top_k_jaccard",
]
