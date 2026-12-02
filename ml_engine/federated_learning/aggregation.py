"""Federated aggregation, update validation and checkpoint management.

This module is deliberately independent of any federated-learning framework. It
implements the mathematical core that a simulation or a real deployment needs:

* a numpy parameter container (:class:`FederatedWeights`);
* a signed client-update envelope (:class:`ModelUpdate`);
* structural and numerical validation of untrusted client updates
  (:func:`validate_update`);
* sample-weighted federated averaging (:class:`FedAvgAggregator`);
* hash-addressed, atomic round checkpoints (:class:`CheckpointStore`).

Everything here treats a client update as untrusted input. Validation rejects
malformed, stale, non-finite or implausibly large updates before they can reach
the aggregate. Validation is an *integrity* control, not a privacy control: it
does not make an update safe to disclose and it cannot detect a well-formed
adversarial update. See ``docs/federated_learning.md``.

Federated averaging provides no privacy guarantee. It only avoids sending raw
records to the server; model updates still depend on those records.
"""
from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.training.schema import canonical_json, sha256_bytes

AGGREGATION_SCHEMA_VERSION = "1.0.0"
FLOAT32_BYTES = 4


class AggregationError(ValueError):
    """An aggregation or checkpoint operation is not well defined."""


# ---------------------------------------------------------------------------
# Parameter container
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FederatedWeights:
    """Multinomial-logistic parameters shared between server and clients.

    ``coefficients`` has shape ``(n_labels, n_features)`` and ``intercepts``
    has shape ``(n_labels,)``. Feature scaling is intentionally fixed to the
    identity in the federated study so that every client and the centralized
    baseline optimise the identical objective on identical inputs; federated
    feature statistics would otherwise add a second communication phase.
    """

    coefficients: np.ndarray
    intercepts: np.ndarray

    def __post_init__(self) -> None:
        coefficients = np.asarray(self.coefficients, dtype=np.float64)
        intercepts = np.asarray(self.intercepts, dtype=np.float64)
        if coefficients.ndim != 2 or intercepts.ndim != 1:
            raise AggregationError("weights must be a matrix and a vector")
        if coefficients.shape[0] != intercepts.shape[0]:
            raise AggregationError("one intercept is required per label")
        if coefficients.size == 0 or intercepts.size < 2:
            raise AggregationError("weights need at least two labels")
        object.__setattr__(self, "coefficients", coefficients)
        object.__setattr__(self, "intercepts", intercepts)

    @property
    def n_labels(self) -> int:
        return int(self.coefficients.shape[0])

    @property
    def n_features(self) -> int:
        return int(self.coefficients.shape[1])

    @property
    def n_parameters(self) -> int:
        return int(self.coefficients.size + self.intercepts.size)

    @property
    def payload_bytes(self) -> int:
        """Size of one float32 serialization of the parameters."""
        return self.n_parameters * FLOAT32_BYTES

    @classmethod
    def zeros(cls, n_labels: int, n_features: int) -> FederatedWeights:
        if n_labels < 2 or n_features < 1:
            raise AggregationError("weights need at least two labels and one feature")
        return cls(
            coefficients=np.zeros((n_labels, n_features), dtype=np.float64),
            intercepts=np.zeros(n_labels, dtype=np.float64),
        )

    def copy(self) -> FederatedWeights:
        return FederatedWeights(self.coefficients.copy(), self.intercepts.copy())

    def is_finite(self) -> bool:
        return bool(
            np.all(np.isfinite(self.coefficients))
            and np.all(np.isfinite(self.intercepts))
        )

    def l2_norm(self) -> float:
        return float(
            math.sqrt(float(np.sum(self.coefficients**2) + np.sum(self.intercepts**2)))
        )

    def max_abs(self) -> float:
        return float(
            max(
                float(np.max(np.abs(self.coefficients))),
                float(np.max(np.abs(self.intercepts))),
            )
        )

    def digest(self) -> str:
        """Content hash over the exact parameters."""
        return sha256_bytes(
            canonical_json(
                {
                    "coefficients": self.coefficients.tolist(),
                    "intercepts": self.intercepts.tolist(),
                }
            )
        )


# ---------------------------------------------------------------------------
# Client update envelope
# ---------------------------------------------------------------------------


class ModelUpdate(BaseModel):
    """One client's contribution to a round.

    The envelope carries the schema the client trained against, the number of
    local records, the parameters and a content hash. The hash is recomputed by
    the receiver, so a truncated or edited payload is rejected before
    aggregation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    client_id: str = Field(min_length=1, max_length=128)
    round_index: int = Field(ge=0)
    n_samples: int = Field(ge=0)
    local_epochs: int = Field(ge=1, le=1_000)
    label_space: tuple[str, ...] = Field(min_length=2)
    feature_names: tuple[str, ...] = Field(min_length=1)
    coefficients: tuple[tuple[float, ...], ...]
    intercepts: tuple[float, ...]
    weights_hash: str = Field(min_length=1)
    trained_ms: float = Field(default=0.0, ge=0.0)

    def weights(self) -> FederatedWeights:
        return FederatedWeights(
            np.asarray(self.coefficients, dtype=np.float64),
            np.asarray(self.intercepts, dtype=np.float64),
        )

    def compute_hash(self) -> str:
        return sha256_bytes(
            canonical_json(
                {
                    "schema_version": self.schema_version,
                    "client_id": self.client_id,
                    "round_index": self.round_index,
                    "n_samples": self.n_samples,
                    "local_epochs": self.local_epochs,
                    "label_space": list(self.label_space),
                    "feature_names": list(self.feature_names),
                    "coefficients": [list(row) for row in self.coefficients],
                    "intercepts": list(self.intercepts),
                }
            )
        )

    def with_hash(self) -> ModelUpdate:
        return self.model_copy(update={"weights_hash": self.compute_hash()})


def build_update(
    *,
    client_id: str,
    round_index: int,
    n_samples: int,
    local_epochs: int,
    label_space: Sequence[str],
    feature_names: Sequence[str],
    weights: FederatedWeights,
    trained_ms: float = 0.0,
) -> ModelUpdate:
    """Construct a hash-bound update from a trained parameter set."""
    return ModelUpdate(
        client_id=client_id,
        round_index=round_index,
        n_samples=n_samples,
        local_epochs=local_epochs,
        label_space=tuple(label_space),
        feature_names=tuple(feature_names),
        coefficients=tuple(
            tuple(float(value) for value in row) for row in weights.coefficients
        ),
        intercepts=tuple(float(value) for value in weights.intercepts),
        weights_hash="pending",
        trained_ms=trained_ms,
    ).with_hash()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UpdateExpectation:
    """What the server expects a round's updates to look like."""

    round_index: int
    label_space: tuple[str, ...]
    feature_names: tuple[str, ...]


class UpdateValidationPolicy(BaseModel):
    """Pre-registered integrity bounds for untrusted client updates.

    The bounds are numerical plausibility limits, not a defence against a
    targeted poisoning attack. They reject obvious corruption, schema drift and
    wildly out-of-scale parameters.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_samples: int = Field(default=1, ge=1)
    max_abs_weight: float = Field(default=25.0, gt=0.0)
    max_l2_norm: float = Field(default=250.0, gt=0.0)
    max_abs_intercept: float = Field(default=25.0, gt=0.0)
    require_finite: Literal[True] = True


class ValidationIssue(BaseModel):
    """One reason an update was not accepted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=64)
    detail: str = Field(min_length=1, max_length=512)


class UpdateDecision(BaseModel):
    """Validation outcome recorded in the round audit trail."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    client_id: str
    accepted: bool
    issues: tuple[ValidationIssue, ...] = ()
    n_samples: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _consistent_acceptance(self) -> UpdateDecision:
        if self.accepted != (len(self.issues) == 0):
            raise ValueError(
                "accepted must be true exactly when no validation issues are present"
            )
        return self

    def codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues)


def validate_update(
    update: ModelUpdate,
    *,
    expectation: UpdateExpectation,
    policy: UpdateValidationPolicy | None = None,
    reference: FederatedWeights | None = None,
) -> UpdateDecision:
    """Check integrity, schema and scale of one untrusted update.

    Validation is ordered from cheapest and most fundamental to most
    interpretive so the recorded reason is the first real defect.
    """
    active = policy or UpdateValidationPolicy()
    issues: list[ValidationIssue] = []

    if update.weights_hash != update.compute_hash():
        issues.append(
            ValidationIssue(
                code="hash_mismatch",
                detail="update content does not match its declared weights_hash",
            )
        )
    if update.round_index != expectation.round_index:
        issues.append(
            ValidationIssue(
                code="stale_round",
                detail=(
                    f"update is for round {update.round_index}, "
                    f"expected {expectation.round_index}"
                ),
            )
        )
    if update.label_space != expectation.label_space:
        issues.append(
            ValidationIssue(
                code="schema_mismatch",
                detail="label space differs from the global label space",
            )
        )
    if update.feature_names != expectation.feature_names:
        issues.append(
            ValidationIssue(
                code="schema_mismatch",
                detail="feature names differ from the global feature schema",
            )
        )

    coefficients = np.asarray(update.coefficients, dtype=np.float64)
    intercepts = np.asarray(update.intercepts, dtype=np.float64)
    expected_shape = (
        (len(expectation.label_space), len(expectation.feature_names))
        if reference is None
        else (reference.n_labels, reference.n_features)
    )
    shape_ok = coefficients.ndim == 2 and coefficients.shape == expected_shape
    if not shape_ok:
        issues.append(
            ValidationIssue(
                code="shape_mismatch",
                detail=f"coefficient shape {coefficients.shape} != {expected_shape}",
            )
        )
    elif intercepts.ndim != 1 or intercepts.shape[0] != expected_shape[0]:
        issues.append(
            ValidationIssue(
                code="shape_mismatch",
                detail="intercept vector does not match the label count",
            )
        )
        shape_ok = False

    if active.require_finite and shape_ok and not (
        np.all(np.isfinite(coefficients)) and np.all(np.isfinite(intercepts))
    ):
        issues.append(
            ValidationIssue(
                code="non_finite",
                detail="update contains NaN or infinite parameters",
            )
        )
        shape_ok = False

    if update.n_samples < active.min_samples:
        issues.append(
            ValidationIssue(
                code="insufficient_samples",
                detail=(
                    f"client reports {update.n_samples} samples; "
                    f"policy requires {active.min_samples}"
                ),
            )
        )

    if shape_ok:
        max_weight = float(max(np.max(np.abs(coefficients)), np.max(np.abs(intercepts))))
        l2_norm = float(
            math.sqrt(float(np.sum(coefficients**2) + np.sum(intercepts**2)))
        )
        if max_weight > active.max_abs_weight:
            issues.append(
                ValidationIssue(
                    code="weight_norm_exceeded",
                    detail=(
                        f"max |parameter| {max_weight:.4f} exceeds "
                        f"{active.max_abs_weight}"
                    ),
                )
            )
        if l2_norm > active.max_l2_norm:
            issues.append(
                ValidationIssue(
                    code="l2_norm_exceeded",
                    detail=f"L2 norm {l2_norm:.4f} exceeds {active.max_l2_norm}",
                )
            )
        if float(np.max(np.abs(intercepts))) > active.max_abs_intercept:
            issues.append(
                ValidationIssue(
                    code="intercept_exceeded",
                    detail=(
                        f"max |intercept| {float(np.max(np.abs(intercepts))):.4f} "
                        f"exceeds {active.max_abs_intercept}"
                    ),
                )
            )

    return UpdateDecision(
        client_id=update.client_id,
        accepted=not issues,
        issues=tuple(issues),
        n_samples=update.n_samples,
    )


# ---------------------------------------------------------------------------
# Federated averaging
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AggregationResult:
    """Aggregate plus the dispersion diagnostics of one round."""

    weights: FederatedWeights
    contributing_clients: tuple[str, ...]
    total_samples: int
    max_deviation: float
    mean_deviation: float

    @property
    def weights_hash(self) -> str:
        return self.weights.digest()


class FedAvgAggregator:
    """Sample-weighted federated averaging with post-checks.

    ``theta = sum(n_k * theta_k) / sum(n_k)`` over accepted clients, which is the
    FedAvg rule. A single client's update therefore cannot exceed its data
    share of the aggregate. Duplicate client ids are rejected: one client may
    contribute at most one update per round.
    """

    def __init__(self, policy: UpdateValidationPolicy | None = None) -> None:
        self.policy = policy or UpdateValidationPolicy()

    def aggregate(
        self,
        updates: Sequence[ModelUpdate],
        *,
        reference: FederatedWeights,
    ) -> AggregationResult:
        if not updates:
            raise AggregationError("federated averaging requires at least one update")
        seen: set[str] = set()
        for update in updates:
            if update.client_id in seen:
                raise AggregationError(
                    f"duplicate update from client {update.client_id!r}"
                )
            seen.add(update.client_id)
            if update.n_samples <= 0:
                raise AggregationError("every aggregate update needs samples")
            if not update.weights().is_finite():
                raise AggregationError(
                    f"non-finite update from client {update.client_id!r} reached "
                    "aggregation"
                )
            if update.weights().coefficients.shape != reference.coefficients.shape:
                raise AggregationError("update shape differs from the global model")

        total_samples = int(sum(update.n_samples for update in updates))
        if total_samples <= 0:
            raise AggregationError("aggregate sample count must be positive")
        coefficients = np.zeros_like(reference.coefficients)
        intercepts = np.zeros_like(reference.intercepts)
        for update in updates:
            share = update.n_samples / total_samples
            weights = update.weights()
            coefficients += share * weights.coefficients
            intercepts += share * weights.intercepts

        aggregate = FederatedWeights(coefficients, intercepts)
        if not aggregate.is_finite():
            raise AggregationError("aggregated parameters are not finite")
        deviations = [
            float(
                max(
                    np.max(np.abs(update.weights().coefficients - coefficients)),
                    np.max(np.abs(update.weights().intercepts - intercepts)),
                )
            )
            for update in updates
        ]
        return AggregationResult(
            weights=aggregate,
            contributing_clients=tuple(update.client_id for update in updates),
            total_samples=total_samples,
            max_deviation=float(max(deviations)),
            mean_deviation=float(np.mean(deviations)),
        )


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------


class Checkpoint(BaseModel):
    """A hash-addressed global model snapshot after one round."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = AGGREGATION_SCHEMA_VERSION
    model_id: str
    round_index: int = Field(ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    label_space: tuple[str, ...] = Field(min_length=2)
    feature_names: tuple[str, ...] = Field(min_length=1)
    coefficients: tuple[tuple[float, ...], ...]
    intercepts: tuple[float, ...]
    weights_hash: str
    parent_hash: str | None = None
    metrics: dict[str, float | None] = Field(default_factory=dict)
    contributing_clients: tuple[str, ...] = ()
    checkpoint_hash: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "model_id": self.model_id,
            "round_index": self.round_index,
            "label_space": list(self.label_space),
            "feature_names": list(self.feature_names),
            "coefficients": [list(row) for row in self.coefficients],
            "intercepts": list(self.intercepts),
            "weights_hash": self.weights_hash,
            "parent_hash": self.parent_hash,
            "metrics": {key: self.metrics[key] for key in sorted(self.metrics)},
            "contributing_clients": list(self.contributing_clients),
        }

    def compute_hash(self) -> str:
        return sha256_bytes(canonical_json(self.payload()))

    def with_hash(self) -> Checkpoint:
        return self.model_copy(update={"checkpoint_hash": self.compute_hash()})

    def weights(self) -> FederatedWeights:
        return FederatedWeights(
            np.asarray(self.coefficients, dtype=np.float64),
            np.asarray(self.intercepts, dtype=np.float64),
        )

    @model_validator(mode="after")
    def _consistent_hash(self) -> Checkpoint:
        if self.checkpoint_hash and self.checkpoint_hash != self.compute_hash():
            raise ValueError("checkpoint_hash does not match the checkpoint content")
        if self.weights_hash and self.weights_hash != self.weights().digest():
            raise ValueError("weights_hash does not match the stored parameters")
        return self


class CheckpointStore:
    """Local directory of atomic, immutable round checkpoints."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, checkpoint: Checkpoint) -> Path:
        short = checkpoint.compute_hash().split(":", 1)[-1][:8]
        return self.root / f"round-{checkpoint.round_index:04d}-{short}.json"

    def save(self, checkpoint: Checkpoint) -> Path:
        sealed = checkpoint.with_hash() if not checkpoint.checkpoint_hash else checkpoint
        target = self.path_for(sealed)
        temporary = target.with_suffix(".json.tmp")
        payload = sealed.model_dump(mode="json")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.replace(temporary, target)
        return target

    def load(self, path: str | Path) -> Checkpoint:
        return Checkpoint.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def verify(self, path: str | Path) -> Checkpoint:
        checkpoint = self.load(path)
        if checkpoint.checkpoint_hash != checkpoint.compute_hash():
            raise AggregationError(f"checkpoint {path} failed hash verification")
        return checkpoint

    def listing(self) -> list[Path]:
        return sorted(self.root.glob("round-*.json"))

    def latest(self) -> Checkpoint | None:
        paths = self.listing()
        if not paths:
            return None
        return self.load(paths[-1])

    def prune(self, keep_last: int) -> list[Path]:
        """Remove older checkpoints, keeping the newest ``keep_last``."""
        if keep_last < 1:
            raise AggregationError("keep_last must be at least 1")
        paths = self.listing()
        removed: list[Path] = []
        for path in paths[:-keep_last]:
            path.unlink()
            removed.append(path)
        return removed


__all__ = [
    "AGGREGATION_SCHEMA_VERSION",
    "FLOAT32_BYTES",
    "AggregationError",
    "AggregationResult",
    "Checkpoint",
    "CheckpointStore",
    "FedAvgAggregator",
    "FederatedWeights",
    "ModelUpdate",
    "UpdateDecision",
    "UpdateExpectation",
    "UpdateValidationPolicy",
    "ValidationIssue",
    "build_update",
    "validate_update",
]
