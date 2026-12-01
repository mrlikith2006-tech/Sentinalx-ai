"""Post-hoc temperature scaling for transformer logits.

Calibration is fit on the validation split only. The held-out test split is
never used to choose the temperature. With 12 validation records the estimate
is weak, and the artifact records that limitation explicitly.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.metrics import MetricsError


class CalibrationError(ValueError):
    """Calibration inputs are invalid."""


def softmax(logits: np.ndarray) -> np.ndarray:
    values = np.asarray(logits, dtype=np.float64)
    if values.ndim != 2:
        raise CalibrationError("logits must be a two-dimensional array")
    if not np.all(np.isfinite(values)):
        raise CalibrationError("logits must be finite")
    shifted = values - np.max(values, axis=1, keepdims=True)
    exponentials = np.exp(shifted)
    totals = exponentials.sum(axis=1, keepdims=True)
    return exponentials / totals


def _label_indices(labels: Sequence[str], classes: Sequence[str]) -> np.ndarray:
    mapping = {label: index for index, label in enumerate(classes)}
    try:
        return np.asarray([mapping[label] for label in labels], dtype=np.int64)
    except KeyError as exc:
        raise CalibrationError(f"label {exc.args[0]!r} is not in classes") from exc


def negative_log_likelihood(
    logits: np.ndarray, labels: Sequence[str], classes: Sequence[str]
) -> float:
    probabilities = softmax(logits)
    indices = _label_indices(labels, classes)
    if probabilities.shape[0] != len(indices):
        raise CalibrationError("logits and labels must have equal length")
    clipped = np.clip(probabilities[np.arange(len(indices)), indices], 1e-12, 1.0)
    return float(-np.mean(np.log(clipped)))


class TemperatureCalibration(BaseModel):
    """A single scalar temperature applied to multiclass logits."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: str = "temperature"
    temperature: float = Field(default=1.0, gt=0.0, le=1_000.0)
    status: str = "identity"
    n_samples: int = Field(default=0, ge=0)
    validation_log_loss_before: float | None = None
    validation_log_loss_after: float | None = None
    notes: tuple[str, ...] = ()

    def apply(self, logits: np.ndarray) -> np.ndarray:
        """Return calibrated probabilities for raw logits."""
        if not np.isfinite(self.temperature) or self.temperature <= 0:
            raise CalibrationError("temperature must be finite and positive")
        return softmax(np.asarray(logits, dtype=np.float64) / self.temperature)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TemperatureCalibration:
        return cls.model_validate(payload)


def _grid_temperature(objective: Callable[[float], float]) -> float:
    """Deterministic log-space grid search used when SciPy is unavailable."""
    best_temperature = 1.0
    best_loss = objective(0.0)
    for temperature in np.geomspace(0.05, 20.0, 400):
        loss = objective(float(np.log(temperature)))
        if loss < best_loss:
            best_loss = loss
            best_temperature = float(temperature)
    return best_temperature


def _fit_scalar(logits: np.ndarray, indices: np.ndarray) -> tuple[float, str]:
    def objective(log_temperature: float) -> float:
        temperature = float(np.exp(log_temperature))
        return negative_log_likelihood_scaled(logits, indices, temperature)

    try:
        from scipy.optimize import minimize_scalar

        result = minimize_scalar(
            objective,
            bounds=(float(np.log(0.05)), float(np.log(20.0))),
            method="bounded",
            options={"xatol": 1e-6, "maxiter": 200},
        )
        if result.success and np.isfinite(result.fun):
            return float(np.exp(result.x)), "scipy_bounded"
    except Exception:  # noqa: BLE001 - optional optimizer must fall back safely
        return _grid_temperature(objective), "grid_fallback"
    return _grid_temperature(objective), "grid_fallback"


def negative_log_likelihood_scaled(
    logits: np.ndarray, indices: np.ndarray, temperature: float
) -> float:
    probabilities = softmax(np.asarray(logits, dtype=np.float64) / temperature)
    clipped = np.clip(probabilities[np.arange(len(indices)), indices], 1e-12, 1.0)
    return float(-np.mean(np.log(clipped)))


def fit_temperature(
    logits: np.ndarray,
    labels: Sequence[str],
    classes: Sequence[str],
    *,
    minimum_samples: int = 2,
) -> TemperatureCalibration:
    """Fit one temperature on validation logits by minimizing NLL."""
    values = np.asarray(logits, dtype=np.float64)
    if values.ndim != 2:
        raise CalibrationError("logits must be two-dimensional")
    if values.shape[1] != len(classes):
        raise CalibrationError("logit columns must match the classes")
    if values.shape[0] != len(labels):
        raise CalibrationError("logits and labels must have equal length")
    indices = _label_indices(labels, classes)
    before = negative_log_likelihood(values, labels, classes)
    if len(indices) < minimum_samples or len(set(labels)) < 2:
        return TemperatureCalibration(
            temperature=1.0,
            status="insufficient_data",
            n_samples=len(indices),
            validation_log_loss_before=before,
            validation_log_loss_after=before,
            notes=(
                ("Fewer than two samples or fewer than two observed classes; "
                "identity calibration retained."),
            ),
        )

    temperature, method = _fit_scalar(values, indices)
    after = negative_log_likelihood_scaled(values, indices, temperature)
    if not np.isfinite(temperature) or temperature <= 0:
        return TemperatureCalibration(
            temperature=1.0,
            status="failed",
            n_samples=len(indices),
            validation_log_loss_before=before,
            validation_log_loss_after=before,
            notes=("Temperature optimization produced an invalid value.",),
        )
    if after > before + 1e-6:
        return TemperatureCalibration(
            temperature=1.0,
            status="identity",
            n_samples=len(indices),
            validation_log_loss_before=before,
            validation_log_loss_after=before,
            notes=(
                (f"{method} temperature {temperature:.6f} increased validation "
                "NLL; identity calibration retained."),
            ),
        )
    return TemperatureCalibration(
        temperature=temperature,
        status="fitted",
        n_samples=len(indices),
        validation_log_loss_before=before,
        validation_log_loss_after=after,
        notes=(f"Optimizer: {method}.",),
    )


def calibration_metrics(
    logits: np.ndarray,
    labels: Sequence[str],
    classes: Sequence[str],
    calibration: TemperatureCalibration,
) -> dict[str, Any]:
    """Return before/after NLL for a fitted calibration."""
    values = np.asarray(logits, dtype=np.float64)
    before = negative_log_likelihood(values, labels, classes)
    after = negative_log_likelihood(
        values / calibration.temperature, labels, classes
    )
    return {
        "temperature": calibration.temperature,
        "status": calibration.status,
        "n_samples": calibration.n_samples,
        "validation_log_loss_before": before,
        "validation_log_loss_after": after,
        "notes": list(calibration.notes),
    }


def _validate_probabilities(probabilities: np.ndarray) -> np.ndarray:
    values = np.asarray(probabilities, dtype=np.float64)
    if values.ndim != 2:
        raise MetricsError("probabilities must be two-dimensional")
    if not np.all(np.isfinite(values)):
        raise MetricsError("probabilities must be finite")
    if np.any(values < 0) or np.any(values > 1):
        raise MetricsError("probabilities must be in [0, 1]")
    if not np.allclose(values.sum(axis=1), 1.0, atol=1e-6):
        raise MetricsError("probability rows must sum to one")
    return values
