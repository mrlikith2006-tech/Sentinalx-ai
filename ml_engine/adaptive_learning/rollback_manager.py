"""Fail-safe model rollback with an approval gate.

Rollback restores a *previously approved* champion. It never promotes a
candidate and never changes an authorization policy, so it is the one lifecycle
step that can be pre-authorised by an operator. Even then the mechanism is
conservative:

* the restore target must be the most recent retired champion, not a candidate,
  an evaluated challenger or a rejected version;
* the source must still be the current champion at execution time, otherwise
  the decision is stale and is refused;
* automatic restore is **disabled by default**. A deployment that enables it is
  explicitly accepting that monitoring evidence may restore an old, already
  approved artifact. Without that setting, an approval decision bound to the
  rollback evidence is required;
* every execution writes one hash-chained history event and returns a record an
  operator can audit.

Threshold revisions can be restored at the same time, through the threshold
controller's own revision history.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.adaptive_learning.adaptive_threshold import AdaptiveThresholdController
from ml_engine.adaptive_learning.drift_detector import (
    DriftConclusion,
    DriftReport,
    PerformanceSnapshot,
)
from ml_engine.adaptive_learning.model_update import (
    ApprovalDecision,
    ApprovalDecisionKind,
    ApprovalTargetKind,
    LifecycleError,
    ModelHistoryStore,
    VersionStatus,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

ROLLBACK_SCHEMA_VERSION = "1.0.0"
ADVISORY_EFFECT = "none"


class RollbackDenied(LifecycleError):
    """A restore was refused; the current champion is unchanged."""

    def __init__(self, message: str, *, code: str = "rollback_denied") -> None:
        super().__init__(message, code=code)


class RollbackReason(str, Enum):
    PERFORMANCE_DEGRADATION = "performance_degradation"
    SAFETY_GUARDRAIL_BREACH = "safety_guardrail_breach"
    CONFIRMED_CONCEPT_DRIFT = "confirmed_concept_drift"
    MONITORING_UNAVAILABLE = "monitoring_unavailable"
    MANUAL = "manual"


class RollbackPolicy(BaseModel):
    """Pre-registered rollback triggers and restore authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_labeled_samples: int = Field(default=100, ge=10)
    min_macro_f1_drop: float = Field(default=0.05, ge=0.0, le=1.0)
    max_false_positive_rate: float = Field(default=0.10, gt=0.0, le=1.0)
    min_consecutive_windows: int = Field(default=2, ge=1, le=100)
    allow_automatic_restore: bool = False
    restorable_status: Literal["retired"] = "retired"

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class RollbackSignal(BaseModel):
    """One measured reason to restore the previous champion."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reason: RollbackReason
    detail: str = Field(min_length=1, max_length=1024)
    observed_macro_f1: float | None = None
    reference_macro_f1: float | None = None
    macro_f1_drop: float | None = None
    false_positive_rate: float | None = None
    degradation_streak: int = Field(default=0, ge=0)


class RollbackDecision(BaseModel):
    """Advisory restore decision with its full evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: UUID = Field(default_factory=uuid4)
    model_id: str
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    from_version: str | None
    to_version: str | None
    reason: RollbackReason
    automatic: bool
    required_approval: bool
    allowed: bool
    signals: tuple[RollbackSignal, ...] = ()
    blocking_reasons: tuple[str, ...] = ()
    policy_hash: str
    evidence_hash: str

    @model_validator(mode="after")
    def _allowed_consistency(self) -> RollbackDecision:
        if self.allowed and self.blocking_reasons:
            raise ValueError("an allowed decision cannot carry blocking reasons")
        return self

    def summary(self) -> dict[str, Any]:
        return {
            "decision_id": str(self.decision_id),
            "model_id": self.model_id,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "reason": self.reason.value,
            "automatic": self.automatic,
            "required_approval": self.required_approval,
            "allowed": self.allowed,
            "blocking_reasons": list(self.blocking_reasons),
        }


class RollbackRecord(BaseModel):
    """Proof that a restore was executed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID
    model_id: str
    restored_version: str
    previous_version: str
    performed_by: str
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    reason: RollbackReason
    threshold_revision_restored: str | None = None
    audit_event_sequence: int
    advisory: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> RollbackRecord:
        if self.advisory is not True:
            raise ValueError("rollback records are advisory")
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("rollback cannot affect authorization")
        return self


def _signals_from_performance(
    performance: PerformanceSnapshot | None, policy: RollbackPolicy
) -> list[RollbackSignal]:
    if performance is None or performance.n_labeled < policy.min_labeled_samples:
        return []
    signals: list[RollbackSignal] = []
    if (
        performance.degraded
        and performance.degradation_streak >= policy.min_consecutive_windows
        and performance.macro_f1_delta is not None
        and performance.macro_f1_delta <= -policy.min_macro_f1_drop
    ):
        signals.append(
            RollbackSignal(
                reason=RollbackReason.PERFORMANCE_DEGRADATION,
                detail=(
                    "macro-F1 degraded by "
                    f"{abs(performance.macro_f1_delta):.4f} across "
                    f"{performance.degradation_streak} windows"
                ),
                observed_macro_f1=performance.macro_f1,
                reference_macro_f1=performance.reference_macro_f1,
                macro_f1_drop=abs(performance.macro_f1_delta),
                false_positive_rate=performance.false_positive_rate_macro,
                degradation_streak=performance.degradation_streak,
            )
        )
    if (
        performance.false_positive_rate_macro is not None
        and performance.false_positive_rate_macro > policy.max_false_positive_rate
    ):
        signals.append(
            RollbackSignal(
                reason=RollbackReason.SAFETY_GUARDRAIL_BREACH,
                detail=(
                    "false-positive rate "
                    f"{performance.false_positive_rate_macro:.4f} exceeds the "
                    f"policy ceiling {policy.max_false_positive_rate}"
                ),
                observed_macro_f1=performance.macro_f1,
                reference_macro_f1=performance.reference_macro_f1,
                false_positive_rate=performance.false_positive_rate_macro,
                degradation_streak=performance.degradation_streak,
            )
        )
    return signals


def _signals_from_drift(
    report: DriftReport | None, policy: RollbackPolicy
) -> list[RollbackSignal]:
    if report is None:
        return []
    if report.conclusion is not DriftConclusion.CONFIRMED_CONCEPT_DRIFT:
        return []
    performance = report.performance
    if performance is None or performance.n_labeled < policy.min_labeled_samples:
        return []
    if performance.degradation_streak < policy.min_consecutive_windows:
        return []
    return [
        RollbackSignal(
            reason=RollbackReason.CONFIRMED_CONCEPT_DRIFT,
            detail=(
                "concept drift confirmed with labelled degradation over "
                f"{performance.degradation_streak} windows"
            ),
            observed_macro_f1=performance.macro_f1,
            reference_macro_f1=performance.reference_macro_f1,
            macro_f1_drop=(
                abs(performance.macro_f1_delta)
                if performance.macro_f1_delta is not None
                else None
            ),
            false_positive_rate=performance.false_positive_rate_macro,
            degradation_streak=performance.degradation_streak,
        )
    ]


class RollbackManager:
    """Evaluate and execute restores of a previously approved champion."""

    def __init__(
        self,
        *,
        history: ModelHistoryStore,
        policy: RollbackPolicy | None = None,
        threshold_controller: AdaptiveThresholdController | None = None,
    ) -> None:
        self.history = history
        self.policy = policy or RollbackPolicy()
        self.threshold_controller = threshold_controller

    def evaluate(
        self,
        *,
        model_id: str,
        performance: PerformanceSnapshot | None = None,
        drift_report: DriftReport | None = None,
        monitoring_available: bool = True,
        manual_reason: RollbackReason | None = None,
    ) -> RollbackDecision:
        current = self.history.champion(model_id)
        target = self.history.previous_champion(model_id)
        signals: list[RollbackSignal] = []
        blocking: list[str] = []
        if current is None:
            blocking.append("no champion is recorded for this model")
        if target is None:
            blocking.append("no previously approved champion is available to restore")
        elif target.status is not VersionStatus.RETIRED:
            blocking.append(
                "rollback target is not a retired champion and cannot be restored"
            )
        elif target.artifact_hash == (current.artifact_hash if current else None):
            blocking.append("rollback target is identical to the current champion")
        if not monitoring_available:
            signals.append(
                RollbackSignal(
                    reason=RollbackReason.MONITORING_UNAVAILABLE,
                    detail=(
                        "monitoring is unavailable, so degradation cannot be "
                        "established from telemetry"
                    ),
                )
            )
            if manual_reason is None:
                blocking.append(
                    "monitoring is unavailable; an attributed manual rollback "
                    "decision is required"
                )
        signals.extend(_signals_from_performance(performance, self.policy))
        signals.extend(_signals_from_drift(drift_report, self.policy))
        if manual_reason is not None:
            signals = [
                signal for signal in signals if signal.reason is manual_reason
            ] or [
                RollbackSignal(
                    reason=manual_reason,
                    detail="manual restore requested and attributed by an operator",
                )
            ]
        reason = (
            manual_reason
            if manual_reason is not None
            else signals[0].reason
            if signals
            else RollbackReason.MANUAL
        )
        automatic = manual_reason is None
        # Approval is required unless the policy explicitly authorises automatic
        # restore. This is the enforcement rule, so the reported flag cannot
        # disagree with what execute() checks.
        required_approval = not self.policy.allow_automatic_restore
        allowed = not blocking and bool(signals)
        evidence = {
            "model_id": model_id,
            "from_version": current.version if current else None,
            "to_version": target.version if target else None,
            "reason": reason.value,
            "signals": [signal.model_dump(mode="json") for signal in signals],
            "policy_hash": self.policy.fingerprint(),
        }
        return RollbackDecision(
            model_id=model_id,
            from_version=current.version if current else None,
            to_version=target.version if target else None,
            reason=reason,
            automatic=automatic,
            required_approval=required_approval,
            allowed=allowed,
            signals=tuple(signals),
            blocking_reasons=tuple(blocking)
            + (() if signals else ("no rollback signal exceeded policy",)),
            policy_hash=self.policy.fingerprint(),
            evidence_hash=sha256_bytes(canonical_json(evidence)),
        )

    def _validate_approval(
        self, decision: RollbackDecision, approval: ApprovalDecision | None
    ) -> None:
        if not decision.required_approval:
            return
        if approval is None:
            raise RollbackDenied(
                "automatic restore is disabled; a human approval decision bound to "
                "the rollback evidence is required",
                code="rollback_approval_missing",
            )
        if approval.target_kind is not ApprovalTargetKind.ROLLBACK:
            raise RollbackDenied(
                "approval does not target a rollback", code="rollback_approval_target"
            )
        if approval.decision is not ApprovalDecisionKind.APPROVED:
            raise RollbackDenied(
                "rollback was not approved", code="rollback_rejected"
            )
        if approval.content_hash != decision.evidence_hash:
            raise RollbackDenied(
                "approval does not bind this rollback evidence",
                code="rollback_approval_hash",
            )

    def execute(
        self,
        decision: RollbackDecision,
        *,
        performed_by: str,
        approval: ApprovalDecision | None = None,
        threshold_version_id: UUID | None = None,
    ) -> RollbackRecord:
        """Restore the previous approved champion, or refuse without changing state."""
        if not decision.allowed:
            raise RollbackDenied(
                "rollback decision is not allowed: "
                + "; ".join(decision.blocking_reasons),
                code="rollback_not_allowed",
            )
        self._validate_approval(decision, approval)
        current = self.history.champion(decision.model_id)
        if current is None or current.version != decision.from_version:
            raise RollbackDenied(
                "the champion changed after the rollback decision was made",
                code="rollback_stale",
            )
        if decision.to_version is None:
            raise RollbackDenied(
                "no restore target is recorded", code="rollback_target_missing"
            )
        restored = self.history.rollback(
            decision.model_id,
            from_version=decision.from_version,
            to_version=decision.to_version,
            performed_by=performed_by,
            reason=f"{decision.reason.value}: "
            + "; ".join(signal.detail for signal in decision.signals),
        )
        threshold_revision: str | None = None
        if self.threshold_controller is not None and threshold_version_id is not None:
            version = self.threshold_controller.revert(
                threshold_version_id,
                applied_by=performed_by,
                note=f"rollback alongside model v{restored.version}",
            )
            threshold_revision = str(version.revision)
        return RollbackRecord(
            decision_id=decision.decision_id,
            model_id=decision.model_id,
            restored_version=restored.version,
            previous_version=decision.from_version,
            performed_by=performed_by,
            reason=decision.reason,
            threshold_revision_restored=threshold_revision,
            audit_event_sequence=self.history.document.events[-1].sequence,
        )


def rollback_report(
    *, decision: RollbackDecision, record: RollbackRecord | None
) -> dict[str, Any]:
    """Bounded JSON summary for experiment reports and monitoring dashboards."""
    return {
        "decision": decision.summary(),
        "executed": record is not None,
        "record": record.model_dump(mode="json") if record is not None else None,
        "advisory": True,
        "authorization_effect": ADVISORY_EFFECT,
    }


def write_rollback_record(path: str | Path, record: RollbackRecord) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(record.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


__all__ = [
    "ROLLBACK_SCHEMA_VERSION",
    "RollbackDecision",
    "RollbackDenied",
    "RollbackManager",
    "RollbackPolicy",
    "RollbackReason",
    "RollbackRecord",
    "RollbackSignal",
    "rollback_report",
    "write_rollback_record",
]
