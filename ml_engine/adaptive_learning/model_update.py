"""Controlled model adaptation lifecycle for SentinelAI X.

The lifecycle is deliberately sequential and fail-closed::

    Monitoring -> Drift Detection -> Candidate Training -> Independent
    Evaluation -> Human Approval -> Model Promotion -> Continuous Monitoring

Guarantees encoded in this module:

* Training is only reachable from a confirmed concept-drift report or an
  explicitly attributed human request; a statistical-shift report alone cannot
  start a cycle.
* Evaluation must use a different dataset from training with no shared group
  identifiers, so a candidate cannot be selected on its own training rows.
* Promotion requires an ``ApprovalDecision`` that binds the exact artifact
  hash and evaluation hash, comes from a different person than the requester,
  uses an allowed approval role, and has not expired.
* There is no "force" or "auto-approve" path. A missing gateway decision means
  the candidate stays a candidate.
* Nothing here grants, denies or changes a permission. Model promotion changes
  which advisory score producer is current; Devin's authorization engine stays
  authoritative and independent.

The approval gateway is a port. ``InMemoryApprovalQueue`` is a deterministic
reference adapter for tests and experiments; it is not a production approval
system and must be replaced by the security approval service.
"""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

import numpy as np
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ml_engine.adaptive_learning.drift_detector import DriftReport
from ml_engine.training.schema import canonical_json, sha256_bytes

LIFECYCLE_SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"
HISTORY_GENESIS = "sha256:" + "0" * 64


class LifecycleError(RuntimeError):
    """The requested lifecycle transition is not permitted."""

    def __init__(self, message: str, *, code: str = "lifecycle_invalid") -> None:
        super().__init__(message)
        self.code = code


class PromotionDenied(LifecycleError):
    """A promotion was refused; the candidate remains a candidate."""

    def __init__(self, message: str, *, code: str = "promotion_denied") -> None:
        super().__init__(message, code=code)


class HistoryIntegrityError(LifecycleError):
    """The append-only version history failed hash-chain verification."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


class UpdateTrigger(str, Enum):
    """Why an adaptation cycle was opened."""

    CONFIRMED_CONCEPT_DRIFT = "confirmed_concept_drift"
    SCHEDULED_RETRAIN = "scheduled_retrain"
    HUMAN_REQUEST = "human_request"


class LifecycleStage(str, Enum):
    """Current position in the controlled adaptation lifecycle."""

    MONITORING = "monitoring"
    DRIFT_DETECTED = "drift_detected"
    CANDIDATE_TRAINING = "candidate_training"
    INDEPENDENT_EVALUATION = "independent_evaluation"
    AWAITING_APPROVAL = "awaiting_approval"
    PROMOTED = "promoted"
    REJECTED = "rejected"
    FAILED = "failed"


class VersionStatus(str, Enum):
    """Persistent status of one model version."""

    CANDIDATE = "candidate"
    EVALUATED = "evaluated"
    AWAITING_APPROVAL = "awaiting_approval"
    CHAMPION = "champion"
    RETIRED = "retired"
    ROLLED_BACK = "rolled_back"
    REJECTED = "rejected"


# ---------------------------------------------------------------------------
# Approval contract (shared with adaptive_threshold)
# ---------------------------------------------------------------------------


class ApprovalTargetKind(str, Enum):
    """What an approval decision authorises."""

    MODEL_PROMOTION = "model_promotion"
    THRESHOLD_CHANGE = "threshold_change"
    ROLLBACK = "rollback"


class ApprovalDecisionKind(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalRole(str, Enum):
    """Roles allowed to approve a lifecycle change."""

    ML_OWNER = "ml_owner"
    SECURITY_REVIEWER = "security_reviewer"
    RELEASE_MANAGER = "release_manager"


class ApprovalRequest(BaseModel):
    """A pending human decision bound to one exact candidate revision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: UUID = Field(default_factory=uuid4)
    target_kind: ApprovalTargetKind
    target_id: str = Field(min_length=1, max_length=256)
    revision: str = Field(min_length=1, max_length=128)
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    evaluation_hash: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    requested_by: str = Field(min_length=1, max_length=128)
    requested_at: datetime = Field(default_factory=_utc_now)
    expires_at: datetime
    allowed_roles: tuple[ApprovalRole, ...] = (
        ApprovalRole.ML_OWNER,
        ApprovalRole.SECURITY_REVIEWER,
    )
    summary: str = Field(default="", max_length=2048)
    evidence: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _window(self) -> ApprovalRequest:
        if self.expires_at <= self.requested_at:
            raise ValueError("expires_at must be later than requested_at")
        if not self.allowed_roles:
            raise ValueError("an approval request needs at least one allowed role")
        return self


class ApprovalDecision(BaseModel):
    """One independent human decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: UUID = Field(default_factory=uuid4)
    request_id: UUID
    target_kind: ApprovalTargetKind
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    approver_id: str = Field(min_length=1, max_length=128)
    approver_role: ApprovalRole
    decision: ApprovalDecisionKind
    decided_at: datetime = Field(default_factory=_utc_now)
    rationale: str = Field(min_length=10, max_length=2048)


class ApprovalGateway(Protocol):
    """Port for submitting a request and reading its decision."""

    def submit(self, request: ApprovalRequest) -> ApprovalRequest:  # pragma: no cover
        ...

    def decision(self, request_id: UUID) -> ApprovalDecision | None:  # pragma: no cover
        ...


class DenyAllApprovalGateway:
    """Fail-closed default: no request is ever approved."""

    def __init__(self) -> None:
        self.requests: list[ApprovalRequest] = []

    def submit(self, request: ApprovalRequest) -> ApprovalRequest:
        self.requests.append(request)
        return request

    def decision(self, request_id: UUID) -> ApprovalDecision | None:
        return None


class InMemoryApprovalQueue:
    """Deterministic reference approval queue for tests and experiments.

    Production deployments must implement :class:`ApprovalGateway` against the
    security approval service. This adapter stores decisions in memory only and
    performs the same binding checks the controller repeats on promotion.
    """

    def __init__(self) -> None:
        self._requests: dict[UUID, ApprovalRequest] = {}
        self._decisions: dict[UUID, ApprovalDecision] = {}

    def submit(self, request: ApprovalRequest) -> ApprovalRequest:
        self._requests[request.request_id] = request
        return request

    def decision(self, request_id: UUID) -> ApprovalDecision | None:
        return self._decisions.get(request_id)

    def pending(self) -> tuple[ApprovalRequest, ...]:
        return tuple(
            request
            for request_id, request in self._requests.items()
            if request_id not in self._decisions
        )

    def record_decision(
        self,
        *,
        request_id: UUID,
        approver_id: str,
        approver_role: ApprovalRole,
        decision: ApprovalDecisionKind,
        rationale: str,
        decided_at: datetime | None = None,
    ) -> ApprovalDecision:
        request = self._requests.get(request_id)
        if request is None:
            raise PromotionDenied(
                f"unknown approval request {request_id}", code="approval_request_unknown"
            )
        if request_id in self._decisions:
            raise PromotionDenied(
                "an approval decision already exists for this request",
                code="approval_already_decided",
            )
        if approver_id == request.requested_by:
            raise PromotionDenied(
                "the requester cannot approve their own change", code="self_approval"
            )
        if approver_role not in request.allowed_roles:
            raise PromotionDenied(
                f"role {approver_role.value!r} may not approve this request",
                code="approval_role_not_allowed",
            )
        moment = decided_at or _utc_now()
        if moment > request.expires_at:
            raise PromotionDenied(
                "approval request has expired", code="approval_expired"
            )
        decision_value = ApprovalDecision(
            request_id=request_id,
            target_kind=request.target_kind,
            content_hash=request.content_hash,
            approver_id=approver_id,
            approver_role=approver_role,
            decision=decision,
            decided_at=moment,
            rationale=rationale,
        )
        self._decisions[request_id] = decision_value
        return decision_value


# ---------------------------------------------------------------------------
# Data contracts
# ---------------------------------------------------------------------------


class LabeledExample(BaseModel):
    """One minimized training or evaluation example."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(min_length=1, max_length=128)
    group_id: str = Field(min_length=1, max_length=128)
    observed_at: AwareDatetime
    features: dict[str, float]
    label: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _finite(self) -> LabeledExample:
        if not self.features:
            raise ValueError("an example needs at least one feature")
        for name, value in self.features.items():
            if not name or len(name) > 128:
                raise ValueError("feature names must be non-empty and <= 128 chars")
            if not math.isfinite(value):
                raise ValueError(f"feature {name!r} must be finite")
        return self


class DatasetPurpose(str, Enum):
    TRAINING = "training"
    EVALUATION = "evaluation"


class TrainingDataset(BaseModel):
    """Typed, fingerprintable dataset slice.

    ``purpose`` is not cosmetic: the controller refuses to train on an
    evaluation slice and refuses to evaluate on its own training slice.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    purpose: DatasetPurpose
    synthetic: bool = True
    examples: tuple[LabeledExample, ...] = ()
    notes: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def _consistent(self) -> TrainingDataset:
        if not self.examples:
            raise ValueError("a dataset slice cannot be empty")
        identifiers = [example.record_id for example in self.examples]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("record_id values must be unique inside a dataset slice")
        feature_names = {name for example in self.examples for name in example.features}
        for example in self.examples:
            if set(example.features) != feature_names:
                raise ValueError("every example in a slice must share the same features")
        if len({example.label for example in self.examples}) < 2:
            raise ValueError("a dataset slice needs at least two labels")
        return self

    @property
    def feature_names(self) -> tuple[str, ...]:
        return tuple(sorted(self.examples[0].features))

    @property
    def label_space(self) -> tuple[str, ...]:
        return tuple(sorted({example.label for example in self.examples}))

    def fingerprint(self) -> str:
        payload = {
            "dataset_id": self.dataset_id,
            "version": self.version,
            "purpose": self.purpose.value,
            "synthetic": self.synthetic,
            "examples": [
                {
                    "record_id": example.record_id,
                    "group_id": example.group_id,
                    "observed_at": example.observed_at.isoformat(),
                    "label": example.label,
                    "features": {
                        name: round(float(value), 12)
                        for name, value in sorted(example.features.items())
                    },
                }
                for example in sorted(self.examples, key=lambda item: item.record_id)
            ],
        }
        return sha256_bytes(canonical_json(payload))

    def group_ids(self) -> set[str]:
        return {example.group_id for example in self.examples}

    def matrix(self, feature_names: Sequence[str]) -> np.ndarray:
        order = tuple(feature_names)
        return np.asarray(
            [[example.features[name] for name in order] for example in self.examples],
            dtype=np.float64,
        )

    def labels(self) -> np.ndarray:
        return np.asarray([example.label for example in self.examples], dtype=object)


# ---------------------------------------------------------------------------
# Reference model and trainer
# ---------------------------------------------------------------------------


class TrainingProvenance(BaseModel):
    """Everything needed to reproduce a candidate artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    dataset_version: str
    dataset_fingerprint: str
    config_hash: str
    seed: int
    trainer: str
    epochs: int
    learning_rate: float
    l2: float
    training_rows: int = Field(ge=0)
    created_at: datetime = Field(default_factory=_utc_now)


class TrainerConfig(BaseModel):
    """Deterministic multinomial-logistic training configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$")
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    epochs: int = Field(default=300, ge=1, le=10_000)
    learning_rate: float = Field(default=0.35, gt=0.0, le=10.0)
    l2: float = Field(default=0.01, ge=0.0, le=10.0)
    class_balanced: bool = True

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class LinearModelArtifact(BaseModel):
    """Hash-addressed multinomial-logistic artifact.

    The artifact is intentionally simple so its mathematics can be audited:
    standardized inputs, a linear score per label, and a softmax. There is no
    embedded code, pickled object or executable hook.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    model_id: str
    version: str
    label_space: tuple[str, ...] = Field(min_length=2)
    feature_names: tuple[str, ...] = Field(min_length=1)
    feature_means: tuple[float, ...]
    feature_scales: tuple[float, ...]
    coefficients: tuple[tuple[float, ...], ...]
    intercepts: tuple[float, ...]
    provenance: TrainingProvenance
    artifact_hash: str = ""

    @model_validator(mode="after")
    def _shapes(self) -> LinearModelArtifact:
        width = len(self.feature_names)
        if len(self.feature_means) != width or len(self.feature_scales) != width:
            raise ValueError("feature_means and feature_scales must match feature_names")
        if any(scale <= 0.0 for scale in self.feature_scales):
            raise ValueError("feature_scales must be positive")
        if len(self.coefficients) != len(self.label_space):
            raise ValueError("coefficients need one row per label")
        if any(len(row) != width for row in self.coefficients):
            raise ValueError("each coefficient row must match feature_names")
        if len(self.intercepts) != len(self.label_space):
            raise ValueError("intercepts need one value per label")
        return self

    def parameter_payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "model_id": self.model_id,
            "version": self.version,
            "label_space": list(self.label_space),
            "feature_names": list(self.feature_names),
            "feature_means": [round(value, 12) for value in self.feature_means],
            "feature_scales": [round(value, 12) for value in self.feature_scales],
            "coefficients": [
                [round(value, 12) for value in row] for row in self.coefficients
            ],
            "intercepts": [round(value, 12) for value in self.intercepts],
            "provenance": {
                "dataset_fingerprint": self.provenance.dataset_fingerprint,
                "config_hash": self.provenance.config_hash,
                "seed": self.provenance.seed,
                "trainer": self.provenance.trainer,
                "training_rows": self.provenance.training_rows,
            },
        }

    def compute_hash(self) -> str:
        return sha256_bytes(canonical_json(self.parameter_payload()))

    def with_hash(self) -> LinearModelArtifact:
        return self.model_copy(update={"artifact_hash": self.compute_hash()})

    def _validate_columns(self, names: Sequence[str]) -> None:
        if tuple(names) != self.feature_names:
            raise LifecycleError(
                "candidate features do not match the artifact feature order",
                code="feature_schema_mismatch",
            )

    def scores(self, matrix: np.ndarray, feature_names: Sequence[str]) -> np.ndarray:
        self._validate_columns(feature_names)
        array = np.asarray(matrix, dtype=np.float64)
        if array.ndim != 2 or array.shape[1] != len(self.feature_names):
            raise LifecycleError("matrix shape does not match artifact features")
        means = np.asarray(self.feature_means, dtype=np.float64)
        scales = np.asarray(self.feature_scales, dtype=np.float64)
        standardized = (array - means) / scales
        coefficients = np.asarray(self.coefficients, dtype=np.float64)
        logits = standardized @ coefficients.T + np.asarray(
            self.intercepts, dtype=np.float64
        )
        logits -= logits.max(axis=1, keepdims=True)
        exponentials = np.exp(logits)
        return exponentials / exponentials.sum(axis=1, keepdims=True)

    def predict_probabilities(self, dataset: TrainingDataset) -> np.ndarray:
        return self.scores(dataset.matrix(self.feature_names), self.feature_names)

    def predict_labels(self, dataset: TrainingDataset) -> np.ndarray:
        probabilities = self.predict_probabilities(dataset)
        indices = np.argmax(probabilities, axis=1)
        labels = np.asarray(self.label_space, dtype=object)
        return labels[indices]


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exponentials = np.exp(shifted)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


class CandidateTrainer(Protocol):
    """Port for producing a candidate artifact from a training slice."""

    def train(
        self, dataset: TrainingDataset, config: TrainerConfig
    ) -> LinearModelArtifact:  # pragma: no cover - protocol
        ...


class LogisticCandidateTrainer:
    """Deterministic full-batch multinomial logistic regression.

    No external training library is used, so the same inputs, seed, epochs and
    learning rate produce the same artifact on any host. This is a reference
    trainer for the adaptive framework, not a production detector: it is linear,
    it does not search hyperparameters, and it assumes the caller has already
    validated labels and features.
    """

    trainer_name = "reference_multinomial_logistic_gd"

    def train(
        self, dataset: TrainingDataset, config: TrainerConfig
    ) -> LinearModelArtifact:
        if dataset.purpose is not DatasetPurpose.TRAINING:
            raise LifecycleError(
                "candidate training requires a training-purpose dataset",
                code="dataset_purpose_mismatch",
            )
        feature_names = dataset.feature_names
        matrix = dataset.matrix(feature_names)
        label_array = dataset.labels()
        label_space = tuple(sorted(set(label_array.tolist())))
        if len(label_space) < 2:
            raise LifecycleError("training data needs at least two labels")
        index = {label: position for position, label in enumerate(label_space)}
        targets = np.zeros((label_array.size, len(label_space)), dtype=np.float64)
        for row, label in enumerate(label_array.tolist()):
            targets[row, index[label]] = 1.0

        means = matrix.mean(axis=0)
        scales = matrix.std(axis=0)
        scales = np.where(scales <= 1e-12, 1.0, scales)
        standardized = (matrix - means) / scales

        if config.class_balanced:
            counts = targets.sum(axis=0)
            weights = np.where(counts > 0, targets.size / (len(label_space) * np.maximum(counts, 1.0)), 0.0)
        else:
            weights = np.ones(len(label_space), dtype=np.float64)
        sample_weights = targets @ weights

        rng = np.random.default_rng(config.seed)
        coefficients = rng.normal(scale=1e-3, size=(standardized.shape[1], len(label_space)))
        intercepts = np.zeros(len(label_space), dtype=np.float64)
        for _ in range(config.epochs):
            probabilities = _softmax(standardized @ coefficients + intercepts)
            error = (probabilities - targets) * sample_weights[:, None]
            gradient_w = standardized.T @ error / standardized.shape[0]
            gradient_w += config.l2 * coefficients
            gradient_b = error.mean(axis=0)
            coefficients -= config.learning_rate * gradient_w
            intercepts -= config.learning_rate * gradient_b

        artifact = LinearModelArtifact(
            model_id=config.model_id,
            version="candidate",
            label_space=label_space,
            feature_names=feature_names,
            feature_means=tuple(float(value) for value in means),
            feature_scales=tuple(float(value) for value in scales),
            coefficients=tuple(
                tuple(float(value) for value in row) for row in coefficients.T
            ),
            intercepts=tuple(float(value) for value in intercepts),
            provenance=TrainingProvenance(
                dataset_id=dataset.dataset_id,
                dataset_version=dataset.version,
                dataset_fingerprint=dataset.fingerprint(),
                config_hash=config.fingerprint(),
                seed=config.seed,
                trainer=self.trainer_name,
                epochs=config.epochs,
                learning_rate=config.learning_rate,
                l2=config.l2,
                training_rows=len(dataset.examples),
            ),
        )
        return artifact.with_hash()


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


class EvaluationPolicy(BaseModel):
    """Pre-registered champion-challenger acceptance policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_eval_samples: int = Field(default=100, ge=10)
    min_macro_f1_gain: float = Field(default=0.01, ge=0.0, le=1.0)
    max_false_positive_rate_increase: float = Field(default=0.02, ge=0.0, le=1.0)
    max_false_negative_rate_increase: float = Field(default=0.02, ge=0.0, le=1.0)
    significance_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    require_significance: bool = True

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


def _macro_metrics(
    true_labels: np.ndarray, predicted_labels: np.ndarray
) -> dict[str, Any]:
    labels = sorted(
        {str(item) for item in true_labels.tolist()}
        | {str(item) for item in predicted_labels.tolist()}
    )
    if labels:
        accuracy = float(np.mean(true_labels == predicted_labels))
    else:
        accuracy = 0.0
    f1_values: list[float] = []
    precision_values: list[float] = []
    recall_values: list[float] = []
    fpr_values: list[float] = []
    fnr_values: list[float] = []
    per_label: dict[str, dict[str, float | int | None]] = {}
    for label in labels:
        true_positive = int(np.sum((true_labels == label) & (predicted_labels == label)))
        false_positive = int(np.sum((true_labels != label) & (predicted_labels == label)))
        false_negative = int(np.sum((true_labels == label) & (predicted_labels != label)))
        true_negative = int(
            true_labels.size - true_positive - false_positive - false_negative
        )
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
        f1 = (
            2.0 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        fpr = (
            false_positive / (false_positive + true_negative)
            if false_positive + true_negative
            else 0.0
        )
        fnr = (
            false_negative / (false_negative + true_positive)
            if false_negative + true_positive
            else 0.0
        )
        precision_values.append(precision)
        recall_values.append(recall)
        f1_values.append(f1)
        fpr_values.append(fpr)
        fnr_values.append(fnr)
        per_label[label] = {
            "support": true_positive + false_negative,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "false_positive_rate": fpr,
            "false_negative_rate": fnr,
        }
    return {
        "n_samples": int(true_labels.size),
        "accuracy": accuracy,
        "macro_f1": float(np.mean(f1_values)) if f1_values else 0.0,
        "precision_macro": float(np.mean(precision_values)) if precision_values else 0.0,
        "recall_macro": float(np.mean(recall_values)) if recall_values else 0.0,
        "false_positive_rate_macro": float(np.mean(fpr_values)) if fpr_values else 0.0,
        "false_negative_rate_macro": float(np.mean(fnr_values)) if fnr_values else 0.0,
        "per_label": per_label,
    }


def macro_metrics(
    true_labels: np.ndarray, predicted_labels: np.ndarray
) -> dict[str, Any]:
    """Public access to the shared macro-averaged metric set."""
    return _macro_metrics(true_labels, predicted_labels)


def mcnemar_test(
    candidate_correct: np.ndarray, champion_correct: np.ndarray
) -> dict[str, Any]:
    """Paired McNemar test with an exact binomial p-value.

    ``b`` counts records the candidate got right and the champion got wrong;
    ``c`` counts the reverse. Ties carry no information about the difference.
    """
    if candidate_correct.shape != champion_correct.shape:
        raise LifecycleError("paired correctness vectors must have equal length")
    b = int(np.sum(candidate_correct & ~champion_correct))
    c = int(np.sum(~candidate_correct & champion_correct))
    discordant = b + c
    if discordant == 0:
        statistic = 0.0
        p_value = 1.0
    elif discordant <= 1_000:
        tail = sum(
            math.comb(discordant, index)
            for index in range(min(b, c) + 1)
        )
        p_value = min(1.0, 2.0 * tail / (2.0**discordant))
        statistic = (abs(b - c) - 1) ** 2 / discordant
    else:
        statistic = (abs(b - c) - 1) ** 2 / discordant
        p_value = math.erfc(math.sqrt(max(statistic, 0.0)) / math.sqrt(2.0))
    return {
        "candidate_only_correct": b,
        "champion_only_correct": c,
        "discordant_pairs": discordant,
        "statistic": float(statistic),
        "p_value": float(min(max(p_value, 0.0), 1.0)),
        "test": "mcnemar_exact_binomial" if discordant <= 1_000 else "mcnemar_chi_square_approx",
    }


class CandidateEvaluation(BaseModel):
    """Independent champion-challenger evaluation with explicit guards."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation_id: UUID = Field(default_factory=uuid4)
    evaluated_at: datetime = Field(default_factory=_utc_now)
    model_id: str
    candidate_version: str
    champion_version: str | None
    dataset_id: str
    dataset_version: str
    dataset_fingerprint: str
    protocol_hash: str
    n_samples: int = Field(ge=0)
    candidate_metrics: dict[str, Any]
    champion_metrics: dict[str, Any] | None
    deltas: dict[str, float | None]
    paired: dict[str, Any]
    eligible: bool
    blocking_reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> CandidateEvaluation:
        if self.advisory is not True:
            raise ValueError("evaluations are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("evaluations cannot affect authorization")
        return self

    def evaluation_hash(self) -> str:
        return sha256_bytes(
            canonical_json(
                {
                    "evaluation_id": str(self.evaluation_id),
                    "model_id": self.model_id,
                    "candidate_version": self.candidate_version,
                    "champion_version": self.champion_version,
                    "dataset_fingerprint": self.dataset_fingerprint,
                    "protocol_hash": self.protocol_hash,
                    "candidate_metrics": self.candidate_metrics,
                    "champion_metrics": self.champion_metrics,
                    "deltas": self.deltas,
                    "paired": self.paired,
                    "eligible": self.eligible,
                    "blocking_reasons": list(self.blocking_reasons),
                }
            )
        )

    def summary(self) -> dict[str, Any]:
        return {
            "evaluation_id": str(self.evaluation_id),
            "eligible": self.eligible,
            "blocking_reasons": list(self.blocking_reasons),
            "n_samples": self.n_samples,
            "candidate_macro_f1": self.candidate_metrics.get("macro_f1"),
            "champion_macro_f1": (
                self.champion_metrics.get("macro_f1")
                if self.champion_metrics
                else None
            ),
            "macro_f1_delta": self.deltas.get("macro_f1"),
            "mcnemar_p_value": self.paired.get("p_value"),
        }


def evaluate_champion_challenger(
    *,
    candidate: LinearModelArtifact,
    champion: LinearModelArtifact | None,
    dataset: TrainingDataset,
    policy: EvaluationPolicy | None = None,
    candidate_version: str | None = None,
) -> CandidateEvaluation:
    """Score candidate and champion on the identical evaluation slice."""
    active_policy = policy or EvaluationPolicy()
    if dataset.purpose is not DatasetPurpose.EVALUATION:
        raise LifecycleError(
            "independent evaluation requires an evaluation-purpose dataset",
            code="dataset_purpose_mismatch",
        )
    if len(dataset.examples) < active_policy.min_eval_samples:
        raise LifecycleError(
            f"evaluation needs at least {active_policy.min_eval_samples} examples",
            code="evaluation_sample_too_small",
        )
    true_labels = dataset.labels()
    candidate_predictions = candidate.predict_labels(dataset)
    candidate_metrics = _macro_metrics(true_labels, candidate_predictions)
    champion_metrics: dict[str, Any] | None = None
    paired: dict[str, Any] = {
        "candidate_only_correct": 0,
        "champion_only_correct": 0,
        "discordant_pairs": 0,
        "statistic": 0.0,
        "p_value": 1.0,
        "test": "not_available",
    }
    deltas: dict[str, float | None] = {
        key: None
        for key in (
            "accuracy",
            "macro_f1",
            "precision_macro",
            "recall_macro",
            "false_positive_rate_macro",
            "false_negative_rate_macro",
        )
    }
    blocking: list[str] = []
    notes: list[str] = []
    if champion is not None:
        if tuple(champion.label_space) != tuple(candidate.label_space):
            raise LifecycleError(
                "champion and candidate label spaces differ", code="label_space_mismatch"
            )
        champion_predictions = champion.predict_labels(dataset)
        champion_metrics = _macro_metrics(true_labels, champion_predictions)
        for key in deltas:
            candidate_value = candidate_metrics.get(key)
            champion_value = champion_metrics.get(key)
            deltas[key] = (
                float(candidate_value) - float(champion_value)
                if candidate_value is not None and champion_value is not None
                else None
            )
        paired = mcnemar_test(
            candidate_predictions == true_labels,
            champion_predictions == true_labels,
        )
        if deltas["macro_f1"] is None or deltas["macro_f1"] < active_policy.min_macro_f1_gain:
            blocking.append(
                "candidate macro-F1 gain "
                f"{deltas['macro_f1'] if deltas['macro_f1'] is not None else 'n/a'} "
                f"is below the required {active_policy.min_macro_f1_gain}"
            )
        fpr_delta = deltas["false_positive_rate_macro"]
        if fpr_delta is not None and fpr_delta > active_policy.max_false_positive_rate_increase:
            blocking.append(
                f"candidate false-positive rate increased by {fpr_delta:.4f}, above "
                f"{active_policy.max_false_positive_rate_increase}"
            )
        fnr_delta = deltas["false_negative_rate_macro"]
        if fnr_delta is not None and fnr_delta > active_policy.max_false_negative_rate_increase:
            blocking.append(
                f"candidate false-negative rate increased by {fnr_delta:.4f}, above "
                f"{active_policy.max_false_negative_rate_increase}"
            )
        if active_policy.require_significance and paired["p_value"] >= active_policy.significance_alpha:
            blocking.append(
                "paired difference is not significant at alpha "
                f"{active_policy.significance_alpha} (p={paired['p_value']:.4g})"
            )
    else:
        notes.append(
            "no champion exists; this candidate is evaluated as an initial baseline "
            "and still requires independent approval"
        )
        if candidate_metrics["macro_f1"] <= 0.0:
            blocking.append("candidate macro-F1 is zero")
    return CandidateEvaluation(
        model_id=candidate.model_id,
        candidate_version=candidate_version or candidate.version,
        champion_version=champion.version if champion is not None else None,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_fingerprint=dataset.fingerprint(),
        protocol_hash=active_policy.fingerprint(),
        n_samples=len(dataset.examples),
        candidate_metrics=candidate_metrics,
        champion_metrics=champion_metrics,
        deltas=deltas,
        paired=paired,
        eligible=not blocking,
        blocking_reasons=tuple(blocking),
        notes=tuple(notes),
    )


# ---------------------------------------------------------------------------
# Append-only version history
# ---------------------------------------------------------------------------


class ModelVersion(BaseModel):
    """One tracked model version."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    version: str
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    status: VersionStatus
    parent_version: str | None = None
    evaluation_hash: str | None = None
    approval_request_id: UUID | None = None
    approver_id: str | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    promoted_at: datetime | None = None
    retired_at: datetime | None = None
    notes: str = Field(default="", max_length=2048)


class HistoryEvent(BaseModel):
    """Hash-chained audit event; the chain makes silent edits detectable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence: int = Field(ge=1)
    occurred_at: datetime
    action: str
    model_id: str
    version: str
    detail: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str
    event_hash: str


class ModelVersionHistory(BaseModel):
    """Serializable history document."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = LIFECYCLE_SCHEMA_VERSION
    updated_at: datetime = Field(default_factory=_utc_now)
    versions: list[ModelVersion] = Field(default_factory=list)
    events: list[HistoryEvent] = Field(default_factory=list)


def _history_event_hash(
    *,
    sequence: int,
    occurred_at: datetime,
    action: str,
    model_id: str,
    version: str,
    detail: dict[str, Any],
    previous_hash: str,
) -> str:
    return sha256_bytes(
        canonical_json(
            {
                "sequence": sequence,
                "occurred_at": occurred_at.isoformat(),
                "action": action,
                "model_id": model_id,
                "version": version,
                "detail": detail,
                "previous_hash": previous_hash,
            }
        )
    )


class ModelHistoryStore:
    """Persistence and integrity checking for model versions."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self.document = self._load()

    def _load(self) -> ModelVersionHistory:
        if self.path is None or not self.path.is_file():
            return ModelVersionHistory()
        try:
            return ModelVersionHistory.model_validate_json(
                self.path.read_text(encoding="utf-8")
            )
        except Exception as exc:  # pragma: no cover - defensive
            raise LifecycleError(
                f"invalid model history {self.path}: {exc}", code="history_invalid"
            ) from exc

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.document = self.document.model_copy(update={"updated_at": _utc_now()})
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.document.model_dump(mode="json"), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def _append(
        self,
        *,
        action: str,
        model_id: str,
        version: str,
        detail: dict[str, Any] | None = None,
    ) -> HistoryEvent:
        previous_hash = (
            self.document.events[-1].event_hash
            if self.document.events
            else HISTORY_GENESIS
        )
        sequence = len(self.document.events) + 1
        occurred_at = _utc_now()
        payload = dict(detail or {})
        event = HistoryEvent(
            sequence=sequence,
            occurred_at=occurred_at,
            action=action,
            model_id=model_id,
            version=version,
            detail=payload,
            previous_hash=previous_hash,
            event_hash=_history_event_hash(
                sequence=sequence,
                occurred_at=occurred_at,
                action=action,
                model_id=model_id,
                version=version,
                detail=payload,
                previous_hash=previous_hash,
            ),
        )
        self.document.events.append(event)
        return event

    def verify_chain(self) -> bool:
        previous = HISTORY_GENESIS
        for index, event in enumerate(self.document.events, start=1):
            if event.sequence != index or event.previous_hash != previous:
                raise HistoryIntegrityError(
                    f"history chain broken at sequence {index}", code="history_tampered"
                )
            expected = _history_event_hash(
                sequence=event.sequence,
                occurred_at=event.occurred_at,
                action=event.action,
                model_id=event.model_id,
                version=event.version,
                detail=event.detail,
                previous_hash=event.previous_hash,
            )
            if expected != event.event_hash:
                raise HistoryIntegrityError(
                    f"history event {index} hash mismatch", code="history_tampered"
                )
            previous = event.event_hash
        return True

    def entries_for(self, model_id: str) -> tuple[ModelVersion, ...]:
        return tuple(
            version for version in self.document.versions if version.model_id == model_id
        )

    def entry(self, model_id: str, version: str) -> ModelVersion:
        for item in self.document.versions:
            if item.model_id == model_id and item.version == version:
                return item
        raise LifecycleError(
            f"unknown model version {model_id} v{version}", code="version_unknown"
        )

    def next_version(self, model_id: str, *, base: str = "0.1.0") -> str:
        entries = self.entries_for(model_id)
        if not entries:
            return base
        major, minor, _ = (int(part) for part in base.split("."))
        patches = [
            int(item.version.split(".")[2])
            for item in entries
            if len(item.version.split(".")) == 3
            and int(item.version.split(".")[0]) == major
            and int(item.version.split(".")[1]) == minor
        ]
        return f"{major}.{minor}.{(max(patches) + 1) if patches else 0}"

    def champion(self, model_id: str) -> ModelVersion | None:
        champions = [
            item
            for item in self.entries_for(model_id)
            if item.status is VersionStatus.CHAMPION
        ]
        if not champions:
            return None
        return max(champions, key=lambda item: item.promoted_at or item.created_at)

    def previous_champion(self, model_id: str) -> ModelVersion | None:
        retired = [
            item
            for item in self.entries_for(model_id)
            if item.status is VersionStatus.RETIRED
        ]
        if not retired:
            return None
        return max(
            retired,
            key=lambda item: (item.retired_at or item.created_at, item.created_at),
        )

    def add_candidate(
        self,
        *,
        model_id: str,
        version: str,
        artifact_hash: str,
        parent_version: str | None,
        notes: str = "",
    ) -> ModelVersion:
        if any(
            item.model_id == model_id and item.version == version
            for item in self.document.versions
        ):
            raise LifecycleError(
                f"{model_id} v{version} already exists", code="version_conflict"
            )
        entry = ModelVersion(
            model_id=model_id,
            version=version,
            artifact_hash=artifact_hash,
            status=VersionStatus.CANDIDATE,
            parent_version=parent_version,
            notes=notes,
        )
        self.document.versions.append(entry)
        self._append(
            action="candidate_created",
            model_id=model_id,
            version=version,
            detail={
                "artifact_hash": artifact_hash,
                "parent_version": parent_version,
            },
        )
        self.save()
        return entry

    def _update(self, model_id: str, version: str, **changes: Any) -> ModelVersion:
        for index, item in enumerate(self.document.versions):
            if item.model_id == model_id and item.version == version:
                updated = item.model_copy(update=changes)
                self.document.versions[index] = updated
                return updated
        raise LifecycleError(
            f"unknown model version {model_id} v{version}", code="version_unknown"
        )

    def record_evaluation(
        self, model_id: str, version: str, evaluation_hash: str
    ) -> ModelVersion:
        updated = self._update(
            model_id,
            version,
            status=VersionStatus.EVALUATED,
            evaluation_hash=evaluation_hash,
        )
        self._append(
            action="evaluated",
            model_id=model_id,
            version=version,
            detail={"evaluation_hash": evaluation_hash},
        )
        self.save()
        return updated

    def mark_awaiting_approval(
        self, model_id: str, version: str, request_id: UUID
    ) -> ModelVersion:
        updated = self._update(
            model_id,
            version,
            status=VersionStatus.AWAITING_APPROVAL,
            approval_request_id=request_id,
        )
        self._append(
            action="approval_requested",
            model_id=model_id,
            version=version,
            detail={"request_id": str(request_id)},
        )
        self.save()
        return updated

    def promote(
        self, model_id: str, version: str, *, approver_id: str, request_id: UUID
    ) -> ModelVersion:
        entry = self.entry(model_id, version)
        if entry.status not in (
            VersionStatus.EVALUATED,
            VersionStatus.AWAITING_APPROVAL,
        ):
            raise PromotionDenied(
                f"{model_id} v{version} is {entry.status.value}, not promotable",
                code="version_not_promotable",
            )
        current = self.champion(model_id)
        if current is not None and current.version != version:
            self._update(
                model_id,
                current.version,
                status=VersionStatus.RETIRED,
                retired_at=_utc_now(),
            )
        promoted = self._update(
            model_id,
            version,
            status=VersionStatus.CHAMPION,
            approver_id=approver_id,
            approval_request_id=request_id,
            promoted_at=_utc_now(),
            retired_at=None,
        )
        self._append(
            action="promoted",
            model_id=model_id,
            version=version,
            detail={
                "approver_id": approver_id,
                "request_id": str(request_id),
                "previous_champion": current.version if current else None,
            },
        )
        self.save()
        return promoted

    def reject(self, model_id: str, version: str, *, reason: str) -> ModelVersion:
        updated = self._update(model_id, version, status=VersionStatus.REJECTED, notes=reason)
        self._append(
            action="rejected",
            model_id=model_id,
            version=version,
            detail={"reason": reason},
        )
        self.save()
        return updated

    def rollback(
        self,
        model_id: str,
        *,
        from_version: str,
        to_version: str,
        performed_by: str,
        reason: str,
    ) -> ModelVersion:
        current = self.champion(model_id)
        if current is None or current.version != from_version:
            raise LifecycleError(
                "rollback source must be the current champion", code="rollback_source_invalid"
            )
        target = self.entry(model_id, to_version)
        if target.status is not VersionStatus.RETIRED:
            raise LifecycleError(
                "rollback target must be a previously approved, retired champion",
                code="rollback_target_invalid",
            )
        self._update(
            model_id,
            from_version,
            status=VersionStatus.ROLLED_BACK,
            retired_at=_utc_now(),
        )
        restored = self._update(
            model_id,
            to_version,
            status=VersionStatus.CHAMPION,
            promoted_at=_utc_now(),
            retired_at=None,
        )
        self._append(
            action="rolled_back",
            model_id=model_id,
            version=to_version,
            detail={
                "from_version": from_version,
                "performed_by": performed_by,
                "reason": reason,
            },
        )
        self.save()
        return restored

    def history_rows(self, model_id: str) -> list[dict[str, Any]]:
        return [
            {
                "version": item.version,
                "status": item.status.value,
                "artifact_hash": item.artifact_hash,
                "evaluation_hash": item.evaluation_hash,
                "approver_id": item.approver_id,
                "created_at": item.created_at.isoformat(),
                "promoted_at": item.promoted_at.isoformat() if item.promoted_at else None,
                "retired_at": item.retired_at.isoformat() if item.retired_at else None,
            }
            for item in sorted(
                self.entries_for(model_id), key=lambda entry: entry.created_at
            )
        ]


# ---------------------------------------------------------------------------
# Controller
# ---------------------------------------------------------------------------


class UpdateCycle(BaseModel):
    """One in-flight adaptation cycle."""

    model_config = ConfigDict(extra="forbid")

    cycle_id: UUID = Field(default_factory=uuid4)
    model_id: str
    trigger: UpdateTrigger
    stage: LifecycleStage = LifecycleStage.DRIFT_DETECTED
    opened_at: datetime = Field(default_factory=_utc_now)
    requested_by: str
    drift_report_id: UUID | None = None
    drift_report_hash: str | None = None
    training_dataset_fingerprint: str | None = None
    candidate_version: str | None = None
    evaluation_hash: str | None = None
    approval_request_id: UUID | None = None
    notes: tuple[str, ...] = ()


def _promotion_content_hash(
    artifact: LinearModelArtifact, evaluation: CandidateEvaluation
) -> str:
    return sha256_bytes(
        canonical_json(
            {
                "artifact_hash": artifact.artifact_hash,
                "model_id": artifact.model_id,
                "candidate_version": evaluation.candidate_version,
                "evaluation_hash": evaluation.evaluation_hash(),
            }
        )
    )


class ModelUpdateController:
    """Orchestrates the controlled lifecycle without any auto-promotion path."""

    def __init__(
        self,
        *,
        model_id: str,
        history: ModelHistoryStore | None = None,
        trainer: CandidateTrainer | None = None,
        approval_gateway: ApprovalGateway | None = None,
        evaluation_policy: EvaluationPolicy | None = None,
        trainer_config: TrainerConfig | None = None,
    ) -> None:
        self.model_id = model_id
        self.history = history or ModelHistoryStore()
        self.trainer = trainer or LogisticCandidateTrainer()
        self.approval_gateway = approval_gateway or DenyAllApprovalGateway()
        self.evaluation_policy = evaluation_policy or EvaluationPolicy()
        self.trainer_config = trainer_config or TrainerConfig(model_id=model_id)
        self._champion: LinearModelArtifact | None = None
        self._training_dataset: TrainingDataset | None = None
        self._evaluation: CandidateEvaluation | None = None
        self._candidate: LinearModelArtifact | None = None
        self._cycle: UpdateCycle | None = None
        self._approval_request: ApprovalRequest | None = None

    @property
    def stage(self) -> LifecycleStage:
        return self._cycle.stage if self._cycle is not None else LifecycleStage.MONITORING

    @property
    def cycle(self) -> UpdateCycle | None:
        return self._cycle

    @property
    def champion(self) -> LinearModelArtifact | None:
        return self._champion

    def register_champion(self, artifact: LinearModelArtifact) -> None:
        """Load an already-approved champion into memory (no promotion implied)."""
        entry = self.history.champion(self.model_id)
        if entry is None:
            raise LifecycleError(
                "no champion is recorded in history for this model",
                code="champion_unknown",
            )
        if entry.artifact_hash != artifact.compute_hash():
            raise LifecycleError(
                "artifact hash does not match the recorded champion",
                code="champion_hash_mismatch",
            )
        self._champion = artifact

    def _require_cycle(self, *stages: LifecycleStage) -> UpdateCycle:
        if self._cycle is None:
            raise LifecycleError(
                "no adaptation cycle is open; monitoring must detect confirmed "
                "concept drift or a human must request retraining",
                code="no_active_cycle",
            )
        if self._cycle.stage not in stages:
            expected = ", ".join(stage.value for stage in stages)
            raise LifecycleError(
                f"cycle stage is {self._cycle.stage.value!r}; expected {expected}",
                code="stage_invalid",
            )
        return self._cycle

    def start_cycle(
        self,
        *,
        trigger: UpdateTrigger,
        requested_by: str,
        drift_report: DriftReport | None = None,
    ) -> UpdateCycle:
        """Open a cycle; confirmed concept drift is mandatory for the drift path."""
        if self._cycle is not None and self._cycle.stage not in (
            LifecycleStage.PROMOTED,
            LifecycleStage.REJECTED,
            LifecycleStage.FAILED,
        ):
            raise LifecycleError(
                "a cycle is already open", code="cycle_already_open"
            )
        if trigger is UpdateTrigger.CONFIRMED_CONCEPT_DRIFT:
            if drift_report is None:
                raise LifecycleError(
                    "confirmed concept drift requires a drift report",
                    code="drift_evidence_missing",
                )
            if drift_report.model_id != self.model_id:
                raise LifecycleError(
                    "drift report describes a different model",
                    code="drift_model_mismatch",
                )
            if not drift_report.confirmed_concept_drift:
                raise LifecycleError(
                    "statistical data drift cannot start a model update cycle; "
                    "concept drift must be confirmed with labelled degradation",
                    code="concept_drift_not_confirmed",
                )
        elif not requested_by:
            raise LifecycleError("an attributable requester is required")
        self._cycle = UpdateCycle(
            model_id=self.model_id,
            trigger=trigger,
            stage=LifecycleStage.DRIFT_DETECTED,
            requested_by=requested_by,
            drift_report_id=drift_report.report_id if drift_report else None,
            drift_report_hash=drift_report.report_hash if drift_report else None,
        )
        return self._cycle

    def train_candidate(self, dataset: TrainingDataset) -> LinearModelArtifact:
        """Train a candidate from an explicit training slice; never promotes it."""
        cycle = self._require_cycle(LifecycleStage.DRIFT_DETECTED)
        if dataset.purpose is not DatasetPurpose.TRAINING:
            raise LifecycleError(
                "candidate training requires a training-purpose dataset",
                code="dataset_purpose_mismatch",
            )
        version = self.history.next_version(self.model_id)
        self._cycle = cycle.model_copy(
            update={
                "stage": LifecycleStage.CANDIDATE_TRAINING,
                "training_dataset_fingerprint": dataset.fingerprint(),
                "candidate_version": version,
            }
        )
        artifact = self.trainer.train(dataset, self.trainer_config).model_copy(
            update={"version": version}
        )
        artifact = artifact.with_hash()
        self.history.add_candidate(
            model_id=self.model_id,
            version=version,
            artifact_hash=artifact.artifact_hash,
            parent_version=(
                self.history.champion(self.model_id).version
                if self.history.champion(self.model_id)
                else None
            ),
            notes=f"trained from {dataset.dataset_id} v{dataset.version}",
        )
        self._training_dataset = dataset
        self._candidate = artifact
        # A new candidate never inherits the previous cycle's evaluation or
        # approval request: both are bound to a specific artifact version.
        self._evaluation = None
        self._approval_request = None
        self._cycle = self._cycle.model_copy(
            update={"stage": LifecycleStage.INDEPENDENT_EVALUATION}
        )
        return artifact

    def evaluate_candidate(self, dataset: TrainingDataset) -> CandidateEvaluation:
        """Evaluate against an independent slice with no group overlap."""
        cycle = self._require_cycle(LifecycleStage.INDEPENDENT_EVALUATION)
        if self._candidate is None or self._training_dataset is None:
            raise LifecycleError("no candidate is available", code="candidate_missing")
        if dataset.purpose is not DatasetPurpose.EVALUATION:
            raise LifecycleError(
                "independent evaluation requires an evaluation-purpose dataset",
                code="dataset_purpose_mismatch",
            )
        if dataset.fingerprint() == self._training_dataset.fingerprint():
            raise LifecycleError(
                "evaluation slice is identical to the training slice",
                code="evaluation_contamination",
            )
        overlap = dataset.group_ids() & self._training_dataset.group_ids()
        if overlap:
            raise LifecycleError(
                f"evaluation slice shares {len(overlap)} group(s) with training",
                code="evaluation_contamination",
            )
        if dataset.feature_names != self._candidate.feature_names:
            raise LifecycleError(
                "evaluation features do not match the candidate",
                code="feature_schema_mismatch",
            )
        evaluation = evaluate_champion_challenger(
            candidate=self._candidate,
            champion=self._champion,
            dataset=dataset,
            policy=self.evaluation_policy,
        )
        self.history.record_evaluation(
            self.model_id, self._candidate.version, evaluation.evaluation_hash()
        )
        self._evaluation = evaluation
        self._cycle = cycle.model_copy(
            update={
                "stage": LifecycleStage.INDEPENDENT_EVALUATION,
                "evaluation_hash": evaluation.evaluation_hash(),
            }
        )
        return evaluation

    def request_approval(
        self,
        *,
        requested_by: str,
        ttl_seconds: int = 3_600,
        summary: str = "",
    ) -> ApprovalRequest:
        """Submit the exact candidate revision for independent human review."""
        cycle = self._require_cycle(LifecycleStage.INDEPENDENT_EVALUATION)
        if self._candidate is None or self._evaluation is None:
            raise LifecycleError(
                "an eligible evaluation is required before requesting approval",
                code="evaluation_missing",
            )
        if (
            cycle.evaluation_hash is None
            or self._evaluation.evaluation_hash() != cycle.evaluation_hash
            or self._evaluation.candidate_version != self._candidate.version
        ):
            raise LifecycleError(
                "the evaluation does not match this candidate revision and cycle; "
                "run independent evaluation for the current candidate",
                code="evaluation_stale",
            )
        if not self._evaluation.eligible:
            raise PromotionDenied(
                "candidate failed the independent evaluation guards: "
                + "; ".join(self._evaluation.blocking_reasons),
                code="evaluation_ineligible",
            )
        request = ApprovalRequest(
            target_kind=ApprovalTargetKind.MODEL_PROMOTION,
            target_id=self.model_id,
            revision=self._candidate.version,
            content_hash=_promotion_content_hash(self._candidate, self._evaluation),
            evaluation_hash=self._evaluation.evaluation_hash(),
            requested_by=requested_by,
            expires_at=_utc_now() + timedelta(seconds=ttl_seconds),
            summary=summary
            or (
                f"promote {self.model_id} v{self._candidate.version} over "
                f"{self._evaluation.champion_version or 'no champion'}"
            ),
            evidence={
                "n_samples": self._evaluation.n_samples,
                "blocking_reasons": len(self._evaluation.blocking_reasons),
            },
        )
        self.approval_gateway.submit(request)
        self.history.mark_awaiting_approval(
            self.model_id, self._candidate.version, request.request_id
        )
        self._approval_request = request
        self._cycle = cycle.model_copy(
            update={
                "stage": LifecycleStage.AWAITING_APPROVAL,
                "approval_request_id": request.request_id,
            }
        )
        return request

    def _validate_decision(self, decision: ApprovalDecision) -> None:
        cycle = self._require_cycle(LifecycleStage.AWAITING_APPROVAL)
        request = self._approval_request
        if request is None:
            raise PromotionDenied("no approval request is pending", code="approval_missing")
        if decision.request_id != request.request_id:
            raise PromotionDenied(
                "approval decision belongs to another request",
                code="approval_request_mismatch",
            )
        if decision.target_kind is not ApprovalTargetKind.MODEL_PROMOTION:
            raise PromotionDenied(
                "approval decision targets a different resource type",
                code="approval_target_mismatch",
            )
        if decision.content_hash != request.content_hash:
            raise PromotionDenied(
                "approval decision does not bind the evaluated candidate revision",
                code="approval_hash_mismatch",
            )
        if decision.decision is not ApprovalDecisionKind.APPROVED:
            raise PromotionDenied(
                "candidate was not approved", code="approval_rejected"
            )
        if decision.approver_id == request.requested_by:
            raise PromotionDenied(
                "self-approval is not allowed", code="self_approval"
            )
        if decision.decided_at > request.expires_at:
            raise PromotionDenied("approval decision expired", code="approval_expired")
        if decision.decided_at < request.requested_at:
            raise PromotionDenied(
                "approval predates the request", code="approval_time_invalid"
            )
        if (
            self._candidate is None
            or self._evaluation is None
            or self._candidate.version != cycle.candidate_version
        ):
            raise PromotionDenied(
                "candidate revision changed after approval", code="approval_stale"
            )

    def promote(self, *, promoted_by: str) -> LinearModelArtifact:
        """Promote only with a matching approved decision from the gateway."""
        cycle = self._require_cycle(LifecycleStage.AWAITING_APPROVAL)
        if self._candidate is None or self._evaluation is None or self._approval_request is None:
            raise PromotionDenied(
                "candidate state is incomplete", code="candidate_missing"
            )
        decision = self.approval_gateway.decision(self._approval_request.request_id)
        if decision is None:
            raise PromotionDenied(
                "no human approval decision is available; the candidate stays a "
                "candidate",
                code="approval_missing",
            )
        self._validate_decision(decision)
        entry = self.history.promote(
            self.model_id,
            self._candidate.version,
            approver_id=decision.approver_id,
            request_id=decision.request_id,
        )
        if entry.artifact_hash != self._candidate.artifact_hash:
            raise PromotionDenied(
                "promoted artifact hash does not match the evaluated candidate",
                code="artifact_hash_mismatch",
            )
        self._champion = self._candidate
        self._cycle = cycle.model_copy(update={"stage": LifecycleStage.PROMOTED})
        return self._candidate

    def reject(self, *, rejected_by: str, reason: str) -> None:
        cycle = self._require_cycle(LifecycleStage.AWAITING_APPROVAL)
        if self._candidate is None:
            raise LifecycleError("no candidate is available", code="candidate_missing")
        self.history.reject(
            self.model_id,
            self._candidate.version,
            reason=f"rejected by {rejected_by}: {reason}",
        )
        self._cycle = cycle.model_copy(
            update={"stage": LifecycleStage.REJECTED, "notes": (reason,)}
        )

    def fail(self, *, reason: str) -> None:
        if self._cycle is None:
            return
        self._cycle = self._cycle.model_copy(
            update={"stage": LifecycleStage.FAILED, "notes": (reason,)}
        )

    def audit(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "stage": self.stage.value,
            "cycle": self._cycle.model_dump(mode="json") if self._cycle else None,
            "champion": (
                self.history.champion(self.model_id).model_dump(mode="json")
                if self.history.champion(self.model_id)
                else None
            ),
            "history": self.history.history_rows(self.model_id),
            "chain_verified": self.history.verify_chain(),
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
        }


__all__ = [
    "ADVISORY_EFFECT",
    "ApprovalDecision",
    "ApprovalDecisionKind",
    "ApprovalGateway",
    "ApprovalRequest",
    "ApprovalRole",
    "ApprovalTargetKind",
    "CandidateEvaluation",
    "CandidateTrainer",
    "DatasetPurpose",
    "DenyAllApprovalGateway",
    "EvaluationPolicy",
    "HistoryIntegrityError",
    "InMemoryApprovalQueue",
    "LabeledExample",
    "LifecycleError",
    "LifecycleStage",
    "LinearModelArtifact",
    "LogisticCandidateTrainer",
    "ModelHistoryStore",
    "ModelUpdateController",
    "ModelVersion",
    "ModelVersionHistory",
    "PromotionDenied",
    "TrainerConfig",
    "TrainingDataset",
    "TrainingProvenance",
    "UpdateCycle",
    "UpdateTrigger",
    "VersionStatus",
    "evaluate_champion_challenger",
    "macro_metrics",
    "mcnemar_test",
]
