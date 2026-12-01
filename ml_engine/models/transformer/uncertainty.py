"""Uncertainty, confidence and out-of-distribution signals.

The signals are descriptive. A high anomaly score means the input is unlike
the validation distribution or the model is uncertain; it does not prove an
attack and cannot authorize or deny a protected action.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.calibration import softmax


class UncertaintyError(ValueError):
    """Uncertainty inputs are invalid."""


def _validate_probabilities(probabilities: np.ndarray) -> np.ndarray:
    values = np.asarray(probabilities, dtype=np.float64)
    if values.ndim != 2:
        raise UncertaintyError("probabilities must be two-dimensional")
    if not np.all(np.isfinite(values)):
        raise UncertaintyError("probabilities must be finite")
    if np.any(values < -1e-9) or np.any(values > 1 + 1e-9):
        raise UncertaintyError("probabilities must be in [0, 1]")
    if not np.allclose(values.sum(axis=1), 1.0, atol=1e-6):
        raise UncertaintyError("probability rows must sum to one")
    return np.clip(values, 0.0, 1.0)


def _entropy(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(probabilities, 1e-12, 1.0)
    return -np.sum(clipped * np.log(clipped), axis=1)


def _confidence_tier(top_probability: float, normalized_entropy: float) -> str:
    if top_probability >= 0.80 and normalized_entropy <= 0.35:
        return "high"
    if top_probability >= 0.50 and normalized_entropy <= 0.70:
        return "medium"
    return "low"


class UncertaintySignals(BaseModel):
    """Single-pass predictive uncertainty for one input."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    top_probability: float = Field(ge=0.0, le=1.0)
    margin: float = Field(ge=0.0, le=1.0)
    entropy: float = Field(ge=0.0)
    normalized_entropy: float = Field(ge=0.0, le=1.0)
    confidence_tier: str
    mc_samples: int = Field(default=0, ge=0)
    epistemic: float | None = Field(default=None, ge=0.0)
    aleatoric: float | None = Field(default=None, ge=0.0)
    top_probability_std: float | None = Field(default=None, ge=0.0)


def summarize_probabilities(probabilities: Sequence[float]) -> UncertaintySignals:
    """Compute entropy, margin and a heuristic confidence tier."""
    values = _validate_probabilities(np.asarray([probabilities], dtype=np.float64))[0]
    ordered = np.sort(values)[::-1]
    top = float(ordered[0])
    second = float(ordered[1]) if len(ordered) > 1 else 0.0
    entropy = float(_entropy(values[None, :])[0])
    maximum_entropy = float(np.log(len(values))) if len(values) > 1 else 1.0
    normalized = entropy / maximum_entropy if maximum_entropy else 0.0
    return UncertaintySignals(
        top_probability=top,
        margin=max(0.0, top - second),
        entropy=entropy,
        normalized_entropy=min(1.0, max(0.0, normalized)),
        confidence_tier=_confidence_tier(top, normalized),
    )


def mc_dropout_signals(
    sample_probabilities: Sequence[Sequence[float]],
) -> UncertaintySignals:
    """Combine multiple dropout-enabled passes into epistemic/aleatoric signals."""
    values = _validate_probabilities(np.asarray(sample_probabilities, dtype=np.float64))
    if values.ndim != 2:
        raise UncertaintyError("MC-dropout samples must be a 2D array")
    if len(values) < 2:
        return summarize_probabilities(values[0])
    mean_probabilities = values.mean(axis=0)
    mean_probabilities = mean_probabilities / mean_probabilities.sum()
    ordered = np.sort(mean_probabilities)[::-1]
    top = float(ordered[0])
    second = float(ordered[1]) if len(ordered) > 1 else 0.0
    entropy = float(_entropy(mean_probabilities[None, :])[0])
    maximum_entropy = float(np.log(len(mean_probabilities))) if len(mean_probabilities) > 1 else 1.0
    normalized = entropy / maximum_entropy if maximum_entropy else 0.0
    mean_entropy = float(_entropy(values).mean())
    epistemic = max(0.0, entropy - mean_entropy)
    return UncertaintySignals(
        top_probability=top,
        margin=max(0.0, top - second),
        entropy=entropy,
        normalized_entropy=min(1.0, max(0.0, normalized)),
        confidence_tier=_confidence_tier(top, normalized),
        mc_samples=len(values),
        epistemic=epistemic,
        aleatoric=mean_entropy,
        top_probability_std=float(values[:, int(np.argmax(mean_probabilities))].std()),
    )


class OODThresholds(BaseModel):
    """Empirical thresholds fit on validation logits only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: str = "energy+entropy+max_probability"
    quantile: float = Field(default=0.95, ge=0.5, lt=1.0)
    n_samples: int = Field(default=0, ge=0)
    temperature: float = Field(default=1.0, gt=0.0)
    max_probability_min: float | None = Field(default=None, ge=0.0, le=1.0)
    entropy_max: float | None = Field(default=None, ge=0.0)
    energy_max: float | None = None
    status: str = "insufficient_data"
    notes: tuple[str, ...] = ()

    def score(self, logits: Sequence[float]) -> dict[str, Any]:
        """Return per-input OOD signals and threshold flags."""
        values = np.asarray(logits, dtype=np.float64)
        if values.ndim != 1:
            raise UncertaintyError("single-input logits must be one-dimensional")
        probabilities = softmax(values[None, :] / self.temperature)[0]
        top_probability = float(np.max(probabilities))
        entropy = float(_entropy(probabilities[None, :])[0])
        energy = float(
            -self.temperature
            * _logsumexp(values / self.temperature)
        )
        flags = {
            "low_max_probability": (
                self.max_probability_min is not None
                and top_probability < self.max_probability_min
            ),
            "high_entropy": (
                self.entropy_max is not None and entropy > self.entropy_max
            ),
            "high_energy": self.energy_max is not None and energy > self.energy_max,
        }
        return {
            "max_probability": top_probability,
            "entropy": entropy,
            "energy": energy,
            "flags": flags,
            "is_out_of_distribution": any(flags.values()),
            "thresholds_available": self.status == "fitted",
        }

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> OODThresholds:
        return cls.model_validate(payload)


def _logsumexp(values: np.ndarray) -> float:
    maximum = float(np.max(values))
    return maximum + float(np.log(np.sum(np.exp(values - maximum))))


def fit_ood_thresholds(
    logits: np.ndarray,
    *,
    temperature: float = 1.0,
    quantile: float = 0.95,
    minimum_samples: int = 4,
) -> OODThresholds:
    """Fit empirical OOD cutoffs on validation logits.

    With 12 validation records a 95th-percentile cutoff is effectively the
    most extreme validation value. The artifact records this limitation.
    """
    values = np.asarray(logits, dtype=np.float64)
    if values.ndim != 2:
        raise UncertaintyError("logits must be two-dimensional")
    if not np.all(np.isfinite(values)):
        raise UncertaintyError("logits must be finite")
    if not 0.5 <= quantile < 1.0:
        raise UncertaintyError("quantile must be in [0.5, 1)")
    if len(values) < minimum_samples:
        return OODThresholds(
            quantile=quantile,
            n_samples=len(values),
            temperature=temperature,
            status="insufficient_data",
            notes=("Too few validation records for empirical OOD thresholds.",),
        )
    probabilities = softmax(values / temperature)
    max_probabilities = probabilities.max(axis=1)
    entropies = _entropy(probabilities)
    energies = np.asarray(
        [-temperature * _logsumexp(row / temperature) for row in values],
        dtype=np.float64,
    )
    return OODThresholds(
        quantile=quantile,
        n_samples=len(values),
        temperature=temperature,
        max_probability_min=float(np.quantile(max_probabilities, 1.0 - quantile)),
        entropy_max=float(np.quantile(entropies, quantile)),
        energy_max=float(np.quantile(energies, quantile)),
        status="fitted",
        notes=(
            ("Thresholds are empirical validation quantiles; they are not "
            "calibrated guarantees and assume the validation distribution is "
            "representative of normal inputs."),
        ),
    )


def anomaly_score(ood_signals: dict[str, Any], uncertainty: UncertaintySignals) -> float:
    """Combine OOD and uncertainty into a bounded review score in [0, 1]."""
    max_probability = float(ood_signals.get("max_probability", 1.0))
    entropy = float(ood_signals.get("entropy", 0.0))
    energy = float(ood_signals.get("energy", 0.0))
    entropy_component = min(1.0, entropy / 4.0)
    probability_component = min(1.0, max(0.0, 1.0 - max_probability))
    energy_component = 1.0 / (1.0 + np.exp(-(energy + 2.0)))
    flags = sum(1 for value in ood_signals.get("flags", {}).values() if value)
    flag_component = min(1.0, flags / 3.0)
    epistemic_component = min(1.0, (uncertainty.epistemic or 0.0) / 2.0)
    combined = max(
        probability_component,
        entropy_component,
        energy_component,
        flag_component,
        epistemic_component,
    )
    return float(min(1.0, max(0.0, combined)))
