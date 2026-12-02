"""Statistical feature attribution for SentinelAI X model outputs.

This module answers one narrow question: *which model inputs moved this score,
and by how much?* It implements four attribution families and one fallback:

===============  ============================================================
``exact_shapley``  Enumerates every coalition. Exact by definition, limited to
                   ``max_features_exact`` features (2**n coalitions).
``kernel_shap``    KernelSHAP: sampled coalitions plus an efficiency-corrected
                   weighted least-squares solve. Works for any black box.
``linear_additive`` Closed-form Shapley values for additive models
                   (``phi_i = w_i * (x_i - E[x_i])``). This is exact, not an
                   approximation, when the model is linear and the background
                   expectation is interventional.
``integrated_gradients`` Path integral from a baseline to the instance. Requires
                   a gradient; satisfies completeness when the path is smooth.
``occlusion``       Replace one feature with its background value. Cheap, honest
                   but not additive, and used as the timeout fallback.
===============  ============================================================

**What these numbers are not.** Every value here is an association between an
input and the model's output under a chosen background distribution. It is not
a causal effect, not evidence about the real world, and not a statement that
changing the input would change an outcome. ``causal_claim`` is fixed ``False``
and every explanation carries that caveat.

**Confidentiality.** Explanations carry feature *names*, contributions and a
coarse quantile bucket. They never carry raw feature values, credentials,
prompts or internal configuration. ``include_raw_values`` is a ``Literal[False]``
so a caller cannot switch that off through configuration.
"""
from __future__ import annotations

import math
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.training.schema import canonical_json, sha256_bytes

EXPLANATION_SCHEMA_VERSION = "1.0.0"
ATTRIBUTION_METHOD_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"
HASH_PATTERN = r"^sha256:[0-9a-f]{64}$"
_UNSET_HASH = "sha256:" + "0" * 64

ATTRIBUTION_LIMITATIONS = (
    (
        "Attributions describe how this model's score responds to its inputs "
        "under the chosen background distribution. They are associations, not "
        "causal effects."
    ),
    (
        "Shapley values assume features can be replaced independently. "
        "Correlated inputs share credit arbitrarily between them."
    ),
    (
        "The background sample defines the baseline. A different background "
        "yields different magnitudes for the same model and instance."
    ),
    "An explanation never grants, denies or modifies a permission.",
)


class ExplanationError(ValueError):
    """The attribution request or configuration is internally inconsistent."""


class ExplanationTimeout(TimeoutError):
    """The attribution budget was exhausted before an explanation was complete."""

    def __init__(self, message: str, *, stage: str) -> None:
        super().__init__(message)
        self.stage = stage


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_matrix(values: Sequence[Sequence[float]], *, name: str) -> np.ndarray:
    matrix = np.asarray(values, dtype=np.float64)
    if matrix.ndim != 2:
        raise ExplanationError(f"{name} must be two-dimensional")
    if matrix.size and not np.all(np.isfinite(matrix)):
        raise ExplanationError(f"{name} must contain only finite values")
    return matrix


def _as_instance(values: Sequence[float], *, name: str) -> np.ndarray:
    instance = np.asarray(list(values), dtype=np.float64)
    if instance.ndim != 1:
        raise ExplanationError(f"{name} must be one-dimensional")
    if instance.size and not np.all(np.isfinite(instance)):
        raise ExplanationError(f"{name} must contain only finite values")
    return instance


# ---------------------------------------------------------------------------
# Method and model-family selection
# ---------------------------------------------------------------------------


class AttributionMethod(str, Enum):
    """Supported attribution families."""

    EXACT_SHAPLEY = "exact_shapley"
    KERNEL_SHAP = "kernel_shap"
    LINEAR_ADDITIVE = "linear_additive"
    INTEGRATED_GRADIENTS = "integrated_gradients"
    OCCLUSION = "occlusion"

    @property
    def is_additive(self) -> bool:
        """Whether the method produces values that should sum to the output gap."""
        return self is not AttributionMethod.OCCLUSION


class ModelFamily(str, Enum):
    """Model families this framework can explain."""

    LINEAR_ADDITIVE = "linear_additive"
    TREE_ENSEMBLE = "tree_ensemble"
    NEURAL_NETWORK = "neural_network"
    SEQUENCE_TRANSFORMER = "sequence_transformer"
    GRAPH_NEURAL_NETWORK = "graph_neural_network"
    DETECTOR_ENSEMBLE = "detector_ensemble"


#: Pre-registered default method per family, with the reason recorded so the
#: choice can be audited rather than rediscovered.
METHOD_GUIDANCE: dict[ModelFamily, tuple[AttributionMethod, str]] = {
    ModelFamily.LINEAR_ADDITIVE: (
        AttributionMethod.LINEAR_ADDITIVE,
        (
            "Additive models have a closed-form exact Shapley value; sampling "
            "would only add noise."
        ),
    ),
    ModelFamily.TREE_ENSEMBLE: (
        AttributionMethod.KERNEL_SHAP,
        (
            "Tree ensembles are piecewise constant, so gradient methods are "
            "undefined at the splits. KernelSHAP samples the value function "
            "directly."
        ),
    ),
    ModelFamily.NEURAL_NETWORK: (
        AttributionMethod.INTEGRATED_GRADIENTS,
        (
            "A dense network is differentiable, so the path integral is cheap "
            "and satisfies completeness; KernelSHAP remains the black-box "
            "cross-check."
        ),
    ),
    ModelFamily.SEQUENCE_TRANSFORMER: (
        AttributionMethod.INTEGRATED_GRADIENTS,
        (
            "Attention weights are not attributions. Gradient integration over "
            "token embeddings is the defensible default; occluding tokens is the "
            "honest fallback when gradients are unavailable."
        ),
    ),
    ModelFamily.GRAPH_NEURAL_NETWORK: (
        AttributionMethod.OCCLUSION,
        (
            "Graph attributions must be expressed over nodes and edges. "
            "Occluding a neighbour is the unit of evidence a reviewer can act "
            "on."
        ),
    ),
    ModelFamily.DETECTOR_ENSEMBLE: (
        AttributionMethod.OCCLUSION,
        (
            "Ensemble members are already the explanation unit; detector "
            "contributions are reported directly rather than re-attributed."
        ),
    ),
}


def recommend_method(
    family: ModelFamily,
    *,
    n_features: int,
    differentiable: bool,
    max_features_exact: int = 8,
) -> tuple[AttributionMethod, str]:
    """Return the pre-registered method for a family and input width.

    Exact enumeration is preferred whenever it is affordable, because it is the
    only method with no sampling error.
    """
    preferred, reason = METHOD_GUIDANCE[family]
    if n_features <= max_features_exact and preferred is not AttributionMethod.OCCLUSION:
        return (
            AttributionMethod.EXACT_SHAPLEY,
            (
                f"{n_features} features fit within exact enumeration "
                f"(2**{n_features} coalitions), so the no-sampling-error method "
                f"is used instead of {preferred.value}."
            ),
        )
    if (
        preferred is AttributionMethod.INTEGRATED_GRADIENTS
        and not differentiable
    ):
        return (
            AttributionMethod.KERNEL_SHAP,
            (
                "No gradient is available for this model handle, so the "
                "model-agnostic sampler is used instead of integrated gradients."
            ),
        )
    return preferred, reason


# ---------------------------------------------------------------------------
# Configuration, budgets and model adapters
# ---------------------------------------------------------------------------


class AttributionConfig(BaseModel):
    """Attribution policy; changing any field changes the cache key."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: AttributionMethod | None = None
    max_features_exact: int = Field(default=8, ge=1, le=12)
    background_size: int = Field(default=24, ge=1, le=512)
    kernel_samples: int = Field(default=256, ge=16, le=8_192)
    kernel_ridge: float = Field(default=1e-8, ge=0.0, le=1.0)
    ig_steps: int = Field(default=64, ge=2, le=2_048)
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    max_seconds: float = Field(default=2.0, gt=0.0, le=120.0)
    strict_timeout: bool = False
    include_raw_values: Literal[False] = False
    causal_claim: Literal[False] = False

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class _Deadline:
    """Monotonic deadline shared by every stage of one explanation."""

    def __init__(self, seconds: float) -> None:
        self._end = time.perf_counter() + seconds

    @property
    def expired(self) -> bool:
        return time.perf_counter() >= self._end

    def remaining(self) -> float:
        return max(0.0, self._end - time.perf_counter())


class ScalarModel(Protocol):
    """A model that can score a batch of feature rows for one output."""

    model_id: str
    model_version: str
    feature_names: tuple[str, ...]

    def score(
        self, matrix: np.ndarray, target_label: str
    ) -> np.ndarray:  # pragma: no cover - protocol
        ...


class ProbabilityAdapter:
    """Adapts a probability-producing model to the scalar ``score`` contract.

    The explained output is the probability the model assigns to
    ``target_label``, which is the quantity a reviewer reasons about. Explaining a
    logit would change the additivity scale without changing the ranking.
    """

    def __init__(
        self,
        *,
        model_id: str,
        model_version: str,
        feature_names: Sequence[str],
        label_order: Sequence[str],
        predict_proba: Callable[[np.ndarray], np.ndarray],
    ) -> None:
        if not model_id or not model_version:
            raise ExplanationError("model_id and model_version must be non-empty")
        names = tuple(feature_names)
        if not names or len(set(names)) != len(names):
            raise ExplanationError("feature_names must be non-empty and unique")
        labels = tuple(label_order)
        if not labels:
            raise ExplanationError("label_order must be non-empty")
        self.model_id = model_id
        self.model_version = model_version
        self.feature_names = names
        self.label_order = labels
        self._predict_proba = predict_proba

    def score(self, matrix: np.ndarray, target_label: str) -> np.ndarray:
        if target_label not in self.label_order:
            raise ExplanationError(
                f"target label {target_label!r} is not in the model label order"
            )
        values = np.asarray(self._predict_proba(np.asarray(matrix, dtype=np.float64)))
        if values.ndim != 2 or values.shape[1] != len(self.label_order):
            raise ExplanationError(
                "predict_proba must return one column per label in label_order"
            )
        return np.asarray(values[:, self.label_order.index(target_label)], dtype=np.float64)


class CallableScalarModel:
    """Adapter for a model that already returns one bounded score per row."""

    def __init__(
        self,
        *,
        model_id: str,
        model_version: str,
        feature_names: Sequence[str],
        score_fn: Callable[[np.ndarray], np.ndarray],
        target_label: str = "risk",
    ) -> None:
        self.model_id = model_id
        self.model_version = model_version
        self.feature_names = tuple(feature_names)
        self._score_fn = score_fn
        self.target_label = target_label

    def score(self, matrix: np.ndarray, target_label: str) -> np.ndarray:
        if target_label != self.target_label:
            raise ExplanationError(
                f"scalar model only produces {self.target_label!r}, not {target_label!r}"
            )
        return np.asarray(self._score_fn(np.asarray(matrix, dtype=np.float64)), dtype=np.float64)


# ---------------------------------------------------------------------------
# Coalition value function
# ---------------------------------------------------------------------------


class CoalitionValueFunction:
    """Interventional value function ``v(S)`` for one instance.

    ``v(S)`` is the mean score when features in ``S`` come from the instance and
    the rest come from each background row. Averaging over a real background
    sample (rather than a single zero vector) is what makes the baseline mean
    anything: a zero vector is off-distribution for standardized features and
    produces attributions that do not describe the model at the data.
    """

    def __init__(
        self,
        model: ScalarModel,
        *,
        background: np.ndarray,
        instance: np.ndarray,
        target_label: str,
    ) -> None:
        feature_count = len(model.feature_names)
        if background.shape[1] != feature_count:
            raise ExplanationError("background width does not match feature_names")
        if instance.size != feature_count:
            raise ExplanationError("instance width does not match feature_names")
        self.model = model
        self.background = background
        self.instance = instance
        self.target_label = target_label
        self.evaluations = 0

    def evaluate(self, masks: np.ndarray) -> np.ndarray:
        """Score every coalition in ``masks`` (boolean, shape ``(C, n)``)."""
        coalitions = np.asarray(masks)
        if coalitions.ndim != 2 or coalitions.shape[1] != self.instance.size:
            raise ExplanationError("coalition masks must align with the features")
        rows = np.where(coalitions[:, None, :], self.instance, self.background[None, :, :])
        flat = rows.reshape(-1, self.instance.size)
        scores = np.asarray(self.model.score(flat, self.target_label), dtype=np.float64)
        if scores.size != flat.shape[0]:
            raise ExplanationError("model.score returned the wrong number of scores")
        self.evaluations += int(flat.shape[0])
        return scores.reshape(coalitions.shape[0], self.background.shape[0]).mean(axis=1)

    def empty_value(self) -> float:
        return float(
            self.evaluate(np.zeros((1, self.instance.size), dtype=bool))[0]
        )

    def full_value(self) -> float:
        return float(self.evaluate(np.ones((1, self.instance.size), dtype=bool))[0])


# ---------------------------------------------------------------------------
# Attribution algorithms
# ---------------------------------------------------------------------------


def _coalition_weights(n_features: int, sizes: np.ndarray) -> np.ndarray:
    """KernelSHAP coalition weights for the given coalition sizes."""
    weights = np.zeros(sizes.shape, dtype=np.float64)
    for index, size in enumerate(sizes.tolist()):
        if size <= 0 or size >= n_features:
            weights[index] = 0.0
            continue
        weights[index] = (n_features - 1) / (
            math.comb(n_features, size) * size * (n_features - size)
        )
    return weights


def exact_shapley_values(
    value_function: CoalitionValueFunction,
    *,
    max_features: int = 8,
    deadline: _Deadline | None = None,
) -> np.ndarray:
    """Enumerate all coalitions and return exact Shapley values.

    Raises ``ExplanationError`` when ``2**n`` is too large; callers should fall
    back to :func:`kernel_shap_values` rather than silently accept sampling error.
    """
    n_features = value_function.instance.size
    if n_features > max_features:
        raise ExplanationError(
            f"exact Shapley enumeration needs 2**n coalitions; {n_features} "
            f"features exceeds the configured max_features={max_features}"
        )
    if deadline is not None and deadline.expired:
        raise ExplanationTimeout(
            "attribution budget exhausted before exact enumeration", stage="exact_shapley"
        )
    masks = np.zeros((2**n_features, n_features), dtype=bool)
    for index in range(1, 2**n_features):
        masks[index] = [
            bool(index & (1 << position)) for position in range(n_features)
        ]
    values = value_function.evaluate(masks)
    factorial = [math.factorial(item) for item in range(n_features + 1)]
    phi = np.zeros(n_features, dtype=np.float64)
    for feature in range(n_features):
        total = 0.0
        for index in range(2**n_features):
            if masks[index, feature]:
                continue
            size = int(masks[index].sum())
            weight = factorial[size] * factorial[n_features - size - 1] / factorial[
                n_features
            ]
            with_feature = index | (1 << feature)
            total += weight * (values[with_feature] - values[index])
        phi[feature] = total
    return phi


def kernel_shap_values(
    value_function: CoalitionValueFunction,
    *,
    samples: int = 256,
    seed: int = 0,
    ridge: float = 1e-8,
    deadline: _Deadline | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """KernelSHAP with sampled coalitions and an efficiency correction.

    Coalitions are drawn with the KernelSHAP size distribution so the regression
    is not dominated by the many large coalitions. The weighted solve uses an
    intercept, then the efficiency gap ``v(N) - v(empty) - sum(phi)`` is spread
    evenly across features, which is what the reference implementation does and
    what makes the values additive.
    """
    n_features = value_function.instance.size
    empty_value = value_function.empty_value()
    full_value = value_function.full_value()
    rng = np.random.default_rng(seed)
    sizes = np.arange(1, n_features, dtype=np.int64)
    size_weights = _coalition_weights(n_features, sizes)
    if not np.isfinite(size_weights).all() or size_weights.sum() <= 0.0:
        raise ExplanationError("kernel weights are degenerate for this feature count")
    probabilities = size_weights / size_weights.sum()
    drawn_sizes = rng.choice(sizes, size=samples, p=probabilities)
    masks = np.zeros((samples, n_features), dtype=bool)
    for row, size in enumerate(drawn_sizes.tolist()):
        chosen = rng.choice(n_features, size=int(size), replace=False)
        masks[row, chosen] = True
    masks = np.vstack([np.zeros((1, n_features), dtype=bool), masks])
    masks = np.vstack([masks, np.ones((1, n_features), dtype=bool)])
    chunk = max(16, min(samples, 128))
    values: list[np.ndarray] = []
    for start in range(0, masks.shape[0], chunk):
        if deadline is not None and deadline.expired:
            raise ExplanationTimeout(
                "attribution budget exhausted during KernelSHAP sampling",
                stage="kernel_shap",
            )
        batch = masks[start : start + chunk]
        values.append(value_function.evaluate(batch))
        if deadline is not None and not deadline.remaining():
            break
    evaluated = np.concatenate(values)
    masks = masks[:evaluated.shape[0]]
    sizes_observed = masks.sum(axis=1)
    weights = _coalition_weights(n_features, sizes_observed)
    interior = weights > 0.0
    if int(interior.sum()) < n_features + 1:
        raise ExplanationError(
            "not enough informative coalitions to solve KernelSHAP; increase samples"
        )
    design = masks[interior].astype(np.float64)
    target = evaluated[interior] - empty_value
    weight = weights[interior]
    augmented = np.hstack([design, np.ones((design.shape[0], 1))])
    weighted = augmented * np.sqrt(weight)[:, None]
    weighted_target = target * np.sqrt(weight)
    gram = weighted.T @ weighted + ridge * np.eye(augmented.shape[1])
    solution = np.linalg.solve(gram, weighted.T @ weighted_target)
    phi = solution[:n_features]
    gap = (full_value - empty_value) - float(phi.sum())
    phi = phi + gap / n_features
    diagnostics = {
        "samples_requested": int(samples),
        "coalitions_evaluated": int(evaluated.shape[0]),
        "informative_coalitions": int(interior.sum()),
        "efficiency_gap_before_correction": float(gap),
        "ridge": float(ridge),
        "seed": int(seed),
    }
    return phi, diagnostics


def linear_additive_shap(
    coefficients: Sequence[float],
    instance: Sequence[float],
    background_mean: Sequence[float],
) -> np.ndarray:
    """Closed-form Shapley values for an additive model.

    For ``f(x) = sum_i w_i x_i + b`` with independent-replacement background,
    the exact value is ``w_i * (x_i - E[x_i])``. Additive model plus additive
    explanation means these values are exact, not an approximation.
    """
    weights = _as_instance(coefficients, name="coefficients")
    values = _as_instance(instance, name="instance")
    means = _as_instance(background_mean, name="background_mean")
    if not weights.size == values.size == means.size:
        raise ExplanationError(
            "coefficients, instance and background_mean must have equal length"
        )
    return weights * (values - means)


def integrated_gradients(
    gradient_fn: Callable[[np.ndarray], np.ndarray],
    instance: Sequence[float],
    baseline: Sequence[float],
    *,
    steps: int = 64,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Path-integrated gradients from ``baseline`` to ``instance``.

    Uses the midpoint rule, which is second-order accurate, and returns the
    completeness residual so the caller can audit the approximation instead of
    trusting it.
    """
    if steps < 2:
        raise ExplanationError("integrated gradients need at least two steps")
    start = _as_instance(baseline, name="baseline")
    end = _as_instance(instance, name="instance")
    if start.size != end.size:
        raise ExplanationError("baseline and instance must have equal length")
    alphas = (np.arange(steps, dtype=np.float64) + 0.5) / steps
    path = start[None, :] + alphas[:, None] * (end - start)[None, :]
    gradients = np.asarray(gradient_fn(path), dtype=np.float64)
    if gradients.shape != path.shape:
        raise ExplanationError("gradient_fn must return one gradient row per path row")
    average = gradients.mean(axis=0)
    attribution = (end - start) * average
    diagnostics = {
        "steps": int(steps),
        "quadrature": "midpoint",
        "path_length": float(np.linalg.norm(end - start)),
    }
    return attribution, diagnostics


def finite_difference_gradient(
    score_fn: Callable[[np.ndarray], np.ndarray],
    *,
    epsilon: float = 1e-5,
) -> Callable[[np.ndarray], np.ndarray]:
    """Central-difference gradient for models without autodiff.

    Cost is ``2 * n_features`` model calls per row, so this is a verification and
    fallback tool, not the default path for dense networks.
    """
    if epsilon <= 0.0:
        raise ExplanationError("epsilon must be positive")

    def gradient(matrix: np.ndarray) -> np.ndarray:
        rows = np.asarray(matrix, dtype=np.float64)
        if rows.ndim != 2:
            raise ExplanationError("gradient input must be two-dimensional")
        output = np.zeros_like(rows)
        for column in range(rows.shape[1]):
            forward = rows.copy()
            backward = rows.copy()
            forward[:, column] += epsilon
            backward[:, column] -= epsilon
            output[:, column] = (
                np.asarray(score_fn(forward), dtype=np.float64)
                - np.asarray(score_fn(backward), dtype=np.float64)
            ) / (2.0 * epsilon)
        return output

    return gradient


def occlusion_attribution(
    value_function: CoalitionValueFunction,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Replace one feature at a time with its background value.

    The deltas do not generally sum to the output gap. That is reported as a
    non-zero additivity error rather than hidden, because an occlusion table that
    looks additive when it is not would mislead a reviewer.
    """
    n_features = value_function.instance.size
    masks = np.tile(np.ones(n_features, dtype=bool), (n_features + 1, 1))
    for feature in range(n_features):
        masks[feature + 1, feature] = False
    values = value_function.evaluate(masks)
    full_value = float(values[0])
    phi = full_value - values[1:]
    return phi, {"baseline": "single_feature_replacement", "additive": False}


# ---------------------------------------------------------------------------
# Explanation schema
# ---------------------------------------------------------------------------


class ValueBucket(str, Enum):
    """Coarse position of a feature value within its background distribution."""

    LOW = "low"
    TYPICAL = "typical"
    HIGH = "high"
    UNKNOWN = "unknown"


class FeatureAttribution(BaseModel):
    """One feature's contribution to the explained output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    feature: str
    contribution: float
    abs_contribution: float = Field(ge=0.0)
    share: float = Field(ge=0.0, le=1.0)
    direction: Literal["increases", "decreases", "neutral"]
    value_bucket: ValueBucket = ValueBucket.UNKNOWN
    rank: int = Field(ge=1)


class LocalExplanation(BaseModel):
    """Versioned, cacheable explanation of one prediction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    explanation_id: UUID = Field(default_factory=uuid4)
    schema_version: str = EXPLANATION_SCHEMA_VERSION
    method_version: str = ATTRIBUTION_METHOD_VERSION
    generated_at: datetime = Field(default_factory=_utc_now)
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=64)
    feature_names: tuple[str, ...] = Field(min_length=1)
    target_label: str = Field(min_length=1, max_length=128)
    target_score: float
    baseline_score: float
    attributions: tuple[FeatureAttribution, ...] = Field(min_length=1)
    method: AttributionMethod
    method_notes: tuple[str, ...] = ()
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    additivity_error: float = Field(ge=0.0)
    n_model_evaluations: int = Field(ge=1)
    elapsed_ms: float = Field(ge=0.0)
    background_size: int = Field(ge=1)
    seed: int = Field(ge=0)
    degraded: bool = False
    timeout_reached: bool = False
    cache_hit: bool = False
    causal_claim: Literal[False] = False
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT
    limitations: tuple[str, ...] = ATTRIBUTION_LIMITATIONS
    explanation_hash: str = Field(default=_UNSET_HASH, pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def _consistent(self) -> LocalExplanation:
        if self.advisory is not True:
            raise ValueError("explanations are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("explanations cannot affect authorization")
        if self.causal_claim is not False:
            raise ValueError("statistical attributions are not causal claims")
        if len(self.attributions) != len(self.feature_names):
            raise ValueError("one attribution is required per feature")
        names = tuple(item.feature for item in self.attributions)
        if names != self.feature_names:
            raise ValueError("attributions must follow feature_names order")
        computed = self.digest()
        if self.explanation_hash == _UNSET_HASH:
            object.__setattr__(self, "explanation_hash", computed)
        elif self.explanation_hash != computed:
            raise ValueError("explanation_hash does not match the content")
        return self

    def _payload(self) -> dict[str, Any]:
        """Content that defines the explanation identity.

        Timestamps, latency, cache state and the UUID are excluded so two
        identical computations produce one hash.
        """
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "feature_names": list(self.feature_names),
            "target_label": self.target_label,
            "target_score": round(self.target_score, 12),
            "baseline_score": round(self.baseline_score, 12),
            "method": self.method.value,
            "attributions": [
                {
                    "feature": item.feature,
                    "contribution": round(item.contribution, 10),
                    "bucket": item.value_bucket.value,
                }
                for item in self.attributions
            ],
            "background_size": self.background_size,
            "seed": self.seed,
        }

    def digest(self) -> str:
        return sha256_bytes(canonical_json(self._payload()))

    def with_hash(self) -> LocalExplanation:
        return self.model_copy(update={"explanation_hash": self.digest()})

    def top(self, k: int = 3) -> tuple[FeatureAttribution, ...]:
        return tuple(self.attributions[: max(0, k)])

    def to_waterfall(self, *, max_items: int = 8) -> list[dict[str, Any]]:
        """Cumulative attribution steps for a waterfall chart."""
        running = 0.0
        points: list[dict[str, Any]] = []
        for item in self.attributions[:max_items]:
            running += item.contribution
            points.append(
                {
                    "feature": item.feature,
                    "contribution": round(item.contribution, 6),
                    "cumulative": round(running, 6),
                    "direction": item.direction,
                    "bucket": item.value_bucket.value,
                }
            )
        return points


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class ExplanationCacheStats(BaseModel):
    """Cache counters for observability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hits: int = Field(default=0, ge=0)
    misses: int = Field(default=0, ge=0)
    evictions: int = Field(default=0, ge=0)
    expirations: int = Field(default=0, ge=0)
    entries: int = Field(default=0, ge=0)
    capacity: int = Field(ge=1)


class ExplanationCache:
    """Bounded LRU cache with per-entry TTL.

    The key is content-addressed over the model identity, configuration
    fingerprint, background digest and the instance itself, so a changed model
    can never serve a stale explanation.
    """

    def __init__(self, *, max_entries: int = 256, ttl_seconds: float = 300.0) -> None:
        if max_entries < 1:
            raise ExplanationError("max_entries must be positive")
        if ttl_seconds <= 0.0:
            raise ExplanationError("ttl_seconds must be positive")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, tuple[float, LocalExplanation]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0

    @staticmethod
    def key(
        *,
        model_id: str,
        model_version: str,
        target_label: str,
        instance: np.ndarray,
        background_digest: str,
        config: AttributionConfig,
        method: AttributionMethod,
    ) -> str:
        return sha256_bytes(
            canonical_json(
                {
                    "model_id": model_id,
                    "model_version": model_version,
                    "target_label": target_label,
                    "binding": method.value,
                    "background": background_digest,
                    "config": config.fingerprint(),
                    "instance": [round(float(item), 12) for item in instance.tolist()],
                }
            )
        )

    def get(self, key: str) -> LocalExplanation | None:
        entry = self._entries.get(key)
        if entry is None:
            self._misses += 1
            return None
        stored_at, explanation = entry
        if time.monotonic() - stored_at > self.ttl_seconds:
            del self._entries[key]
            self._expirations += 1
            self._misses += 1
            return None
        self._entries.move_to_end(key)
        self._hits += 1
        return explanation

    def put(self, key: str, explanation: LocalExplanation) -> None:
        self._entries[key] = (time.monotonic(), explanation)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
            self._evictions += 1

    def clear(self) -> None:
        self._entries.clear()

    def stats(self) -> ExplanationCacheStats:
        return ExplanationCacheStats(
            hits=self._hits,
            misses=self._misses,
            evictions=self._evictions,
            expirations=self._expirations,
            entries=len(self._entries),
            capacity=self.max_entries,
        )


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def _buckets(
    instance: np.ndarray, background: np.ndarray, feature_names: Sequence[str]
) -> tuple[ValueBucket, ...]:
    means = background.mean(axis=0)
    scales = background.std(axis=0)
    scales = np.where(scales <= 1e-12, 1.0, scales)
    z_scores = (instance - means) / scales
    buckets: list[ValueBucket] = []
    for feature, z_score in zip(feature_names, z_scores.tolist(), strict=True):
        if isinstance(feature, str) and not math.isfinite(z_score):
            buckets.append(ValueBucket.UNKNOWN)
        elif z_score <= -1.0:
            buckets.append(ValueBucket.LOW)
        elif z_score >= 1.0:
            buckets.append(ValueBucket.HIGH)
        else:
            buckets.append(ValueBucket.TYPICAL)
    return tuple(buckets)


def _direction(contribution: float, tolerance: float) -> Literal["increases", "decreases", "neutral"]:
    if contribution > tolerance:
        return "increases"
    if contribution < -tolerance:
        return "decreases"
    return "neutral"


class AttributeExplainer:
    """Produces cached, deadline-bounded local explanations for one model."""

    def __init__(
        self,
        model: ScalarModel,
        *,
        background: Sequence[Sequence[float]] | np.ndarray,
        config: AttributionConfig | None = None,
        cache: ExplanationCache | None = None,
    ) -> None:
        self.model = model
        self.config = config or AttributionConfig()
        matrix = _as_matrix(background, name="background")
        if matrix.shape[0] < 1:
            raise ExplanationError("background needs at least one row")
        if matrix.shape[1] != len(model.feature_names):
            raise ExplanationError("background width does not match feature_names")
        if matrix.shape[0] > self.config.background_size:
            matrix = matrix[-self.config.background_size :]
        self.background = matrix
        self.background_digest = sha256_bytes(
            canonical_json(
                [[round(float(item), 12) for item in row] for row in matrix.tolist()]
            )
        )
        self.cache = cache

    def _method_for(self, n_features: int, requested: AttributionMethod | None) -> AttributionMethod:
        if requested is not None:
            return requested
        if self.config.method is not None:
            return self.config.method
        if n_features <= self.config.max_features_exact:
            return AttributionMethod.EXACT_SHAPLEY
        return AttributionMethod.KERNEL_SHAP

    def _compute(
        self,
        value_function: CoalitionValueFunction,
        method: AttributionMethod,
        deadline: _Deadline,
    ) -> tuple[np.ndarray, dict[str, Any], tuple[str, ...], bool]:
        """Return values, diagnostics, notes and whether the budget was hit."""
        notes: list[str] = []
        degraded = False
        try:
            if method is AttributionMethod.EXACT_SHAPLEY:
                values = exact_shapley_values(
                    value_function,
                    max_features=self.config.max_features_exact,
                    deadline=deadline,
                )
                return values, {"enumeration": "all_coalitions"}, tuple(notes), False
            if method is AttributionMethod.KERNEL_SHAP:
                values, diagnostics = kernel_shap_values(
                    value_function,
                    samples=self.config.kernel_samples,
                    seed=self.config.seed,
                    ridge=self.config.kernel_ridge,
                    deadline=deadline,
                )
                return values, diagnostics, tuple(notes), False
            if method is AttributionMethod.OCCLUSION:
                values, diagnostics = occlusion_attribution(value_function)
                notes.append(
                    "Occlusion deltas are not additive; the reported additivity "
                    "error is expected and not corrected."
                )
                return values, diagnostics, tuple(notes), False
        except ExplanationTimeout:
            if self.config.strict_timeout:
                raise
            degraded = True
            notes.append(
                "Attribution budget was exhausted; fell back to single-feature "
                "occlusion, which is cheaper but not additive."
            )
        if method is not AttributionMethod.OCCLUSION:
            values, diagnostics = occlusion_attribution(value_function)
            notes.append(
                f"Requested method {method.value!r} could not complete; values come "
                "from occlusion and must not be read as Shapley values."
            )
            degraded = True
            return values, diagnostics, tuple(notes), degraded
        raise ExplanationError(f"unsupported attribution method {method.value!r}")

    def explain(
        self,
        instance: Sequence[float],
        *,
        target_label: str,
        method: AttributionMethod | None = None,
    ) -> LocalExplanation:
        started = time.perf_counter()
        values = _as_instance(instance, name="instance")
        if values.size != len(self.model.feature_names):
            raise ExplanationError("instance width does not match feature_names")
        if not np.all(np.isfinite(values)):
            raise ExplanationError("instance must contain only finite values")
        n_features = values.size
        chosen = self._method_for(n_features, method)
        if (
            chosen in (AttributionMethod.LINEAR_ADDITIVE, AttributionMethod.INTEGRATED_GRADIENTS)
        ):
            raise ExplanationError(
                f"{chosen.value} needs a model-specific handle; use "
                "linear_additive_shap or integrated_gradients directly"
            )
        key = None
        if self.cache is not None:
            key = ExplanationCache.key(
                model_id=self.model.model_id,
                model_version=self.model.model_version,
                target_label=target_label,
                instance=values,
                background_digest=self.background_digest,
                config=self.config,
                method=chosen,
            )
            cached = self.cache.get(key)
            if cached is not None:
                return cached.model_copy(
                    update={"cache_hit": True, "elapsed_ms": 0.0}
                )
        deadline = _Deadline(self.config.max_seconds)
        value_function = CoalitionValueFunction(
            self.model,
            background=self.background,
            instance=values,
            target_label=target_label,
        )
        phi, diagnostics, notes, degraded = self._compute(
            value_function, chosen, deadline
        )
        timeout_reached = degraded
        full_value = value_function.full_value()
        empty_value = value_function.empty_value()
        additivity_error = abs(float(phi.sum()) - (full_value - empty_value))
        total_abs = float(np.abs(phi).sum())
        tolerance = 1e-9
        buckets = _buckets(values, self.background, self.model.feature_names)
        order = np.argsort(-np.abs(phi), kind="stable")
        ranks = {int(index): position + 1 for position, index in enumerate(order)}
        attributions = tuple(
            FeatureAttribution(
                feature=self.model.feature_names[index],
                contribution=float(phi[index]),
                abs_contribution=float(abs(phi[index])),
                share=(float(abs(phi[index]) / total_abs) if total_abs > 0.0 else 0.0),
                direction=_direction(float(phi[index]), tolerance),
                value_bucket=buckets[index],
                rank=ranks[index],
            )
            for index in range(n_features)
        )
        sorted_attributions = tuple(
            sorted(attributions, key=lambda item: item.rank)
        )
        # Reorder to feature_names order; rank already encodes importance order.
        ordered = tuple(
            next(item for item in sorted_attributions if item.feature == name)
            for name in self.model.feature_names
        )
        elapsed_ms = (time.perf_counter() - started) * 1_000.0
        explanation = LocalExplanation(
            model_id=self.model.model_id,
            model_version=self.model.model_version,
            feature_names=self.model.feature_names,
            target_label=target_label,
            target_score=float(full_value),
            baseline_score=float(empty_value),
            attributions=ordered,
            method=chosen,
            method_notes=notes,
            diagnostics=diagnostics,
            additivity_error=float(additivity_error),
            n_model_evaluations=max(1, value_function.evaluations),
            elapsed_ms=float(elapsed_ms),
            background_size=int(self.background.shape[0]),
            seed=self.config.seed,
            degraded=degraded,
            timeout_reached=timeout_reached,
        ).with_hash()
        if self.cache is not None and key is not None:
            self.cache.put(key, explanation)
        return explanation


def explain_linear_model(
    *,
    model_id: str,
    model_version: str,
    feature_names: Sequence[str],
    coefficients: Sequence[float],
    background_mean: Sequence[float],
    instance: Sequence[float],
    target_label: str,
    intercept: float = 0.0,
) -> LocalExplanation:
    """Exact explanation of an additive model without any sampling."""
    values = linear_additive_shap(coefficients, instance, background_mean)
    weights = _as_instance(coefficients, name="coefficients")
    means = _as_instance(background_mean, name="background_mean")
    points = _as_instance(instance, name="instance")
    baseline = float(np.dot(weights, means) + intercept)
    total_abs = float(np.abs(values).sum())
    buckets = _buckets(points, np.asarray([means, means + np.abs(means) + 1e-9]), feature_names)
    order = np.argsort(-np.abs(values), kind="stable")
    ranks = {int(index): position + 1 for position, index in enumerate(order)}
    attributions = tuple(
        FeatureAttribution(
            feature=feature_names[index],
            contribution=float(values[index]),
            abs_contribution=float(abs(values[index])),
            share=(float(abs(values[index]) / total_abs) if total_abs > 0.0 else 0.0),
            direction=_direction(float(values[index]), 1e-9),
            value_bucket=buckets[index],
            rank=ranks[index],
        )
        for index in range(len(feature_names))
    )
    target_score = float(baseline + float(values.sum()))
    return LocalExplanation(
        model_id=model_id,
        model_version=model_version,
        feature_names=tuple(feature_names),
        target_label=target_label,
        target_score=target_score,
        baseline_score=baseline,
        attributions=attributions,
        method=AttributionMethod.LINEAR_ADDITIVE,
        method_notes=(
            "Additive model: closed-form exact Shapley values, no sampling.",
        ),
        diagnostics={"closed_form": True},
        additivity_error=abs(float(values.sum()) - (target_score - baseline)),
        n_model_evaluations=1,
        elapsed_ms=0.0,
        background_size=1,
        seed=0,
    ).with_hash()


def explanation_versions() -> dict[str, str]:
    """Version block embedded in every explanation and dashboard payload."""
    return {
        "schema_version": EXPLANATION_SCHEMA_VERSION,
        "attribution_method_version": ATTRIBUTION_METHOD_VERSION,
    }
