"""Threat Detection Agent.

The agent combines minimized threat signals into an advisory risk assessment.
It never sees another agent's output, never reads a ground-truth label and
never grants, denies or changes a permission.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ml_engine.multi_agent.agent_base import BaseAssessmentAgent
from ml_engine.multi_agent.contracts import (
    AgentAssessment,
    AgentContext,
    AgentEvidence,
    AgentRole,
    AgentStatus,
    EvidenceDirection,
    ThreatInput,
    ValueBucket,
    sanitize_code,
    sanitize_text,
)


def _bucket(value: float) -> ValueBucket:
    if value < 0.35:
        return ValueBucket.LOW
    if value < 0.70:
        return ValueBucket.TYPICAL
    return ValueBucket.HIGH


class ThreatDetectionAgent(BaseAssessmentAgent):
    """Advisory threat ensemble over minimized detector signals."""

    role = AgentRole.THREAT

    def _evaluate(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        if not isinstance(request, ThreatInput):
            return self.failure(
                request,
                context,
                AgentStatus.INVALID,
                reasons=("threat_input_type_mismatch",),
            )
        items: list[tuple[float, float, str, str, EvidenceDirection]] = []
        for signal in request.signals:
            items.append(
                (
                    float(signal.severity),
                    max(0.05, float(signal.confidence)),
                    sanitize_code(signal.code, fallback="threat_signal"),
                    sanitize_text(signal.description, max_length=160),
                    EvidenceDirection.INCREASES
                    if signal.severity >= 0.5
                    else EvidenceDirection.NEUTRAL,
                )
            )
        if request.prompt_injection_score is not None:
            items.append(
                (
                    float(request.prompt_injection_score),
                    0.85,
                    "prompt_injection_score",
                    "Prompt-injection detector score.",
                    EvidenceDirection.INCREASES,
                )
            )
        if request.malware_score is not None:
            items.append(
                (
                    float(request.malware_score),
                    0.90,
                    "malware_score",
                    "Malware classifier score.",
                    EvidenceDirection.INCREASES,
                )
            )
        if request.known_indicator:
            items.append(
                (
                    0.95,
                    1.0,
                    "known_indicator",
                    "A verified threat indicator matched this case.",
                    EvidenceDirection.INCREASES,
                )
            )
        if not items:
            return self.failure(
                request,
                context,
                AgentStatus.UNAVAILABLE,
                reasons=("no_threat_evidence",),
            )
        total_weight = sum(weight for _, weight, _, _, _ in items)
        weighted = sum(value * weight for value, weight, _, _, _ in items)
        mean = weighted / total_weight
        peak = max(value for value, _, _, _, _ in items)
        risk = max(0.0, min(1.0, 0.70 * mean + 0.30 * peak))
        if request.known_indicator:
            risk = max(risk, 0.90)
        source_count = request.source_count()
        mean_confidence = sum(weight for _, weight, _, _, _ in items) / len(items)
        confidence = min(
            0.98,
            0.30
            + 0.07 * len(items)
            + 0.12 * min(1.0, source_count / 3.0)
            + 0.25 * mean_confidence,
        )
        evidence: list[AgentEvidence] = []
        denominator = sum(value * weight for value, weight, _, _, _ in items) or 1.0
        for index, (value, weight, label, description, direction) in enumerate(
            sorted(items, key=lambda item: (-(item[0] * item[1]), item[2]))[
                : context.max_evidence
            ],
            start=1,
        ):
            evidence.append(
                AgentEvidence(
                    evidence_id=f"threat-{index}",
                    label=label,
                    contribution=(value * weight) / denominator,
                    direction=direction,
                    bucket=_bucket(value),
                    description=description,
                )
            )
        reasons: list[str] = []
        if request.known_indicator:
            reasons.append("known_indicator")
        if peak >= 0.75:
            reasons.append("high_severity_signal")
        if source_count >= 2:
            reasons.append("multiple_sources")
        if request.prompt_injection_score is not None:
            reasons.append("prompt_injection_score")
        if request.malware_score is not None:
            reasons.append("malware_score")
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


def threat_agent_info() -> dict[str, Any]:
    """Describe the default threat agent for integration discovery."""
    return {
        "role": AgentRole.THREAT.value,
        "entry_point": "ThreatDetectionAgent",
        "inputs": ["severity", "confidence", "source", "known_indicator"],
        "advisory": True,
        "authorization_effect": "none",
        "can_block": False,
        "can_execute_tools": False,
        "can_modify_policy": False,
    }
