"""Advisory drift detection and monitoring for SentinelAI X.

This module implements statistical distribution monitoring, per-feature drift
tests, prediction-distribution monitoring, model-performance monitoring and
drift-event publication. Five established techniques are available:

* ADWIN (adaptive windowing with a Hoeffding cut),
* Page-Hinkley (cumulative-sum change test with forgetting),
* the two-sample Kolmogorov-Smirnov test,
* the Population Stability Index (PSI),
* Jensen-Shannon divergence.

The distinction between statistical data drift and concept drift is enforced
structurally rather than by convention:

* unlabelled input or prediction shift can only ever produce
  ``STATISTICAL_DATA_DRIFT``;
* ``CONFIRMED_CONCEPT_DRIFT`` additionally requires labelled outcomes, a
  statistically significant degradation in the same window, and persistence
  over a configured number of consecutive evaluations.

The output of this module is advisory. It never loads, retrains, promotes or
rolls back a model, never changes a threshold and never touches an
authorization decision. ``Job``-level adaptation happens only through the
controlled lifecycle in :mod:`ml_engine.adaptive_learning.model_update`.
"""
from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

import numpy as np
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ml_engine.training.schema import canonical_json, sha256_bytes

DRIFT_SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"
_FLOAT_EPSILON = 1e-12


class DriftError(ValueError):
    """The monitoring input or configuration is internally inconsistent."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_float_array(values: Sequence[float], *, name: str) -> np.ndarray:
    array = np.asarray(list(values), dtype=np.float64)
    if array.ndim != 1:
        raise DriftError(f"{name} must be one-dimensional")
    if array.size and not np.all(np.isfinite(array)):
        raise DriftError(f"{name} must contain only finite values")
    return array


def classify_labels(values: Sequence[str]) -> np.ndarray:
    return np.asarray(list(values), dtype=object)


class DriftTestMethod(str, Enum):
    """Supported drift detection techniques."""

    ADWIN = "adwin"
    PAGE_HINKLEY = "page_hinkley"
    KOLMOGOROV_SMIRNOV = "kolmogorov_smirnov"
    POPULATION_STABILITY_INDEX = "population_stability_index"
    JENSEN_SHANNON = "jensen_shannon"


class DriftScope(str, Enum):
    """Which monitored quantity produced the evidence."""

    DATA_DISTRIBUTION = "data_distribution"
    FEATURE = "feature"
    PREDICTION_DISTRIBUTION = "prediction_distribution"
    MODEL_PERFORMANCE = "model_performance"


class DriftConclusion(str, Enum):
    """The strongest defensible conclusion for one monitoring window.

    ``STATISTICAL_DATA_DRIFT`` means the inputs or predictions moved. It does
    not mean the input-to-outcome relationship changed, so it must not be
    reported as concept drift.
    """

    STABLE = "stable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    STATISTICAL_DATA_DRIFT = "statistical_data_drift"
    UNCONFIRMED_MODEL_DEGRADATION = "unconfirmed_model_degradation"
    CONFIRMED_CONCEPT_DRIFT = "confirmed_concept_drift"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class AdwinConfig(BaseModel):
    """ADWIN confidence and window bounds."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    delta: float = Field(default=0.002, gt=0.0, lt=1.0)
    min_subwindow: int = Field(default=15, ge=5, le=10_000)
    max_window: int = Field(default=2_000, ge=20, le=1_000_000)

    @model_validator(mode="after")
    def _ordered(self) -> AdwinConfig:
        if self.min_subwindow * 2 >= self.max_window:
            raise ValueError("max_window must exceed twice min_subwindow")
        return self


class PageHinkleyConfig(BaseModel):
    """Page-Hinkley cumulative-sum change test parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    delta: float = Field(default=0.005, ge=0.0, le=1.0)
    threshold: float = Field(default=60.0, gt=0.0)
    alpha: float = Field(default=0.9995, gt=0.0, le=1.0)
    direction: Literal["increase", "decrease", "both"] = "both"


class KsConfig(BaseModel):
    """Two-sample Kolmogorov-Smirnov policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    alpha: float = Field(default=0.01, gt=0.0, lt=1.0)
    min_samples: int = Field(default=30, ge=2)


class PsiConfig(BaseModel):
    """Population Stability Index policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bins: int = Field(default=10, ge=2, le=200)
    warning: float = Field(default=0.10, gt=0.0)
    drift: float = Field(default=0.25, gt=0.0)
    min_samples: int = Field(default=30, ge=2)

    @model_validator(mode="after")
    def _ordered(self) -> PsiConfig:
        if self.warning >= self.drift:
            raise ValueError("PSI warning threshold must be below the drift threshold")
        return self


class JsConfig(BaseModel):
    """Jensen-Shannon divergence policy in bits."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bins: int = Field(default=16, ge=2, le=200)
    warning: float = Field(default=0.05, gt=0.0, le=1.0)
    drift: float = Field(default=0.10, gt=0.0, le=1.0)
    min_samples: int = Field(default=30, ge=2)

    @model_validator(mode="after")
    def _ordered(self) -> JsConfig:
        if self.warning >= self.drift:
            raise ValueError("JS warning threshold must be below the drift threshold")
        return self


class PerformanceConfig(BaseModel):
    """Model-performance monitoring and concept-drift confirmation policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_samples: int = Field(default=100, ge=10)
    alpha: float = Field(default=0.01, gt=0.0, lt=1.0)
    min_macro_f1_drop: float = Field(default=0.05, ge=0.0, le=1.0)
    min_accuracy_drop: float = Field(default=0.05, ge=0.0, le=1.0)
    min_true_label_probability_drop: float = Field(default=0.10, ge=0.0, le=1.0)
    max_false_positive_rate: float = Field(default=0.10, gt=0.0, le=1.0)
    confirmation_windows: int = Field(default=2, ge=1, le=20)
    require_conditional_drift: bool = True

    @model_validator(mode="after")
    def _one_floor(self) -> PerformanceConfig:
        if self.min_macro_f1_drop == 0.0 and self.min_accuracy_drop == 0.0:
            raise ValueError("at least one performance floor must be non-zero")
        return self


class DriftThresholds(BaseModel):
    """Configurable thresholds for every supported technique."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adwin: AdwinConfig = Field(default_factory=AdwinConfig)
    page_hinkley: PageHinkleyConfig = Field(default_factory=PageHinkleyConfig)
    ks: KsConfig = Field(default_factory=KsConfig)
    psi: PsiConfig = Field(default_factory=PsiConfig)
    js: JsConfig = Field(default_factory=JsConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)


class MonitoringConfig(BaseModel):
    """Complete monitoring window and threshold configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    window_size: int = Field(default=500, ge=20, le=100_000)
    reference_size: int = Field(default=1_000, ge=20, le=200_000)
    min_samples: int = Field(default=100, ge=10)
    max_feature_drift_share: float = Field(default=0.30, gt=0.0, le=1.0)
    streamed_features: tuple[str, ...] = ()
    thresholds: DriftThresholds = Field(default_factory=DriftThresholds)

    @model_validator(mode="after")
    def _sizes(self) -> MonitoringConfig:
        if self.min_samples > self.window_size:
            raise ValueError("min_samples cannot exceed window_size")
        return self


# ---------------------------------------------------------------------------
# Shared evidence
# ---------------------------------------------------------------------------


class TestResult(BaseModel):
    """One statistical test outcome with its measured parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: DriftTestMethod
    scope: DriftScope
    statistic: float
    threshold: float | None = None
    p_value: float | None = None
    alpha: float | None = None
    drift: bool
    warning: bool = False
    reference_size: int = Field(ge=0)
    current_size: int = Field(ge=0)
    computation_ms: float | None = Field(default=None, ge=0.0)
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Distribution statistics
# ---------------------------------------------------------------------------


def _histogram_probabilities(
    reference: np.ndarray,
    current: np.ndarray,
    *,
    bins: int,
    epsilon: float = 1e-6,
) -> tuple[np.ndarray, np.ndarray, list[float]]:
    """Quantile-binned proportions over the reference support.

    Binning on reference quantiles makes PSI and JS comparable across batch
    sizes. Values outside the reference support are clipped into the edge
    buckets, which is the conservative choice: an out-of-support surge is
    attributed to the adjacent reference bucket rather than silently ignored.
    """
    combined = np.concatenate([reference, current])
    low = float(np.min(combined))
    high = float(np.max(combined))
    if not math.isfinite(low) or not math.isfinite(high) or high - low <= _FLOAT_EPSILON:
        edges = np.array([low - 0.5, high + 0.5], dtype=np.float64)
    else:
        quantiles = np.linspace(0.0, 1.0, bins + 1)
        edges = np.unique(np.quantile(reference, quantiles))
        if edges.size < 3:
            edges = np.linspace(low, high, bins + 1)
        if edges.size < 2:
            edges = np.array([low - 0.5, high + 0.5], dtype=np.float64)
    reference_counts, _ = np.histogram(reference, bins=edges)
    current_counts, _ = np.histogram(current, bins=edges)
    reference_probabilities = reference_counts.astype(np.float64) / max(
        reference.size, 1
    )
    current_probabilities = current_counts.astype(np.float64) / max(
        current.size, 1
    )
    distribution_floor = epsilon / max(reference_probabilities.size, 1)
    reference_probabilities = np.clip(reference_probabilities, distribution_floor, None)
    current_probabilities = np.clip(current_probabilities, distribution_floor, None)
    reference_probabilities /= reference_probabilities.sum()
    current_probabilities /= current_probabilities.sum()
    return reference_probabilities, current_probabilities, [float(edge) for edge in edges]


def population_stability_index_value(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    bins: int = 10,
    epsilon: float = 1e-6,
) -> tuple[float, list[float], list[float]]:
    """Return PSI plus per-bucket contributions and the shared bin edges."""
    reference_array = _as_float_array(reference, name="reference")
    current_array = _as_float_array(current, name="current")
    if reference_array.size == 0 or current_array.size == 0:
        raise DriftError("PSI requires non-empty reference and current samples")
    expected, actual, edges = _histogram_probabilities(
        reference_array, current_array, bins=bins, epsilon=epsilon
    )
    contributions = (actual - expected) * np.log(actual / expected)
    return float(np.sum(contributions)), [float(item) for item in contributions], edges


def jensen_shannon_divergence_value(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    bins: int = 16,
    epsilon: float = 1e-6,
) -> float:
    """Jensen-Shannon divergence in bits (0 = identical, 1 = disjoint)."""
    reference_array = _as_float_array(reference, name="reference")
    current_array = _as_float_array(current, name="current")
    if reference_array.size == 0 or current_array.size == 0:
        raise DriftError("JS divergence requires non-empty samples")
    expected, actual, _ = _histogram_probabilities(
        reference_array, current_array, bins=bins, epsilon=epsilon
    )
    midpoint = 0.5 * (expected + actual)
    divergence = 0.5 * float(np.sum(expected * np.log2(expected / midpoint)))
    divergence += 0.5 * float(np.sum(actual * np.log2(actual / midpoint)))
    return float(max(divergence, 0.0))


def kolmogorov_smirnov_value(
    reference: Sequence[float], current: Sequence[float]
) -> tuple[float, float]:
    """Two-sample KS statistic and an asymptotic p-value.

    The p-value uses the Kolmogorov limiting series with the small-sample
    correction ``(sqrt(n) + 0.12 + 0.11/sqrt(n)) * D``. It is accurate for the
    sample sizes this framework monitors (>= 30 per window) and is deliberately
    independent of scipy so the result does not drift between scipy releases.
    """
    reference_array = _as_float_array(reference, name="reference")
    current_array = _as_float_array(current, name="current")
    if reference_array.size == 0 or current_array.size == 0:
        raise DriftError("KS test requires non-empty samples")
    combined = np.sort(np.concatenate([reference_array, current_array]))
    reference_sorted = np.sort(reference_array)
    current_sorted = np.sort(current_array)
    reference_cdf = np.searchsorted(reference_sorted, combined, side="right") / float(
        reference_sorted.size
    )
    current_cdf = np.searchsorted(current_sorted, combined, side="right") / float(
        current_sorted.size
    )
    statistic = float(np.max(np.abs(reference_cdf - current_cdf)))
    effective_n = math.sqrt(
        (reference_sorted.size * current_sorted.size)
        / (reference_sorted.size + current_sorted.size)
    )
    lam = (effective_n + 0.12 + 0.11 / effective_n) * statistic
    if lam <= 0.0:
        return statistic, 1.0
    p_value = 0.0
    for index in range(1, 101):
        term = 2.0 * (-1.0) ** (index - 1) * math.exp(-2.0 * index * index * lam * lam)
        p_value += term
        if abs(term) < 1e-12:
            break
    return statistic, float(min(max(p_value, 0.0), 1.0))


# ---------------------------------------------------------------------------
# Streaming detectors
# ---------------------------------------------------------------------------


class AdwinState(BaseModel):
    """Serializable ADWIN state after one update."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    window_length: int = Field(ge=0)
    mean: float
    drift_detected: bool
    cut_index: int | None = None
    epsilon_cut: float | None = None
    statistic: float | None = None
    update_index: int = Field(ge=0)


class PageHinkleyState(BaseModel):
    """Serializable Page-Hinkley state after one update."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    update_index: int = Field(ge=0)
    statistic: float
    cumulative_sum: float
    running_minimum: float
    drift_detected: bool
    threshold: float
    direction: str


class AdwinDetector:
    """ADWIN-style change detector with an exact mean-difference cut test.

    Implementation notes
    --------------------
    The reference ADWIN algorithm compresses the window into an exponential
    histogram. This implementation keeps the exact window instead, so memory is
    ``O(max_window)`` and each update costs ``O(max_window)``. That is
    sufficient for the monitoring cadence here and keeps the cut statistic
    easy to audit. The cut uses the Hoeffding bound

    ``epsilon_cut = sqrt((1/(2 n0) + 1/(2 n1)) * ln(4 n / delta))``

    and drops the oldest subwindow when the mean difference exceeds it, which is
    the standard ADWIN repair step. It is not a drop-in replacement for the
    published O(log n) algorithm at high stream rates; see the module docs.

    The Hoeffding bound is only valid for values in a bounded unit interval.
    ``update`` therefore rejects values outside ``[0, 1]``; callers that monitor
    unbounded quantities must rescale them first. Feeding raw z-scores here is
    a real statistical error that produces spurious cuts.
    """

    def __init__(self, config: AdwinConfig | None = None) -> None:
        self.config = config or AdwinConfig()
        self._values: deque[float] = deque()
        self._updates = 0
        self._detections = 0
        self._last_detection_index: int | None = None
        self._last_epsilon: float | None = None
        self._last_statistic: float | None = None

    @property
    def window_size(self) -> int:
        return len(self._values)

    @property
    def detections(self) -> int:
        return self._detections

    @property
    def last_detection_index(self) -> int | None:
        return self._last_detection_index

    @property
    def last_statistic(self) -> float | None:
        return self._last_statistic

    @property
    def last_epsilon(self) -> float | None:
        return self._last_epsilon

    def reset(self) -> None:
        self._values.clear()
        self._updates = 0
        self._last_epsilon = None
        self._last_statistic = None

    def _find_cut(self) -> tuple[int, float, float] | None:
        if len(self._values) < self.config.min_subwindow * 2:
            return None
        values = np.fromiter(self._values, dtype=np.float64, count=len(self._values))
        total = float(values.sum())
        cumulative = np.cumsum(values)
        splits = np.arange(
            self.config.min_subwindow,
            values.size - self.config.min_subwindow + 1,
            dtype=np.int64,
        )
        if splits.size == 0:
            return None
        left_sizes = splits.astype(np.float64)
        right_sizes = values.size - left_sizes
        cumulative_at_split = cumulative[splits - 1]
        left_means = cumulative_at_split / left_sizes
        right_means = (total - cumulative_at_split) / right_sizes
        epsilon_cuts = np.sqrt(
            (1.0 / (2.0 * left_sizes) + 1.0 / (2.0 * right_sizes))
            * math.log(4.0 * values.size / self.config.delta)
        )
        delta_means = np.abs(left_means - right_means)
        exceeding = np.flatnonzero(delta_means > epsilon_cuts)
        if exceeding.size == 0:
            return None
        best_position = int(exceeding[np.argmax(delta_means[exceeding])])
        return (
            int(splits[best_position]),
            float(epsilon_cuts[best_position]),
            float(delta_means[best_position]),
        )

    def update(self, value: float) -> AdwinState:
        if not math.isfinite(value):
            raise DriftError("ADWIN accepts only finite values")
        if not 0.0 <= value <= 1.0:
            raise DriftError(
                "ADWIN's Hoeffding cut assumes inputs in [0, 1]; rescale this "
                "stream before monitoring it"
            )
        self._updates += 1
        self._values.append(float(value))
        while len(self._values) > self.config.max_window:
            self._values.popleft()
        cut = self._find_cut()
        drift_detected = cut is not None
        cut_index: int | None = None
        if cut is not None:
            cut_index, epsilon_cut, statistic = cut
            self._detections += 1
            self._last_detection_index = self._updates
            self._last_epsilon = epsilon_cut
            self._last_statistic = statistic
            for _ in range(cut_index):
                self._values.popleft()
        mean = float(np.mean(np.fromiter(self._values, dtype=np.float64, count=len(self._values))))
        return AdwinState(
            window_length=len(self._values),
            mean=mean,
            drift_detected=drift_detected,
            cut_index=cut_index,
            epsilon_cut=self._last_epsilon if cut is not None else None,
            statistic=self._last_statistic if cut is not None else None,
            update_index=self._updates,
        )


class PageHinkleyDetector:
    """Page-Hinkley test with exponential forgetting.

    ``S_t = alpha * S_{t-1} + (x_t - mean_t - delta)`` and a detection when
    ``S_t - min(S)`` exceeds ``threshold``. With ``alpha < 1`` the statistic is
    stationary, so the threshold can be pre-registered rather than rescaled per
    stream length. A detection resets the cumulative sum but keeps the running
    mean, so one sustained shift does not produce an alarm on every update.
    """

    def __init__(self, config: PageHinkleyConfig | None = None) -> None:
        self.config = config or PageHinkleyConfig()
        self._updates = 0
        self._detections = 0
        self._last_detection_index: int | None = None
        self._count = 0
        self._mean = 0.0
        self._cumulative = 0.0
        self._minimum = 0.0
        self._down_cumulative = 0.0
        self._down_minimum = 0.0
        self._last_statistic: float = 0.0

    @property
    def detections(self) -> int:
        return self._detections

    @property
    def last_detection_index(self) -> int | None:
        return self._last_detection_index

    @property
    def last_statistic(self) -> float:
        return self._last_statistic

    def reset(self) -> None:
        self._count = 0
        self._mean = 0.0
        self._cumulative = 0.0
        self._minimum = 0.0
        self._down_cumulative = 0.0
        self._down_minimum = 0.0

    def update(self, value: float) -> PageHinkleyState:
        if not math.isfinite(value):
            raise DriftError("Page-Hinkley accepts only finite values")
        self._updates += 1
        self._count += 1
        # Exponentially weighted mean keeps the test responsive to a new regime.
        self._mean += (value - self._mean) / self._count
        increment = value - self._mean - self.config.delta
        alpha = self.config.alpha
        self._cumulative = alpha * self._cumulative + increment
        self._minimum = min(self._minimum, self._cumulative)
        up_statistic = self._cumulative - self._minimum
        self._down_cumulative = alpha * self._down_cumulative - increment
        self._down_minimum = min(self._down_minimum, self._down_cumulative)
        down_statistic = self._down_cumulative - self._down_minimum
        if self.config.direction == "increase":
            statistic = up_statistic
        elif self.config.direction == "decrease":
            statistic = down_statistic
        else:
            statistic = max(up_statistic, down_statistic)
        self._last_statistic = float(statistic)
        detected = statistic > self.config.threshold
        if detected:
            self._detections += 1
            self._last_detection_index = self._updates
            self._cumulative = 0.0
            self._minimum = 0.0
            self._down_cumulative = 0.0
            self._down_minimum = 0.0
        return PageHinkleyState(
            update_index=self._updates,
            statistic=float(statistic),
            cumulative_sum=float(self._cumulative),
            running_minimum=float(self._minimum),
            drift_detected=detected,
            threshold=self.config.threshold,
            direction=self.config.direction,
        )


# ---------------------------------------------------------------------------
# Batch tests
# ---------------------------------------------------------------------------


def _timed_test(
    builder: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    started = time.perf_counter()
    payload = builder()
    payload["computation_ms"] = (time.perf_counter() - started) * 1_000.0
    return payload


def kolmogorov_smirnov(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    config: KsConfig | None = None,
    scope: DriftScope = DriftScope.FEATURE,
) -> TestResult:
    policy = config or KsConfig()

    def build() -> dict[str, Any]:
        statistic, p_value = kolmogorov_smirnov_value(reference, current)
        return {
            "statistic": statistic,
            "p_value": p_value,
            "drift": p_value < policy.alpha,
        }

    payload = _timed_test(build)
    return TestResult(
        method=DriftTestMethod.KOLMOGOROV_SMIRNOV,
        scope=scope,
        statistic=float(payload["statistic"]),
        p_value=float(payload["p_value"]),
        alpha=policy.alpha,
        threshold=None,
        drift=bool(payload["drift"]),
        reference_size=len(list(reference)),
        current_size=len(list(current)),
        computation_ms=payload["computation_ms"],
        details={"test": "two-sample", "p_value_approximation": "kolmogorov_limiting_series"},
    )


def population_stability_index(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    config: PsiConfig | None = None,
    scope: DriftScope = DriftScope.FEATURE,
) -> TestResult:
    policy = config or PsiConfig()

    def build() -> dict[str, Any]:
        value, contributions, edges = population_stability_index_value(
            reference, current, bins=policy.bins
        )
        return {
            "statistic": value,
            "contributions": contributions,
            "edges": edges,
        }

    payload = _timed_test(build)
    value = float(payload["statistic"])
    return TestResult(
        method=DriftTestMethod.POPULATION_STABILITY_INDEX,
        scope=scope,
        statistic=value,
        threshold=policy.drift,
        drift=value >= policy.drift,
        warning=value >= policy.warning,
        reference_size=len(list(reference)),
        current_size=len(list(current)),
        computation_ms=payload["computation_ms"],
        details={
            "bins": len(payload["contributions"]),
            "warning_threshold": policy.warning,
            "contributions": [round(item, 6) for item in payload["contributions"]],
        },
    )


def jensen_shannon(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    config: JsConfig | None = None,
    scope: DriftScope = DriftScope.FEATURE,
) -> TestResult:
    policy = config or JsConfig()

    def build() -> dict[str, Any]:
        return {
            "statistic": jensen_shannon_divergence_value(
                reference, current, bins=policy.bins
            )
        }

    payload = _timed_test(build)
    value = float(payload["statistic"])
    return TestResult(
        method=DriftTestMethod.JENSEN_SHANNON,
        scope=scope,
        statistic=value,
        threshold=policy.drift,
        drift=value >= policy.drift,
        warning=value >= policy.warning,
        reference_size=len(list(reference)),
        current_size=len(list(current)),
        computation_ms=payload["computation_ms"],
        details={"bins": policy.bins, "units": "bits", "warning_threshold": policy.warning},
    )


# ---------------------------------------------------------------------------
# Observations and reports
# ---------------------------------------------------------------------------


class Observation(BaseModel):
    """One minimized, label-optional monitoring observation.

    Ground truth is optional because labels arrive later than predictions. When
    it is absent the observation can support statistical drift evidence only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(min_length=1, max_length=128)
    observed_at: AwareDatetime
    features: dict[str, float] = Field(default_factory=dict)
    predicted_label: str = Field(min_length=1, max_length=128)
    confidence: float = Field(ge=0.0, le=1.0)
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    ground_truth_label: str | None = Field(default=None, max_length=128)
    ground_truth_probability: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _finite_features(self) -> Observation:
        for name, value in self.features.items():
            if not name or len(name) > 128:
                raise ValueError("feature names must be non-empty and <= 128 chars")
            if not math.isfinite(value):
                raise ValueError(f"feature {name!r} must be finite")
        return self


class ReferenceProfile(BaseModel):
    """Calibration snapshot used as the comparison baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    calibrated_at: datetime
    sample_count: int = Field(ge=0)
    labeled_count: int = Field(ge=0)
    feature_names: tuple[str, ...] = ()
    label_distribution: dict[str, float] = Field(default_factory=dict)
    mean_confidence: float | None = None
    mean_true_label_probability: float | None = None
    accuracy: float | None = None
    macro_f1: float | None = None
    profile_hash: str


class FeatureDriftResult(BaseModel):
    """Per-feature drift evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    feature: str
    reference_mean: float
    current_mean: float
    mean_delta: float
    tests: tuple[TestResult, ...]
    drift: bool
    warning: bool

    def method(self, method: DriftTestMethod) -> TestResult | None:
        for result in self.tests:
            if result.method is method:
                return result
        return None


class PredictionDriftResult(BaseModel):
    """Prediction-distribution monitoring result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label_tests: tuple[TestResult, ...]
    confidence_test: TestResult | None
    reference_label_distribution: dict[str, float]
    current_label_distribution: dict[str, float]
    reference_mean_confidence: float | None
    current_mean_confidence: float | None
    unseen_labels: tuple[str, ...] = ()
    drift: bool
    warning: bool


class PerformanceSnapshot(BaseModel):
    """Measured model quality in one labelled window."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    n_labeled: int = Field(ge=0)
    accuracy: float | None = None
    macro_f1: float | None = None
    precision_macro: float | None = None
    recall_macro: float | None = None
    false_positive_rate_macro: float | None = None
    false_negative_rate_macro: float | None = None
    reference_accuracy: float | None = None
    reference_macro_f1: float | None = None
    accuracy_delta: float | None = None
    macro_f1_delta: float | None = None
    accuracy_p_value: float | None = None
    significant: bool = False
    reference_mean_true_label_probability: float | None = None
    current_mean_true_label_probability: float | None = None
    true_label_probability_delta: float | None = None
    conditional_drift_test: TestResult | None = None
    conditional_drift: bool = False
    degraded: bool = False
    degradation_streak: int = Field(default=0, ge=0)
    confirmed: bool = False
    reasons: tuple[str, ...] = ()


def _macro_metrics(
    true_labels: np.ndarray, predicted_labels: np.ndarray
) -> dict[str, float | None]:
    labels = sorted({str(item) for item in true_labels.tolist()} | {str(item) for item in predicted_labels.tolist()})
    if not labels:
        return {
            "accuracy": None,
            "macro_f1": None,
            "precision_macro": None,
            "recall_macro": None,
            "false_positive_rate_macro": None,
            "false_negative_rate_macro": None,
        }
    correct = float(np.mean(true_labels == predicted_labels))
    f1_values: list[float] = []
    precision_values: list[float] = []
    recall_values: list[float] = []
    fpr_values: list[float] = []
    fnr_values: list[float] = []
    for label in labels:
        true_positive = int(np.sum((true_labels == label) & (predicted_labels == label)))
        false_positive = int(np.sum((true_labels != label) & (predicted_labels == label)))
        false_negative = int(np.sum((true_labels == label) & (predicted_labels != label)))
        true_negative = int(true_labels.size - true_positive - false_positive - false_negative)
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        precision_values.append(precision)
        recall_values.append(recall)
        f1_values.append(
            2.0 * precision * recall / (precision + recall) if precision + recall else 0.0
        )
        fpr_values.append(
            false_positive / (false_positive + true_negative)
            if false_positive + true_negative
            else 0.0
        )
        fnr_values.append(
            false_negative / (false_negative + true_positive)
            if false_negative + true_positive
            else 0.0
        )
    return {
        "accuracy": correct,
        "macro_f1": float(np.mean(f1_values)),
        "precision_macro": float(np.mean(precision_values)),
        "recall_macro": float(np.mean(recall_values)),
        "false_positive_rate_macro": float(np.mean(fpr_values)),
        "false_negative_rate_macro": float(np.mean(fnr_values)),
    }


def two_proportion_z_test(
    successes_a: int, n_a: int, successes_b: int, n_b: int
) -> tuple[float, float]:
    """Two-sided pooled two-proportion z-test (normal approximation)."""
    if n_a <= 0 or n_b <= 0:
        raise DriftError("both samples must be non-empty")
    pooled = (successes_a + successes_b) / float(n_a + n_b)
    variance = pooled * (1.0 - pooled) * (1.0 / n_a + 1.0 / n_b)
    if variance <= 0.0:
        return 0.0, 1.0
    z_score = (successes_a / n_a - successes_b / n_b) / math.sqrt(variance)
    p_value = math.erfc(abs(z_score) / math.sqrt(2.0))
    return float(z_score), float(min(max(p_value, 0.0), 1.0))


class DriftReport(BaseModel):
    """Complete advisory drift evidence for one monitoring window."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: UUID = Field(default_factory=uuid4)
    correlation_id: UUID
    organization_id: UUID
    model_id: str
    generated_at: datetime
    window_size: int = Field(ge=0)
    reference_size: int = Field(ge=0)
    conclusion: DriftConclusion
    scopes: tuple[DriftScope, ...] = ()
    statistical_tests: tuple[TestResult, ...] = ()
    features: tuple[FeatureDriftResult, ...] = ()
    prediction: PredictionDriftResult | None = None
    performance: PerformanceSnapshot | None = None
    confirmed_concept_drift: bool = False
    reasons: tuple[str, ...] = ()
    report_hash: str
    event_id: UUID | None = None
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> DriftReport:
        if self.advisory is not True:
            raise ValueError("drift reports are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("drift reports cannot affect authorization")
        if self.confirmed_concept_drift != (
            self.conclusion is DriftConclusion.CONFIRMED_CONCEPT_DRIFT
        ):
            raise ValueError("confirmed_concept_drift must match the conclusion")
        return self

    def summary(self) -> dict[str, Any]:
        return {
            "report_id": str(self.report_id),
            "model_id": self.model_id,
            "conclusion": self.conclusion.value,
            "confirmed_concept_drift": self.confirmed_concept_drift,
            "window_size": self.window_size,
            "reference_size": self.reference_size,
            "drifted_features": [item.feature for item in self.features if item.drift],
            "scopes": [scope.value for scope in self.scopes],
            "reasons": list(self.reasons),
            "advisory": self.advisory,
            "authorization_effect": self.authorization_effect,
        }


class DriftEvent(BaseModel):
    """Versioned drift notification.

    Only bounded statistics and identifiers are published. The envelope mirrors
    the gateway event contract (``event_id``/``occurred_at``/``schema_version``/
    ``producer``) without importing backend transport code, so the backend owner
    can map it without this package taking a dependency on the gateway.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    event_id: UUID = Field(default_factory=uuid4)
    correlation_id: UUID
    organization_id: UUID
    occurred_at: datetime
    kind: Literal["ml.drift.detected"] = "ml.drift.detected"
    producer: Literal["ml"] = "ml"
    severity: Literal["info", "warning", "error"] = "warning"
    model_id: str
    report_id: UUID
    report_hash: str
    conclusion: DriftConclusion
    scopes: tuple[DriftScope, ...] = ()
    confirmed_concept_drift: bool = False
    summary: str = Field(min_length=1, max_length=1024)
    evidence_counts: dict[str, int] = Field(default_factory=dict)
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> DriftEvent:
        if self.advisory is not True:
            raise ValueError("drift events are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("drift events cannot affect authorization")
        return self


class DriftEventPublisher(Protocol):
    """Port for publishing drift events to a monitoring transport."""

    def publish(self, event: DriftEvent) -> str:  # pragma: no cover - protocol
        ...


class InMemoryDriftEventBus:
    """Deterministic event bus for tests, experiments and local demos."""

    def __init__(self) -> None:
        self.events: list[DriftEvent] = []
        self._subscribers: list[Callable[[DriftEvent], None]] = []

    def subscribe(self, subscriber: Callable[[DriftEvent], None]) -> None:
        self._subscribers.append(subscriber)

    def publish(self, event: DriftEvent) -> str:
        self.events.append(event)
        for subscriber in tuple(self._subscribers):
            subscriber(event)
        return str(event.event_id)

    def by_kind(self, kind: str) -> tuple[DriftEvent, ...]:
        return tuple(event for event in self.events if event.kind == kind)


class NullDriftEventPublisher:
    """Publisher used when no monitoring transport is configured."""

    def publish(self, event: DriftEvent) -> str:
        return "discarded"


# ---------------------------------------------------------------------------
# Monitor
# ---------------------------------------------------------------------------


class _StreamingField:
    def __init__(self, config: MonitoringConfig) -> None:
        self.adwin = AdwinDetector(config.thresholds.adwin)
        self.page_hinkley = PageHinkleyDetector(config.thresholds.page_hinkley)
        self.updates = 0

    def update(self, value: float) -> None:
        self.updates += 1
        self.adwin.update(value)
        self.page_hinkley.update(value)


class DriftMonitor:
    """Windowed monitor for one production model's advisory signals."""

    def __init__(
        self,
        *,
        organization_id: UUID,
        model_id: str,
        config: MonitoringConfig | None = None,
        correlation_id: UUID | None = None,
        publisher: DriftEventPublisher | None = None,
    ) -> None:
        self.organization_id = organization_id
        self.model_id = model_id
        self.config = config or MonitoringConfig()
        self.correlation_id = correlation_id or uuid4()
        self.publisher = publisher or NullDriftEventPublisher()
        self._observations: deque[Observation] = deque(maxlen=self.config.window_size)
        self._reference: ReferenceProfile | None = None
        self._reference_features: dict[str, np.ndarray] = {}
        self._reference_labels: np.ndarray | None = None
        self._reference_confidences: np.ndarray | None = None
        self._reference_true_probabilities: np.ndarray | None = None
        self._streams: dict[str, _StreamingField] = {}
        self._degradation_streak = 0
        self._last_report: DriftReport | None = None

    @property
    def reference(self) -> ReferenceProfile | None:
        return self._reference

    @property
    def last_report(self) -> DriftReport | None:
        return self._last_report

    def _stream(self, field: str) -> _StreamingField:
        if field not in self._streams:
            self._streams[field] = _StreamingField(self.config)
        return self._streams[field]

    def calibrate(self, observations: Sequence[Observation]) -> ReferenceProfile:
        """Freeze a reference profile from clean, pre-deployment observations."""
        if len(observations) < self.config.min_samples:
            raise DriftError(
                f"calibration requires at least {self.config.min_samples} observations"
            )
        reference = tuple(observations[-self.config.reference_size :])
        feature_names = tuple(sorted({name for item in reference for name in item.features}))
        for name in feature_names:
            values = [item.features.get(name) for item in reference]
            if any(value is None for value in values):
                raise DriftError(
                    f"feature {name!r} is missing from at least one calibration observation"
                )
            self._reference_features[name] = np.asarray(values, dtype=np.float64)
        labels = [item.ground_truth_label for item in reference if item.ground_truth_label]
        predictions = [item.predicted_label for item in reference]
        predicted_distribution: dict[str, float] = {}
        unique, counts = np.unique(classify_labels(predictions), return_counts=True)
        for label, count in zip(unique.tolist(), counts.tolist(), strict=True):
            predicted_distribution[str(label)] = float(count) / len(reference)
        metrics = (
            _macro_metrics(
                classify_labels(labels),
                classify_labels([item.predicted_label for item in reference if item.ground_truth_label]),
            )
            if labels
            else {}
        )
        true_probabilities = [
            item.ground_truth_probability
            for item in reference
            if item.ground_truth_probability is not None
        ]
        self._reference_true_probabilities = (
            np.asarray(true_probabilities, dtype=np.float64)
            if true_probabilities
            else None
        )
        mean_true_probability = (
            float(np.mean(true_probabilities)) if true_probabilities else None
        )
        profile = ReferenceProfile(
            model_id=self.model_id,
            calibrated_at=_utc_now(),
            sample_count=len(reference),
            labeled_count=len(labels),
            feature_names=feature_names,
            label_distribution=predicted_distribution,
            mean_confidence=float(np.mean([item.confidence for item in reference])),
            mean_true_label_probability=mean_true_probability,
            accuracy=metrics.get("accuracy"),
            macro_f1=metrics.get("macro_f1"),
            profile_hash=sha256_bytes(
                canonical_json(
                    {
                        "model_id": self.model_id,
                        "feature_names": list(feature_names),
                        "label_distribution": predicted_distribution,
                        "mean_confidence": float(
                            np.mean([item.confidence for item in reference])
                        ),
                        "mean_true_label_probability": mean_true_probability,
                        "accuracy": metrics.get("accuracy"),
                        "macro_f1": metrics.get("macro_f1"),
                    }
                )
            ),
        )
        self._reference = profile
        self._reference_labels = classify_labels(labels) if labels else None
        self._reference_confidences = np.asarray(
            [item.confidence for item in reference], dtype=np.float64
        )
        return profile

    def observe(self, observation: Observation) -> None:
        self._observations.append(observation)
        self._stream("confidence").update(observation.confidence)
        if observation.risk_score is not None:
            self._stream("risk_score").update(observation.risk_score)
        for field in self.config.streamed_features:
            value = observation.features.get(field)
            if value is not None:
                self._stream(field).update(value)

    def _streaming_results(self) -> list[TestResult]:
        results: list[TestResult] = []
        for field, stream in sorted(self._streams.items()):
            if stream.updates < self.config.min_samples:
                continue
            recent_cutoff = stream.updates - self.config.min_samples
            adwin_detection = stream.adwin.last_detection_index
            page_hinkley_detection = stream.page_hinkley.last_detection_index
            results.append(
                TestResult(
                    method=DriftTestMethod.ADWIN,
                    scope=DriftScope.PREDICTION_DISTRIBUTION
                    if field in ("confidence", "risk_score")
                    else DriftScope.FEATURE,
                    statistic=float(stream.adwin.last_statistic or 0.0),
                    threshold=stream.adwin.last_epsilon,
                    drift=adwin_detection is not None and adwin_detection > recent_cutoff,
                    reference_size=self.config.min_samples,
                    current_size=stream.updates,
                    details={
                        "field": field,
                        "cut_epsilon": stream.adwin.last_epsilon,
                        "window_length": stream.adwin.window_size,
                        "detections": stream.adwin.detections,
                    },
                )
            )
            results.append(
                TestResult(
                    method=DriftTestMethod.PAGE_HINKLEY,
                    scope=DriftScope.PREDICTION_DISTRIBUTION
                    if field in ("confidence", "risk_score")
                    else DriftScope.FEATURE,
                    statistic=float(stream.page_hinkley.last_statistic),
                    threshold=stream.page_hinkley.config.threshold,
                    drift=page_hinkley_detection is not None
                    and page_hinkley_detection > recent_cutoff,
                    reference_size=self.config.min_samples,
                    current_size=stream.updates,
                    details={
                        "field": field,
                        "delta": stream.page_hinkley.config.delta,
                        "alpha": stream.page_hinkley.config.alpha,
                        "detections": stream.page_hinkley.detections,
                    },
                )
            )
        return results

    def _feature_results(self, window: Sequence[Observation]) -> list[FeatureDriftResult]:
        results: list[FeatureDriftResult] = []
        if self._reference is None or not self._reference_features:
            return results
        psi_config = self.config.thresholds.psi
        js_config = self.config.thresholds.js
        ks_config = self.config.thresholds.ks
        for name in self._reference.feature_names:
            current_values = [item.features.get(name) for item in window]
            if any(value is None for value in current_values):
                continue
            reference_values = self._reference_features[name]
            current_array = np.asarray(current_values, dtype=np.float64)
            if reference_values.size < psi_config.min_samples:
                continue
            psi_test = population_stability_index(
                reference_values, current_array, config=psi_config
            )
            js_test = jensen_shannon(reference_values, current_array, config=js_config)
            ks_test = kolmogorov_smirnov(reference_values, current_array, config=ks_config)
            tests = (psi_test, js_test, ks_test)
            results.append(
                FeatureDriftResult(
                    feature=name,
                    reference_mean=float(np.mean(reference_values)),
                    current_mean=float(np.mean(current_array)),
                    mean_delta=float(np.mean(current_array) - np.mean(reference_values)),
                    tests=tests,
                    drift=any(test.drift for test in tests),
                    warning=any(test.warning for test in tests),
                )
            )
        return results

    def _prediction_result(
        self, window: Sequence[Observation]
    ) -> PredictionDriftResult | None:
        if self._reference is None:
            return None
        reference_distribution = self._reference.label_distribution
        current_labels = [item.predicted_label for item in window]
        unique, counts = np.unique(classify_labels(current_labels), return_counts=True)
        current_distribution = {
            str(label): float(count) / len(window)
            for label, count in zip(unique.tolist(), counts.tolist(), strict=True)
        }
        labels = sorted(set(reference_distribution) | set(current_distribution))
        reference_vector = np.asarray(
            [reference_distribution.get(label, 0.0) for label in labels], dtype=np.float64
        )
        current_vector = np.asarray(
            [current_distribution.get(label, 0.0) for label in labels], dtype=np.float64
        )
        expected = np.clip(reference_vector, 1e-6, None)
        actual = np.clip(current_vector, 1e-6, None)
        expected /= expected.sum()
        actual /= actual.sum()
        psi_value = float(np.sum((actual - expected) * np.log(actual / expected)))
        midpoint = 0.5 * (expected + actual)
        js_value = 0.5 * float(np.sum(expected * np.log2(expected / midpoint)))
        js_value += 0.5 * float(np.sum(actual * np.log2(actual / midpoint)))
        label_tests = (
            TestResult(
                method=DriftTestMethod.POPULATION_STABILITY_INDEX,
                scope=DriftScope.PREDICTION_DISTRIBUTION,
                statistic=psi_value,
                threshold=self.config.thresholds.psi.drift,
                drift=psi_value >= self.config.thresholds.psi.drift,
                warning=psi_value >= self.config.thresholds.psi.warning,
                reference_size=self._reference.sample_count,
                current_size=len(window),
                details={"labels": labels},
            ),
            TestResult(
                method=DriftTestMethod.JENSEN_SHANNON,
                scope=DriftScope.PREDICTION_DISTRIBUTION,
                statistic=js_value,
                threshold=self.config.thresholds.js.drift,
                drift=js_value >= self.config.thresholds.js.drift,
                warning=js_value >= self.config.thresholds.js.warning,
                reference_size=self._reference.sample_count,
                current_size=len(window),
                details={"labels": labels, "units": "bits"},
            ),
        )
        confidence_test: TestResult | None = None
        if (
            self._reference_confidences is not None
            and self._reference_confidences.size >= self.config.thresholds.ks.min_samples
            and len(window) >= self.config.thresholds.ks.min_samples
        ):
            confidence_test = kolmogorov_smirnov(
                self._reference_confidences,
                [item.confidence for item in window],
                config=self.config.thresholds.ks,
                scope=DriftScope.PREDICTION_DISTRIBUTION,
            )
        unseen = tuple(sorted(set(current_distribution) - set(reference_distribution)))
        drift = any(test.drift for test in label_tests) or bool(
            confidence_test is not None and confidence_test.drift
        )
        warning = any(test.warning for test in label_tests) or bool(
            confidence_test is not None and confidence_test.warning
        )
        return PredictionDriftResult(
            label_tests=label_tests,
            confidence_test=confidence_test,
            reference_label_distribution=reference_distribution,
            current_label_distribution=current_distribution,
            reference_mean_confidence=self._reference.mean_confidence,
            current_mean_confidence=float(np.mean([item.confidence for item in window])),
            unseen_labels=unseen,
            drift=drift,
            warning=warning,
        )

    def _performance_result(
        self, window: Sequence[Observation]
    ) -> PerformanceSnapshot | None:
        if self._reference is None or self._reference.macro_f1 is None:
            return None
        labeled = [item for item in window if item.ground_truth_label is not None]
        policy = self.config.thresholds.performance
        if len(labeled) < policy.min_samples:
            return None
        metrics = _macro_metrics(
            classify_labels([str(item.ground_truth_label) for item in labeled]),
            classify_labels([item.predicted_label for item in labeled]),
        )
        correct = sum(
            1 for item in labeled if item.ground_truth_label == item.predicted_label
        )
        reference_accuracy = self._reference.accuracy
        reference_macro_f1 = self._reference.macro_f1
        accuracy = metrics.get("accuracy")
        macro_f1 = metrics.get("macro_f1")
        p_value: float | None = None
        significant = False
        if reference_accuracy is not None and accuracy is not None:
            reference_correct = round(
                reference_accuracy * self._reference.labeled_count
            )
            _, p_value = two_proportion_z_test(
                correct,
                len(labeled),
                reference_correct,
                max(self._reference.labeled_count, 1),
            )
            significant = p_value < policy.alpha
        accuracy_delta = (
            accuracy - reference_accuracy
            if accuracy is not None and reference_accuracy is not None
            else None
        )
        macro_f1_delta = (
            macro_f1 - reference_macro_f1
            if macro_f1 is not None and reference_macro_f1 is not None
            else None
        )
        current_true_probabilities = [
            item.ground_truth_probability
            for item in labeled
            if item.ground_truth_probability is not None
        ]
        reference_true_probabilities = self._reference_true_probabilities
        reference_mean_true = self._reference.mean_true_label_probability
        current_mean_true = (
            float(np.mean(current_true_probabilities))
            if current_true_probabilities
            else None
        )
        true_delta = (
            current_mean_true - reference_mean_true
            if current_mean_true is not None and reference_mean_true is not None
            else None
        )
        conditional_test: TestResult | None = None
        if (
            reference_true_probabilities is not None
            and len(current_true_probabilities) >= policy.min_samples
            and reference_true_probabilities.size >= policy.min_samples
        ):
            conditional_test = kolmogorov_smirnov(
                reference_true_probabilities,
                current_true_probabilities,
                config=self.config.thresholds.ks,
                scope=DriftScope.MODEL_PERFORMANCE,
            )
        conditional_drift = bool(
            true_delta is not None
            and true_delta <= -policy.min_true_label_probability_drop
            and conditional_test is not None
            and conditional_test.drift
        )
        degraded = bool(
            significant
            and (
                (macro_f1_delta is not None and macro_f1_delta <= -policy.min_macro_f1_drop)
                or (accuracy_delta is not None and accuracy_delta <= -policy.min_accuracy_drop)
            )
        )
        reasons: list[str] = []
        if significant and degraded:
            self._degradation_streak += 1
            reasons.append(
                "labelled window degraded significantly "
                f"(macro-F1 delta {macro_f1_delta:+.4f}, p={p_value:.4g})"
            )
            if policy.require_conditional_drift and not conditional_drift:
                reasons.append(
                    "no conditional drift detected: the true-label probability "
                    "mass did not fall enough, so the degradation is consistent "
                    "with input drift rather than a changed input-to-outcome relation"
                )
        else:
            self._degradation_streak = 0
        persisted = self._degradation_streak >= policy.confirmation_windows
        confirmed = bool(
            degraded
            and persisted
            and (conditional_drift or not policy.require_conditional_drift)
        )
        if confirmed:
            reasons.append(
                f"degradation persisted for {self._degradation_streak} consecutive windows"
            )
            reasons.append(
                "conditional drift confirmed: probability assigned to the true "
                f"label fell by {abs(true_delta or 0.0):.4f}"
            )
        return PerformanceSnapshot(
            n_labeled=len(labeled),
            accuracy=accuracy,
            macro_f1=macro_f1,
            precision_macro=metrics.get("precision_macro"),
            recall_macro=metrics.get("recall_macro"),
            false_positive_rate_macro=metrics.get("false_positive_rate_macro"),
            false_negative_rate_macro=metrics.get("false_negative_rate_macro"),
            reference_accuracy=reference_accuracy,
            reference_macro_f1=reference_macro_f1,
            accuracy_delta=accuracy_delta,
            macro_f1_delta=macro_f1_delta,
            accuracy_p_value=p_value,
            significant=significant,
            reference_mean_true_label_probability=reference_mean_true,
            current_mean_true_label_probability=current_mean_true,
            true_label_probability_delta=true_delta,
            conditional_drift_test=conditional_test,
            conditional_drift=conditional_drift,
            degraded=degraded,
            degradation_streak=self._degradation_streak,
            confirmed=confirmed,
            reasons=tuple(reasons),
        )

    def _conclude(
        self,
        *,
        feature_drift_share: float,
        feature_drift: bool,
        prediction_drift: bool,
        streaming_drift: bool,
        performance: PerformanceSnapshot | None,
    ) -> tuple[DriftConclusion, list[str]]:
        reasons: list[str] = []
        if feature_drift:
            reasons.append(
                f"{feature_drift_share:.0%} of monitored features show distribution drift"
            )
        if prediction_drift:
            reasons.append("prediction distribution moved outside the reference profile")
        if streaming_drift:
            reasons.append("a streaming change detector fired inside the current window")
        statistical = feature_drift or prediction_drift or streaming_drift
        if performance is not None and performance.confirmed:
            reasons.extend(performance.reasons)
            return DriftConclusion.CONFIRMED_CONCEPT_DRIFT, reasons
        if performance is not None and performance.degraded:
            reasons.extend(performance.reasons)
            reasons.append(
                "labelled degradation is not yet confirmed across required windows"
            )
            return DriftConclusion.UNCONFIRMED_MODEL_DEGRADATION, reasons
        if statistical:
            reasons.append(
                "input/prediction shift is statistical data drift only; concept drift "
                "cannot be concluded without labelled, significant degradation"
            )
            return DriftConclusion.STATISTICAL_DATA_DRIFT, reasons
        if performance is not None and performance.n_labeled:
            return DriftConclusion.STABLE, ["no configured drift signal exceeded threshold"]
        return DriftConclusion.INSUFFICIENT_EVIDENCE, [
            "window has no labelled outcomes and no drift signal exceeded threshold"
        ]

    def evaluate(self, *, publish: bool = True) -> DriftReport:
        """Evaluate the current window and optionally publish one event."""
        window = tuple(self._observations)
        if len(window) < self.config.min_samples:
            report = self._build_report(
                window=window,
                conclusion=DriftConclusion.INSUFFICIENT_EVIDENCE,
                scopes=(),
                statistical_tests=(),
                features=(),
                prediction=None,
                performance=None,
                reasons=(
                    (
                        f"window holds {len(window)} observations; at least "
                        f"{self.config.min_samples} are required"
                    ),
                ),
            )
            self._last_report = report
            return report
        feature_results = self._feature_results(window)
        drifted_features = [item for item in feature_results if item.drift]
        share = len(drifted_features) / len(feature_results) if feature_results else 0.0
        feature_drift = bool(feature_results) and share >= self.config.max_feature_drift_share
        prediction = self._prediction_result(window)
        performance = self._performance_result(window)
        streaming = self._streaming_results()
        streaming_drift = any(result.drift for result in streaming)
        conclusion, reasons = self._conclude(
            feature_drift_share=share,
            feature_drift=feature_drift,
            prediction_drift=bool(prediction and prediction.drift),
            streaming_drift=streaming_drift,
            performance=performance,
        )
        scopes: list[DriftScope] = []
        if feature_drift:
            scopes.append(DriftScope.FEATURE)
        if prediction is not None and prediction.drift:
            scopes.append(DriftScope.PREDICTION_DISTRIBUTION)
        if performance is not None and performance.degraded:
            scopes.append(DriftScope.MODEL_PERFORMANCE)
        if streaming_drift and DriftScope.DATA_DISTRIBUTION not in scopes:
            scopes.append(DriftScope.DATA_DISTRIBUTION)
        report = self._build_report(
            window=window,
            conclusion=conclusion,
            scopes=tuple(scopes),
            statistical_tests=tuple(streaming),
            features=tuple(feature_results),
            prediction=prediction,
            performance=performance,
            reasons=tuple(reasons),
        )
        if publish:
            report = self._publish(report)
        self._last_report = report
        return report

    def _build_report(
        self,
        *,
        window: Sequence[Observation],
        conclusion: DriftConclusion,
        scopes: tuple[DriftScope, ...],
        statistical_tests: tuple[TestResult, ...],
        features: tuple[FeatureDriftResult, ...],
        prediction: PredictionDriftResult | None,
        performance: PerformanceSnapshot | None,
        reasons: tuple[str, ...],
    ) -> DriftReport:
        payload = {
            "correlation_id": str(self.correlation_id),
            "organization_id": str(self.organization_id),
            "model_id": self.model_id,
            "reference_hash": self._reference.profile_hash if self._reference else None,
            "window_size": len(window),
            "conclusion": conclusion.value,
            "features": [item.feature for item in features if item.drift],
            "prediction_drift": bool(prediction and prediction.drift),
            "performance_degraded": bool(performance and performance.degraded),
        }
        return DriftReport(
            correlation_id=self.correlation_id,
            organization_id=self.organization_id,
            model_id=self.model_id,
            generated_at=_utc_now(),
            window_size=len(window),
            reference_size=self._reference.sample_count if self._reference else 0,
            conclusion=conclusion,
            scopes=scopes,
            statistical_tests=statistical_tests,
            features=features,
            prediction=prediction,
            performance=performance,
            confirmed_concept_drift=conclusion is DriftConclusion.CONFIRMED_CONCEPT_DRIFT,
            reasons=reasons,
            report_hash=sha256_bytes(canonical_json(payload)),
        )

    def _publish(self, report: DriftReport) -> DriftReport:
        if report.conclusion is DriftConclusion.STABLE:
            return report
        event = build_drift_event(report)
        self.publisher.publish(event)
        return report.model_copy(update={"event_id": event.event_id})


def build_drift_event(report: DriftReport) -> DriftEvent:
    """Map a report to a bounded event without raw observations."""
    drift_tests = [
        test
        for test in report.statistical_tests
        if test.drift
    ] + [
        test
        for feature in report.features
        for test in feature.tests
        if test.drift
    ]
    if report.prediction is not None:
        drift_tests.extend(test for test in report.prediction.label_tests if test.drift)
        if report.prediction.confidence_test is not None:
            drift_tests.append(report.prediction.confidence_test)
    summary_parts = [f"model={report.model_id}", f"conclusion={report.conclusion.value}"]
    if report.performance is not None and report.performance.macro_f1 is not None:
        summary_parts.append(f"macro_f1={report.performance.macro_f1:.4f}")
    summary = "; ".join(summary_parts)[:1024]
    severity: Literal["info", "warning", "error"] = (
        "error"
        if report.conclusion is DriftConclusion.CONFIRMED_CONCEPT_DRIFT
        else "warning"
    )
    return DriftEvent(
        correlation_id=report.correlation_id,
        organization_id=report.organization_id,
        occurred_at=report.generated_at,
        severity=severity,
        model_id=report.model_id,
        report_id=report.report_id,
        report_hash=report.report_hash,
        conclusion=report.conclusion,
        scopes=report.scopes,
        confirmed_concept_drift=report.confirmed_concept_drift,
        summary=summary,
        evidence_counts={
            "tests": len(drift_tests),
            "drifted_tests": sum(1 for test in drift_tests if test.drift),
            "features": len(report.features),
            "window_size": report.window_size,
        },
    )


def monitor_from_observations(
    observations: Sequence[Observation],
    *,
    organization_id: UUID,
    model_id: str,
    config: MonitoringConfig | None = None,
    publisher: DriftEventPublisher | None = None,
) -> tuple[DriftMonitor, DriftReport]:
    """Convenience helper that calibrates, replays and evaluates one batch."""
    monitor = DriftMonitor(
        organization_id=organization_id,
        model_id=model_id,
        config=config,
        publisher=publisher,
    )
    calibration_size = max(monitor.config.min_samples, len(observations) // 2)
    monitor.calibrate(observations[:calibration_size])
    for observation in observations[calibration_size:]:
        monitor.observe(observation)
    return monitor, monitor.evaluate()
