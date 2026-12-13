"""Behavioral Analysis Agent.

The agent converts label-free behavioural deviations into an advisory risk
assessment. Deviations are relative to a stated baseline; the agent does not
assert intent and cannot grant, deny or change a permission.
"""
from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel

from ml_engine.multi_agent.agent_base import BaseAssessmentAgent
from ml_engine.multi_agent.contracts import (
    AgentAssessment,
    AgentContext,
    AgentEvidence,
    AgentRole,
    AgentStatus,
    BehaviorInput,
    EvidenceDirection,
    ValueBucket,
    sanitize_code,
    sanitize_text,
)


def _bucket(value: float) -> ValueBucket:
    if value < 1.0:
        return ValueBucket.LOW
    if value < 2.5:
        return ValueBucket.TYPICAL
    return ValueBucket.HIGH


class BehaviorAnalysisAgent(BaseAssessmentAgent):
    """Advisory behavioural deviation scorer with consistency-aware confidence."""

    role = AgentRole.BEHAVIOR

    def _evaluate(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        if not isinstance(request, BehaviorInput):
            return self.failure(
                request,
                context,
                AgentStatus.INVALID,
                reasons=("behavior_input_type_mismatch",),
            )
        if not request.signals:
            return self.failure(
                request,
                context,
                AgentStatus.UNAVAILABLE,
                reasons=("no_behavior_evidence",),
            )
        weighted_positive = 0.0
        total_weight = 0.0
        positive_values: list[float] = []
        for signal in request.signals:
            weight = max(0.01, float(signal.weight) * float(signal.confidence))
            positive = max(0.0, float(signal.deviation))
            weighted_positive += positive * weight
            total_weight += weight
            positive_values.append(positive)
        mean_positive = weighted_positive / total_weight if total_weight else 0.0
        peak = max(positive_values) if positive_values else 0.0
        mean_component = 1.0 - math.exp(-mean_positive / 2.0)
        peak_component = 1.0 - math.exp(-peak / 2.0)
        risk = max(0.0, min(1.0, 0.65 * mean_component + 0.35 * peak_component))
        average = sum(positive_values) / len(positive_values)
        variance = (
            sum((value - average) ** 2 for value in positive_values)
            / len(positive_values)
        )
        spread = math.sqrt(variance)
        consistency = 1.0 - min(1.0, spread / (average + 1.0))
        mean_confidence = sum(
            float(signal.confidence) for signal in request.signals
        ) / len(request.signals)
        confidence = min(
            0.97,
            0.32
            + 0.07 * len(request.signals)
            + 0.22 * consistency
            + 0.22 * mean_confidence,
        )
        evidence: list[AgentEvidence] = []
        denominator = sum(positive_values) or 1.0
        ranked = sorted(
            request.signals,
            key=lambda signal: (-max(0.0, signal.deviation), signal.signal),
        )
        for index, signal in enumerate(ranked[: context.max_evidence], start=1):
            positive = max(0.0, float(signal.deviation))
            direction = (
                EvidenceDirection.INCREASES
                if positive >= 0.5
                else (
                    EvidenceDirection.DECREASES
                    if signal.deviation < -0.5
                    else EvidenceDirection.NEUTRAL
                )
            )
            evidence.append(
                AgentEvidence(
                    evidence_id=f"behavior-{index}",
                    label=sanitize_code(signal.signal, fallback="behavior_signal"),
                    contribution=positive / denominator,
                    direction=direction,
                    bucket=_bucket(positive),
                    description=sanitize_text(
                        signal.description, max_length=160
                    ),
                )
            )
        reasons: list[str] = []
        if peak >= 3.0:
            reasons.append("strong_deviation")
        if len(request.signals) >= 3:
            reasons.append("multiple_signals")
        if consistency < 0.5:
            reasons.append("inconsistent_signals")
        if risk >= self.config.high_threshold:
            reasons.append("high_risk_threshold")
        if confidence < self.config.min_confidence:
            reasons.append("low_confidence")
        return self.ok(
            request,
            context,
            risk=risk,
            confidence=confidence,
            evidence=tuple(evidence),
            reasons=tuple(reasons),
        )


def behavior_agent_info() -> dict[str, Any]:
    """Describe the default behavioural agent for integration discovery."""
    return {
        "role": AgentRole.BEHAVIOR.value,
        "entry_point": "BehaviorAnalysisAgent",
        "inputs": ["deviation", "confidence", "weight", "baseline_id"],
        "advisory": True,
        "authorization_effect": "none",
        "can_block": False,
        "can_execute_tools": False,
        "can_modify_policy": False,
    }
