"""Graph Risk Analysis Agent.

The agent consumes a graph risk report's node, relationship and anomaly scores.
It is synthetic-only, advisory and cannot change a permission. Raw graph
features are never accepted or exposed.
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
    GraphRiskInput,
    ValueBucket,
    sanitize_code,
    sanitize_text,
)


def _bucket(value: float) -> ValueBucket:
    if value < 0.35:
        return ValueBucket.LOW
    if value < 0.75:
        return ValueBucket.TYPICAL
    return ValueBucket.HIGH


class GraphRiskAnalysisAgent(BaseAssessmentAgent):
    """Advisory graph risk fusion over node, edge and anomaly evidence."""

    role = AgentRole.GRAPH

    def _evaluate(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        if not isinstance(request, GraphRiskInput):
            return self.failure(
                request,
                context,
                AgentStatus.INVALID,
                reasons=("graph_input_type_mismatch",),
            )
        nodes = sorted(
            request.nodes, key=lambda node: (-node.risk_score, node.node_id)
        )
        if not nodes and request.graph_anomaly_score <= 0.0:
            return self.failure(
                request,
                context,
                AgentStatus.UNAVAILABLE,
                reasons=("no_graph_evidence",),
            )
        top = nodes[:3]
        max_node = top[0].risk_score if top else 0.0
        mean_top = (
            sum(node.risk_score for node in top) / len(top) if top else 0.0
        )
        anomaly = float(request.graph_anomaly_score)
        risk = max(
            0.0,
            min(1.0, 0.60 * max_node + 0.20 * mean_top + 0.20 * anomaly),
        )
        if top:
            mean_confidence = sum(node.confidence for node in top) / len(top)
            coverage_factor = 0.55 + 0.15 * min(3, len(top))
            confidence = min(
                0.96,
                mean_confidence * coverage_factor
                + (0.08 if anomaly >= 0.5 else 0.0),
            )
        else:
            confidence = min(0.55, 0.45 * anomaly + 0.10)
        evidence: list[AgentEvidence] = []
        denominator = (
            sum(node.risk_score * node.confidence for node in top)
            + anomaly
            or 1.0
        )
        for index, node in enumerate(top[: context.max_evidence], start=1):
            evidence.append(
                AgentEvidence(
                    evidence_id=f"graph-node-{index}",
                    label=sanitize_code(node.node_id, fallback="graph_node"),
                    contribution=(node.risk_score * node.confidence) / denominator,
                    direction=(
                        EvidenceDirection.INCREASES
                        if node.risk_score >= 0.5
                        else EvidenceDirection.NEUTRAL
                    ),
                    bucket=_bucket(node.risk_score),
                    description=(
                        f"Node risk label {sanitize_code(node.risk_label, fallback='UNKNOWN')}."
                    ),
                )
            )
            for contributor in node.contributors:
                if len(evidence) >= context.max_evidence:
                    break
                evidence.append(
                    AgentEvidence(
                        evidence_id=f"graph-contributor-{index}-{len(evidence)}",
                        label=sanitize_code(
                            contributor.name, fallback="graph_contributor"
                        ),
                        contribution=max(0.0, contributor.contribution) / denominator,
                        direction=contributor.direction,
                        bucket=ValueBucket.UNKNOWN,
                        description=sanitize_text(
                            contributor.description, max_length=160
                        ),
                    )
                )
        if anomaly > 0.0:
            evidence.append(
                AgentEvidence(
                    evidence_id="graph-anomaly",
                    label="graph_anomaly_score",
                    contribution=anomaly / denominator,
                    direction=(
                        EvidenceDirection.INCREASES
                        if anomaly >= 0.5
                        else EvidenceDirection.NEUTRAL
                    ),
                    bucket=_bucket(anomaly),
                    description="Unsupervised graph anomaly score.",
                )
            )
        if request.relationships:
            peak_edge = max(
                request.relationships, key=lambda edge: edge.risk_score
            )
            evidence.append(
                AgentEvidence(
                    evidence_id="graph-relationship",
                    label=sanitize_code(
                        f"relationship_{peak_edge.edge_type}",
                        fallback="graph_relationship",
                    ),
                    contribution=(
                        peak_edge.risk_score * peak_edge.confidence / denominator
                    ),
                    direction=(
                        EvidenceDirection.INCREASES
                        if peak_edge.risk_score >= 0.5
                        else EvidenceDirection.NEUTRAL
                    ),
                    bucket=_bucket(peak_edge.risk_score),
                    description="Highest-risk relationship in the snapshot.",
                )
            )
        reasons: list[str] = []
        if max_node >= self.config.high_threshold:
            reasons.append("high_risk_node")
        if anomaly >= 0.5:
            reasons.append("graph_anomaly")
        if request.relationships:
            reasons.append("relationship_evidence")
        if len(nodes) >= 3:
            reasons.append("multiple_nodes")
        if risk >= self.config.high_threshold:
            reasons.append("high_risk_threshold")
        if confidence < self.config.min_confidence:
            reasons.append("low_confidence")
        return self.ok(
            request,
            context,
            risk=risk,
            confidence=confidence,
            evidence=tuple(evidence[: context.max_evidence]),
            reasons=tuple(reasons),
        )


def graph_agent_info() -> dict[str, Any]:
    """Describe the default graph agent for integration discovery."""
    return {
        "role": AgentRole.GRAPH.value,
        "entry_point": "GraphRiskAnalysisAgent",
        "inputs": ["node_risk", "relationship_risk", "graph_anomaly_score"],
        "advisory": True,
        "authorization_effect": "none",
        "synthetic_only": True,
        "can_block": False,
        "can_execute_tools": False,
        "can_modify_policy": False,
    }
