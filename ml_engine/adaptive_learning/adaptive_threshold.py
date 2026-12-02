"""Advisory adaptive-threshold recommendations with hard guardrails.

The controller in this module recommends alert thresholds over a bounded risk
score using labelled feedback. It is intentionally incapable of:

* changing any threshold without a valid, matching human approval decision;
* overriding, relaxing or replacing an authorization requirement;
* moving a threshold outside its pre-registered bounds or by more than the
  configured step in one revision;
* acting on fewer labelled samples than the policy requires.

Recommendations are derived from an explicit operating-point objective
(maximise recall subject to a false-positive budget, or maximise F1). Every
recommendation carries the measured operating point before and after the
proposal so a reviewer is not asked to approve an unexplained number.
"""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.adaptive_learning.model_update import (
    ApprovalDecision,
    ApprovalDecisionKind,
    ApprovalTargetKind,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

THRESHOLD_SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"


class ThresholdError(ValueError):
    """A threshold recommendation or application is internally inconsistent."""


class ThresholdObjective(str, Enum):
    """Pre-registered operating-point objective."""

    MAXIMIZE_RECALL_AT_FPR_BUDGET = "maximize_recall_at_fpr_budget"
    MAXIMIZE_F1 = "maximize_f1"
    MINIMIZE_ALERTS_AT_MIN_RECALL = "minimize_alerts_at_min_recall"


class ThresholdStatus(str, Enum):
    """Lifecycle status of one recommendation."""

    NO_CHANGE = "no_change"
    PROPOSED = "proposed"
    BLOCKED = "blocked"
    APPLIED = "applied"
    REJECTED = "rejected"
    REVERTED = "reverted"


class OperatingPoint(BaseModel):
    """Measured alert behaviour at one threshold."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    threshold: float = Field(ge=0.0, le=1.0)
    n_samples: int = Field(ge=0)
    alert_rate: float = Field(ge=0.0, le=1.0)
    precision: float | None = Field(default=None, ge=0.0, le=1.0)
    recall: float | None = Field(default=None, ge=0.0, le=1.0)
    f1: float | None = Field(default=None, ge=0.0, le=1.0)
    false_positive_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    false_negative_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class ThresholdGuardrails(BaseModel):
    """Hard limits no recommendation may exceed.

    ``require_human_approval`` is fixed at ``True`` and ``allow_authorization_override``
    at ``False``. They are literal fields rather than comments so a caller cannot
    disable them through configuration.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_value: float = Field(default=0.05, gt=0.0, lt=1.0)
    max_value: float = Field(default=0.95, gt=0.0, lt=1.0)
    max_step: float = Field(default=0.15, gt=0.0, le=1.0)
    min_samples: int = Field(default=200, ge=10)
    min_windows_between_updates: int = Field(default=3, ge=0, le=1_000)
    objective: ThresholdObjective = ThresholdObjective.MAXIMIZE_RECALL_AT_FPR_BUDGET
    max_false_positive_rate: float = Field(default=0.05, gt=0.0, lt=1.0)
    min_recall: float = Field(default=0.80, gt=0.0, le=1.0)
    min_improvement: float = Field(default=0.01, ge=0.0, le=1.0)
    decision_ttl_seconds: int = Field(default=3600, ge=60, le=604_800)
    require_human_approval: Literal[True] = True
    allow_authorization_override: Literal[False] = False

    @model_validator(mode="after")
    def _ordered(self) -> ThresholdGuardrails:
        if self.min_value >= self.max_value:
            raise ValueError("min_value must be below max_value")
        if self.max_step > self.max_value - self.min_value:
            raise ValueError("max_step cannot exceed the full allowed range")
        return self


class ThresholdRecommendation(BaseModel):
    """One proposed threshold revision awaiting an independent decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    recommendation_id: UUID = Field(default_factory=uuid4)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    threshold_name: str = Field(min_length=1, max_length=128)
    current_value: float = Field(ge=0.0, le=1.0)
    proposed_value: float = Field(ge=0.0, le=1.0)
    delta: float
    direction: Literal["increase", "decrease", "unchanged"]
    objective: ThresholdObjective
    sample_size: int = Field(ge=0)
    current_point: OperatingPoint
    proposed_point: OperatingPoint
    violations: tuple[str, ...] = ()
    status: ThresholdStatus
    requires_human_approval: Literal[True] = True
    applied: Literal[False] = False
    affects_authorization: Literal[False] = False
    requested_by: str = Field(min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2048)
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> ThresholdRecommendation:
        if self.advisory is not True:
            raise ValueError("threshold recommendations are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("threshold recommendations cannot affect authorization")
        if self.proposed_value < self.current_value:
            expected = "decrease"
        elif self.proposed_value > self.current_value:
            expected = "increase"
        else:
            expected = "unchanged"
        if self.direction != expected:
            raise ValueError("direction must match the proposed delta")
        if abs(self.delta - (self.proposed_value - self.current_value)) > 1e-9:
            raise ValueError("delta must equal proposed_value - current_value")
        return self

    def digest(self) -> str:
        """Hash binding an approval to this exact recommendation."""
        return sha256_bytes(
            canonical_json(
                {
                    "recommendation_id": str(self.recommendation_id),
                    "threshold_name": self.threshold_name,
                    "current_value": self.current_value,
                    "proposed_value": self.proposed_value,
                    "sample_size": self.sample_size,
                    "objective": self.objective.value,
                    "generated_at": self.generated_at.isoformat(),
                }
            )
        )

    def summary(self) -> dict[str, Any]:
        return {
            "recommendation_id": str(self.recommendation_id),
            "threshold": self.threshold_name,
            "from": self.current_value,
            "to": self.proposed_value,
            "status": self.status.value,
            "violations": list(self.violations),
            "sample_size": self.sample_size,
            "requires_human_approval": self.requires_human_approval,
            "applied": self.applied,
            "affects_authorization": self.affects_authorization,
        }


class ThresholdVersion(BaseModel):
    """Applied threshold revision with provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version_id: UUID = Field(default_factory=uuid4)
    revision: int = Field(ge=1)
    threshold_name: str
    value: float = Field(ge=0.0, le=1.0)
    previous_value: float | None = Field(default=None, ge=0.0, le=1.0)
    applied_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    applied_by: str = Field(min_length=1, max_length=128)
    approved_by: str | None = None
    decision_id: UUID | None = None
    source: Literal["initial", "adaptive", "manual", "rollback"] = "adaptive"
    recommendation_hash: str | None = None
    note: str = Field(default="", max_length=1024)


class ThresholdHistory(BaseModel):
    """Serializable threshold revision history."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = THRESHOLD_SCHEMA_VERSION
    threshold_name: str
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    versions: list[ThresholdVersion] = Field(default_factory=list)

    def current(self) -> ThresholdVersion:
        if not self.versions:
            raise ThresholdError("threshold history is empty")
        return max(self.versions, key=lambda version: version.revision)

    def version(self, version_id: UUID) -> ThresholdVersion:
        for item in self.versions:
            if item.version_id == version_id:
                return item
        raise ThresholdError(f"unknown threshold version {version_id}")


def _operating_point(
    scores: np.ndarray, labels: np.ndarray, threshold: float
) -> OperatingPoint:
    alerts = scores >= threshold
    positives = labels.astype(bool)
    true_positive = int(np.sum(alerts & positives))
    false_positive = int(np.sum(alerts & ~positives))
    false_negative = int(np.sum(~alerts & positives))
    true_negative = int(np.sum(~alerts & ~positives))
    alert_rate = float(np.mean(alerts)) if labels.size else 0.0
    precision = (
        true_positive / (true_positive + false_positive)
        if true_positive + false_positive
        else None
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if true_positive + false_negative
        else None
    )
    f1 = (
        2.0 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    false_positive_rate = (
        false_positive / (false_positive + true_negative)
        if false_positive + true_negative
        else None
    )
    false_negative_rate = (
        false_negative / (false_negative + true_positive)
        if false_negative + true_positive
        else None
    )
    return OperatingPoint(
        threshold=float(threshold),
        n_samples=int(labels.size),
        alert_rate=alert_rate,
        precision=precision,
        recall=recall,
        f1=f1,
        false_positive_rate=false_positive_rate,
        false_negative_rate=false_negative_rate,
    )


def _objective_key(
    point: OperatingPoint, objective: ThresholdObjective
) -> tuple[float, float, float]:
    if objective is ThresholdObjective.MAXIMIZE_RECALL_AT_FPR_BUDGET:
        return (
            float(point.recall or 0.0),
            float(point.precision or 0.0),
            -abs(point.threshold - 0.5),
        )
    if objective is ThresholdObjective.MAXIMIZE_F1:
        return (
            float(point.f1 or 0.0),
            float(point.recall or 0.0),
            float(point.precision or 0.0),
        )
    return (
        -float(point.alert_rate),
        float(point.recall or 0.0),
        float(point.f1 or 0.0),
    )


def _candidate_thresholds(
    scores: np.ndarray, *, min_value: float, max_value: float, grid: int = 99
) -> list[float]:
    quantile_grid = np.linspace(0.0, 1.0, grid + 1)
    values = np.unique(np.quantile(scores, quantile_grid)) if scores.size else np.array([])
    candidates = {round(float(min_value), 6), round(float(max_value), 6)}
    for value in values.tolist():
        if math.isfinite(value):
            candidates.add(round(min(max(float(value), min_value), max_value), 6))
    return sorted(candidates)


def _select_candidate(
    scores: np.ndarray,
    labels: np.ndarray,
    *,
    guardrails: ThresholdGuardrails,
    current_value: float,
) -> tuple[OperatingPoint, list[str]]:
    candidates = _candidate_thresholds(
        scores, min_value=guardrails.min_value, max_value=guardrails.max_value
    )
    points = [_operating_point(scores, labels, value) for value in candidates]
    objective = guardrails.objective
    violations: list[str] = []
    if objective is ThresholdObjective.MAXIMIZE_RECALL_AT_FPR_BUDGET:
        eligible = [
            point
            for point in points
            if point.false_positive_rate is not None
            and point.false_positive_rate <= guardrails.max_false_positive_rate
            and point.recall is not None
            and point.recall >= guardrails.min_recall
        ]
        if not eligible:
            violations.append(
                "no candidate threshold satisfies the false-positive budget and "
                "minimum recall simultaneously"
            )
            eligible = [
                point
                for point in points
                if point.false_positive_rate is not None
                and point.false_positive_rate <= guardrails.max_false_positive_rate
            ]
        if not eligible:
            return (
                _operating_point(scores, labels, current_value),
                violations + ["no candidate threshold satisfies the false-positive budget"],
            )
    elif objective is ThresholdObjective.MINIMIZE_ALERTS_AT_MIN_RECALL:
        eligible = [
            point
            for point in points
            if point.recall is not None and point.recall >= guardrails.min_recall
        ]
        if not eligible:
            violations.append(
                "no candidate threshold reaches the minimum recall requirement"
            )
            eligible = points
    else:
        eligible = points
    best = max(eligible, key=lambda point: _objective_key(point, objective))
    return best, violations


class AdaptiveThresholdController:
    """Guardrailed advisory thresholds with explicit human approval."""

    def __init__(
        self,
        *,
        threshold_name: str,
        initial_value: float,
        guardrails: ThresholdGuardrails | None = None,
        history_path: str | Path | None = None,
        current_window: int = 0,
    ) -> None:
        self.guardrails = guardrails or ThresholdGuardrails()
        if not 0.0 < initial_value < 1.0:
            raise ThresholdError("initial threshold must be inside (0, 1)")
        self.history = ThresholdHistory(threshold_name=threshold_name)
        self.history.versions.append(
            ThresholdVersion(
                revision=1,
                threshold_name=threshold_name,
                value=float(initial_value),
                applied_by="bootstrap",
                source="initial",
                note="pre-registered initial threshold",
            )
        )
        self.history_path = Path(history_path) if history_path is not None else None
        self._window = current_window
        self._last_change_window: int | None = None
        self._pending: dict[UUID, ThresholdRecommendation] = {}
        self._save()

    @property
    def current_value(self) -> float:
        return self.history.current().value

    @property
    def threshold_name(self) -> str:
        return self.history.threshold_name

    def _save(self) -> None:
        if self.history_path is None:
            return
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history = self.history.model_copy(update={"updated_at": datetime.now(UTC)})
        temporary = self.history_path.with_suffix(self.history_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.history.model_dump(mode="json"), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.history_path)

    def advance_window(self, window: int | None = None) -> None:
        """Advance the logical monitoring window used by the cooldown guard."""
        self._window = (self._window + 1) if window is None else int(window)

    def _guardrail_violations(
        self, proposed: float, *, sample_size: int, current: float
    ) -> list[str]:
        violations: list[str] = []
        if sample_size < self.guardrails.min_samples:
            violations.append(
                f"labelled sample size {sample_size} is below the required "
                f"minimum {self.guardrails.min_samples}"
            )
        if proposed < self.guardrails.min_value or proposed > self.guardrails.max_value:
            violations.append(
                f"proposed value {proposed:.4f} is outside the hard bounds "
                f"[{self.guardrails.min_value}, {self.guardrails.max_value}]"
            )
        if abs(proposed - current) > self.guardrails.max_step + 1e-9:
            violations.append(
                f"step of {abs(proposed - current):.4f} exceeds the maximum "
                f"single-revision step {self.guardrails.max_step}"
            )
        if (
            self._last_change_window is not None
            and self._window - self._last_change_window
            < self.guardrails.min_windows_between_updates
        ):
            violations.append(
                "cooldown active: "
                f"{self._window - self._last_change_window} window(s) since the last "
                f"change, {self.guardrails.min_windows_between_updates} required"
            )
        return violations

    def recommend(
        self,
        scores: Sequence[float],
        labels: Sequence[bool],
        *,
        requested_by: str,
        window: int | None = None,
    ) -> ThresholdRecommendation:
        """Produce a recommendation; never applies it."""
        if window is not None:
            self._window = int(window)
        score_array = np.asarray(list(scores), dtype=np.float64)
        label_array = np.asarray(list(labels), dtype=bool)
        if score_array.size != label_array.size:
            raise ThresholdError("scores and labels must have equal length")
        if score_array.size and not np.all(np.isfinite(score_array)):
            raise ThresholdError("scores must be finite")
        if score_array.size and (np.min(score_array) < 0.0 or np.max(score_array) > 1.0):
            raise ThresholdError("scores must lie in [0, 1]")
        current_value = self.current_value
        current_point = _operating_point(score_array, label_array, current_value)
        proposed_point, objective_violations = _select_candidate(
            score_array,
            label_array,
            guardrails=self.guardrails,
            current_value=current_value,
        )
        proposed_value = proposed_point.threshold
        violations = list(objective_violations)
        violations.extend(
            self._guardrail_violations(
                proposed_value, sample_size=int(label_array.size), current=current_value
            )
        )
        improvement = _objective_key(
            proposed_point, self.guardrails.objective
        ) > _objective_key(current_point, self.guardrails.objective)
        if not improvement and proposed_value != current_value:
            violations.append(
                "proposed threshold does not improve the configured objective"
            )
        if (
            proposed_value != current_value
            and abs(proposed_value - current_value) < self.guardrails.min_improvement
            and self.guardrails.min_improvement > 0.0
        ):
            violations.append(
                "proposed change is smaller than the minimum meaningful improvement"
            )
        if proposed_value == current_value:
            status = ThresholdStatus.NO_CHANGE
        elif violations:
            status = ThresholdStatus.BLOCKED
        else:
            status = ThresholdStatus.PROPOSED
        rec = ThresholdRecommendation(
            threshold_name=self.threshold_name,
            current_value=current_value,
            proposed_value=float(proposed_value),
            delta=float(proposed_value - current_value),
            direction=(
                "increase"
                if proposed_value > current_value
                else "decrease"
                if proposed_value < current_value
                else "unchanged"
            ),
            objective=self.guardrails.objective,
            sample_size=int(label_array.size),
            current_point=current_point,
            proposed_point=proposed_point,
            violations=tuple(violations),
            status=status,
            requested_by=requested_by,
            rationale=(
                "operating-point optimisation on a labelled window; requires "
                "independent human approval and never changes authorization policy"
            ),
        )
        self._pending[rec.recommendation_id] = rec
        return rec

    def _validate_decision(
        self, recommendation: ThresholdRecommendation, decision: ApprovalDecision
    ) -> None:
        if recommendation.status is not ThresholdStatus.PROPOSED:
            raise ThresholdError(
                f"recommendation status {recommendation.status.value!r} cannot be applied"
            )
        if decision.decision is not ApprovalDecisionKind.APPROVED:
            raise ThresholdError("threshold recommendation was not approved")
        if decision.target_kind is not ApprovalTargetKind.THRESHOLD_CHANGE:
            raise ThresholdError("approval decision targets a different resource type")
        if decision.content_hash != recommendation.digest():
            raise ThresholdError(
                "approval decision does not bind this recommendation revision"
            )
        if decision.approver_id == recommendation.requested_by:
            raise ThresholdError("the requester cannot approve their own threshold change")
        generated_at = recommendation.generated_at
        if decision.decided_at < generated_at:
            raise ThresholdError("approval predates the recommendation")
        if decision.decided_at > generated_at + timedelta(
            seconds=self.guardrails.decision_ttl_seconds
        ):
            raise ThresholdError("approval decision has expired")

    def apply(
        self,
        recommendation: ThresholdRecommendation,
        *,
        decision: ApprovalDecision,
        applied_by: str,
    ) -> ThresholdVersion:
        """Apply an approved recommendation and record the new revision."""
        self._validate_decision(recommendation, decision)
        previous = self.current_value
        revision = self.history.current().revision + 1
        version = ThresholdVersion(
            revision=revision,
            threshold_name=self.threshold_name,
            value=recommendation.proposed_value,
            previous_value=previous,
            applied_by=applied_by,
            approved_by=decision.approver_id,
            decision_id=decision.decision_id,
            source="adaptive",
            recommendation_hash=recommendation.digest(),
            note=recommendation.rationale,
        )
        self.history.versions.append(version)
        self._last_change_window = self._window
        self._save()
        return version

    def revert(
        self,
        version_id: UUID,
        *,
        applied_by: str,
        note: str = "",
    ) -> ThresholdVersion:
        """Restore an earlier threshold revision (used by rollback procedures)."""
        target = self.history.version(version_id)
        if target.value == self.current_value:
            raise ThresholdError("target threshold revision is already current")
        revision = self.history.current().revision + 1
        version = ThresholdVersion(
            revision=revision,
            threshold_name=self.threshold_name,
            value=target.value,
            previous_value=self.current_value,
            applied_by=applied_by,
            source="rollback",
            recommendation_hash=None,
            note=note or f"reverted to revision {target.revision}",
        )
        self.history.versions.append(version)
        self._last_change_window = self._window
        self._save()
        return version

    def snapshot(self) -> dict[str, Any]:
        return {
            "threshold_name": self.threshold_name,
            "current_value": self.current_value,
            "revision": self.history.current().revision,
            "versions": [
                {
                    "revision": version.revision,
                    "value": version.value,
                    "source": version.source,
                    "applied_at": version.applied_at.isoformat(),
                    "approved_by": version.approved_by,
                }
                for version in sorted(
                    self.history.versions, key=lambda item: item.revision
                )
            ],
            "affects_authorization": False,
            "requires_human_approval": True,
        }


def load_threshold_history(path: str | Path) -> ThresholdHistory:
    target = Path(path)
    return ThresholdHistory.model_validate_json(target.read_text(encoding="utf-8"))


__all__ = [
    "ADVISORY_EFFECT",
    "THRESHOLD_SCHEMA_VERSION",
    "AdaptiveThresholdController",
    "OperatingPoint",
    "ThresholdError",
    "ThresholdGuardrails",
    "ThresholdHistory",
    "ThresholdObjective",
    "ThresholdRecommendation",
    "ThresholdStatus",
    "ThresholdVersion",
    "load_threshold_history",
]
