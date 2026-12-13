"""Measured single-agent versus multi-agent defensive classification study.

The study generates one synthetic dataset, presents each agent with only its own
evidence slice, and compares three single-agent baselines with the collaborative
aggregator on identical cases. It also measures missing-agent and stale-evidence
handling, disagreement, latency and computational overhead.

The data and models are synthetic. Results describe this protocol, not
production security performance. Every method is advisory and none changes an
authorization decision.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.multi_agent.agent_base import AgentRuntimeConfig
from ml_engine.multi_agent.behavior_analysis_agent import BehaviorAnalysisAgent
from ml_engine.multi_agent.contracts import (
    ADVISORY_LIMITATIONS,
    AgentContext,
    AgentRole,
    AssessmentCase,
    BehaviorInput,
    BehaviorSignal,
    GraphNodeRisk,
    GraphRelationshipRisk,
    GraphRiskInput,
    InMemorySecurityEventPublisher,
    ThreatInput,
    ThreatSignal,
    content_hash,
)
from ml_engine.multi_agent.decision_aggregator import (
    AggregationConfig,
    DecisionAggregator,
)
from ml_engine.multi_agent.risk_analysis_agent import GraphRiskAnalysisAgent
from ml_engine.multi_agent.threat_detection_agent import ThreatDetectionAgent
from ml_engine.training.schema import canonical_json, sha256_bytes

EXPERIMENT_SCHEMA_VERSION = "1.0.0"
BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)
THRESHOLD = 0.50


class ExperimentError(RuntimeError):
    """The experiment cannot produce a defensible measurement."""


class ExperimentConfig(BaseModel):
    """Reproducible configuration for the synthetic comparison."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment_id: str = "multi-agent-v1"
    seed: int = Field(default=23, ge=0, le=2**32 - 1)
    n_cases: int = Field(default=400, ge=80, le=5_000)
    positive_rate: float = Field(default=0.45, gt=0.1, lt=0.9)
    signal_strength: float = Field(default=1.0, ge=0.0, le=3.0)
    noise: float = Field(default=0.8, ge=0.1, le=3.0)
    n_signals: int = Field(default=4, ge=2, le=8)
    graph_nodes: int = Field(default=5, ge=2, le=8)
    threat_weight: float = Field(default=0.40, gt=0.0, le=1.0)
    behavior_weight: float = Field(default=0.25, gt=0.0, le=1.0)
    graph_weight: float = Field(default=0.35, gt=0.0, le=1.0)
    min_coverage: float = Field(default=0.50, gt=0.0, le=1.0)
    review_coverage: float = Field(default=0.80, gt=0.0, le=1.0)
    disagreement_threshold: float = Field(default=0.35, gt=0.0, le=1.0)
    review_confidence_floor: float = Field(default=0.50, ge=0.0, le=1.0)
    max_age_seconds: float = Field(default=300.0, gt=0.0, le=86_400.0)
    agent_timeout_seconds: float = Field(default=0.50, gt=0.0, le=30.0)
    workflow_timeout_seconds: float = Field(default=2.0, gt=0.0, le=120.0)
    stale_offset_seconds: float = Field(default=900.0, gt=0.0, le=86_400.0)

    @classmethod
    def from_file(cls, path: str | Path) -> ExperimentConfig:
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def aggregation_config(self) -> AggregationConfig:
        return AggregationConfig(
            weights={
                AgentRole.THREAT: self.threat_weight,
                AgentRole.BEHAVIOR: self.behavior_weight,
                AgentRole.GRAPH: self.graph_weight,
            },
            min_coverage=self.min_coverage,
            review_coverage=self.review_coverage,
            disagreement_threshold=self.disagreement_threshold,
            review_confidence_floor=self.review_confidence_floor,
            max_age_seconds=self.max_age_seconds,
            agent_timeout_seconds=self.agent_timeout_seconds,
            workflow_timeout_seconds=self.workflow_timeout_seconds,
        )


@dataclass(frozen=True)
class SyntheticCase:
    case: AssessmentCase
    label: int


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    kind: str
    roles: tuple[AgentRole, ...]
    stale_role: AgentRole | None = None


SCENARIOS = (
    ScenarioSpec("threat_only", "single", (AgentRole.THREAT,)),
    ScenarioSpec("behavior_only", "single", (AgentRole.BEHAVIOR,)),
    ScenarioSpec("graph_only", "single", (AgentRole.GRAPH,)),
    ScenarioSpec(
        "multi_all", "multi", (AgentRole.THREAT, AgentRole.BEHAVIOR, AgentRole.GRAPH)
    ),
    ScenarioSpec("multi_no_graph", "multi", (AgentRole.THREAT, AgentRole.BEHAVIOR)),
    ScenarioSpec("multi_no_behavior", "multi", (AgentRole.THREAT, AgentRole.GRAPH)),
    ScenarioSpec("multi_no_threat", "multi", (AgentRole.BEHAVIOR, AgentRole.GRAPH)),
    ScenarioSpec(
        "multi_stale_graph",
        "multi",
        (AgentRole.THREAT, AgentRole.BEHAVIOR, AgentRole.GRAPH),
        stale_role=AgentRole.GRAPH,
    ),
)


@dataclass
class ScenarioResult:
    name: str
    kind: str
    labels: list[int]
    predictions: list[float | None]
    latencies_ms: list[float]
    agent_invocations: int
    messages: int
    review_count: int
    severe_disagreement_count: int
    max_delta_sum: float
    coverage_sum: float
    confidence_sum: float
    risk_sum: float
    scored_count: int
    wall_seconds: float
    event_count: int

    def summary(self, config: ExperimentConfig) -> dict[str, Any]:
        metrics = binary_metrics(self.labels, self.predictions)
        total = len(self.labels)
        return {
            "scenario": self.name,
            "kind": self.kind,
            "cases": total,
            "classification": metrics,
            "review_rate": self.review_count / total if total else 0.0,
            "severe_disagreement_rate": (
                self.severe_disagreement_count / total if total else 0.0
            ),
            "mean_max_pairwise_delta": (
                self.max_delta_sum / self.scored_count
                if self.scored_count
                else None
            ),
            "mean_coverage": self.coverage_sum / total if total else 0.0,
            "mean_confidence": self.confidence_sum / total if total else 0.0,
            "mean_risk": self.risk_sum / total if total else 0.0,
            "latency_ms": latency_summary(self.latencies_ms),
            "agent_invocations": self.agent_invocations,
            "agent_invocations_per_case": (
                self.agent_invocations / total if total else 0.0
            ),
            "messages": self.messages,
            "messages_per_case": self.messages / total if total else 0.0,
            "wall_seconds": self.wall_seconds,
            "events": self.event_count,
            "threshold": THRESHOLD,
            "config_fingerprint": config.aggregation_config().fingerprint(),
        }


def _uuid(seed: int, index: int, kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"sentinelai-multi-agent:{seed}:{index}:{kind}")


def generate_cases(config: ExperimentConfig) -> tuple[SyntheticCase, ...]:
    """Generate one label-free case per sample with a latent binary label."""
    rng = np.random.default_rng(config.seed)
    labels = rng.random(config.n_cases) < config.positive_rate
    cases: list[SyntheticCase] = []
    for index, positive in enumerate(labels):
        observed_at = BASE_TIME + timedelta(seconds=index)
        as_of = observed_at + timedelta(seconds=5)
        if positive:
            threat_mean = 0.55 + 0.25 * config.signal_strength
            behavior_mean = 1.1 + 1.5 * config.signal_strength
            graph_mean = 0.58 + 0.18 * config.signal_strength
        else:
            threat_mean = 0.55 - 0.25 * config.signal_strength
            behavior_mean = max(0.1, 1.1 - 0.5 * config.signal_strength)
            graph_mean = 0.58 - 0.25 * config.signal_strength
        threat_signals = tuple(
            ThreatSignal(
                code=f"signal_{signal_index}",
                severity=float(
                    np.clip(
                        rng.normal(threat_mean, 0.12 * config.noise),
                        0.0,
                        1.0,
                    )
                ),
                confidence=float(rng.uniform(0.65, 0.95)),
                source=f"source_{signal_index % 3}",
                description="Synthetic minimized threat signal.",
            )
            for signal_index in range(config.n_signals)
        )
        behavior_signals = tuple(
            BehaviorSignal(
                signal=f"behavior_{signal_index}",
                deviation=float(
                    max(
                        0.0,
                        rng.normal(
                            behavior_mean,
                            0.75 * config.noise,
                        ),
                    )
                ),
                confidence=float(rng.uniform(0.60, 0.92)),
                weight=float(rng.uniform(0.8, 1.2)),
                description="Synthetic behavioural deviation.",
            )
            for signal_index in range(config.n_signals)
        )
        graph_nodes = tuple(
            GraphNodeRisk(
                node_id=f"node_{node_index}",
                risk_score=float(
                    np.clip(
                        rng.beta(
                            (5.0 if positive else 2.0),
                            (2.0 if positive else 5.0),
                        )
                        + rng.normal(0.0, 0.06 * config.noise),
                        0.0,
                        1.0,
                    )
                ),
                confidence=float(rng.uniform(0.62, 0.92)),
                risk_label="SYNTHETIC",
                anomaly_score=float(rng.uniform(0.0, 1.0)),
            )
            for node_index in range(config.graph_nodes)
        )
        graph_relationships = tuple(
            GraphRelationshipRisk(
                edge_id=f"edge_{edge_index}",
                edge_type="synthetic_access",
                source_id=f"node_{edge_index % config.graph_nodes}",
                target_id=f"node_{(edge_index + 1) % config.graph_nodes}",
                risk_score=float(
                    np.clip(
                        rng.beta(
                            (4.0 if positive else 2.0),
                            (2.0 if positive else 4.0),
                        ),
                        0.0,
                        1.0,
                    )
                ),
                confidence=float(rng.uniform(0.60, 0.90)),
            )
            for edge_index in range(config.graph_nodes)
        )
        anomaly = float(
            np.clip(
                rng.beta(
                    (5.0 if positive else 2.0),
                    (2.0 if positive else 5.0),
                ),
                0.0,
                1.0,
            )
        )
        case = AssessmentCase(
            case_id=_uuid(config.seed, index, "case"),
            organization_id=_uuid(config.seed, index, "organization"),
            request_id=_uuid(config.seed, index, "request"),
            subject_ref=_uuid(config.seed, index, "subject"),
            as_of=as_of,
            threat=ThreatInput(observed_at=observed_at, signals=threat_signals),
            behavior=BehaviorInput(
                observed_at=observed_at, signals=behavior_signals
            ),
            graph=GraphRiskInput(
                observed_at=observed_at,
                snapshot_id=f"snapshot_{index}",
                nodes=graph_nodes,
                relationships=graph_relationships,
                graph_anomaly_score=anomaly,
            ),
        )
        cases.append(SyntheticCase(case=case, label=int(positive)))
    return tuple(cases)


def _agent_config(role: AgentRole, config: ExperimentConfig) -> AgentRuntimeConfig:
    return AgentRuntimeConfig(
        agent_id=f"{role.value}-agent",
        role=role,
        max_age_seconds=config.max_age_seconds,
        max_evidence=8,
    )


def _agents(config: ExperimentConfig) -> dict[AgentRole, Any]:
    return {
        AgentRole.THREAT: ThreatDetectionAgent(_agent_config(AgentRole.THREAT, config)),
        AgentRole.BEHAVIOR: BehaviorAnalysisAgent(
            _agent_config(AgentRole.BEHAVIOR, config)
        ),
        AgentRole.GRAPH: GraphRiskAnalysisAgent(
            _agent_config(AgentRole.GRAPH, config)
        ),
    }


def _context(
    case: AssessmentCase, config: ExperimentConfig, workflow_id: UUID
) -> AgentContext:
    return AgentContext(
        workflow_id=workflow_id,
        case_id=case.case_id,
        as_of=case.as_of,
        timeout_seconds=config.agent_timeout_seconds,
        max_age_seconds=config.max_age_seconds,
        max_evidence=8,
    )


def _prediction_from_agent(assessment: Any) -> float | None:
    if (
        assessment.status.value == "ok"
        and assessment.label.value != "UNKNOWN"
        and assessment.risk_score is not None
    ):
        return float(assessment.risk_score)
    return None


def _prediction_from_aggregate(assessment: Any) -> float | None:
    if (
        assessment.evidence_sufficient
        and assessment.label.value != "UNKNOWN"
        and assessment.risk_score is not None
    ):
        return float(assessment.risk_score)
    return None


async def _run_single(
    name: str,
    role: AgentRole,
    cases: Sequence[SyntheticCase],
    config: ExperimentConfig,
) -> ScenarioResult:
    agent = _agents(config)[role]
    await agent.start()
    labels: list[int] = []
    predictions: list[float | None] = []
    latencies: list[float] = []
    risks = 0.0
    try:
        for item in cases:
            request = item.case.input_for(role)
            if request is None:
                raise ExperimentError("single-agent scenario has no input")
            started = time.perf_counter()
            assessment = await agent.assess(
                request, _context(item.case, config, item.case.case_id)
            )
            latencies.append(max(0.0, (time.perf_counter() - started) * 1_000.0))
            labels.append(item.label)
            predictions.append(_prediction_from_agent(assessment))
            risks += assessment.risk_score or 0.0
    finally:
        await agent.stop()
    total = len(labels)
    return ScenarioResult(
        name=name,
        kind="single",
        labels=labels,
        predictions=predictions,
        latencies_ms=latencies,
        agent_invocations=total,
        messages=total,
        review_count=sum(
            1
            for prediction in predictions
            if prediction is None or prediction >= THRESHOLD
        ),
        severe_disagreement_count=0,
        max_delta_sum=0.0,
        coverage_sum=float(total),
        confidence_sum=0.0,
        risk_sum=risks,
        scored_count=sum(1 for item in predictions if item is not None),
        wall_seconds=0.0,
        event_count=0,
    )


async def _run_multi(
    name: str,
    roles: tuple[AgentRole, ...],
    cases: Sequence[SyntheticCase],
    config: ExperimentConfig,
    *,
    stale_role: AgentRole | None = None,
) -> ScenarioResult:
    agents = _agents(config)
    selected = {role: agents[role] for role in roles}
    publisher = InMemorySecurityEventPublisher()
    aggregator = DecisionAggregator(
        selected,
        config=config.aggregation_config(),
        publisher=publisher,
    )
    await aggregator.start()
    labels: list[int] = []
    predictions: list[float | None] = []
    latencies: list[float] = []
    review_count = severe_count = scored = 0
    max_delta_sum = coverage_sum = confidence_sum = risk_sum = 0.0
    started_wall = time.perf_counter()
    try:
        for item in cases:
            case = item.case
            if stale_role is not None:
                stale_time = case.as_of - timedelta(
                    seconds=config.max_age_seconds + config.stale_offset_seconds
                )
                if stale_role is AgentRole.GRAPH and case.graph is not None:
                    case = case.model_copy(
                        update={
                            "graph": case.graph.model_copy(
                                update={"observed_at": stale_time}
                            )
                        }
                    )
            started = time.perf_counter()
            aggregate = await aggregator.assess(case)
            latencies.append(max(0.0, (time.perf_counter() - started) * 1_000.0))
            labels.append(item.label)
            predictions.append(_prediction_from_aggregate(aggregate))
            review_count += int(aggregate.review.required)
            severe_count += int(aggregate.disagreement.severe)
            coverage_sum += aggregate.coverage
            confidence_sum += aggregate.confidence
            risk_sum += aggregate.risk_score or 0.0
            if aggregate.disagreement.max_pairwise_delta is not None:
                max_delta_sum += aggregate.disagreement.max_pairwise_delta
                scored += 1
    finally:
        await aggregator.stop()
    total = len(labels)
    return ScenarioResult(
        name=name,
        kind="multi",
        labels=labels,
        predictions=predictions,
        latencies_ms=latencies,
        agent_invocations=total * len(roles),
        messages=total * len(roles),
        review_count=review_count,
        severe_disagreement_count=severe_count,
        max_delta_sum=max_delta_sum,
        coverage_sum=coverage_sum,
        confidence_sum=confidence_sum,
        risk_sum=risk_sum,
        scored_count=scored,
        wall_seconds=max(0.0, time.perf_counter() - started_wall),
        event_count=len(publisher.events),
    )


def run_experiment(
    config: ExperimentConfig | None = None,
    *,
    output_root: str | Path = "ml_engine/experiments",
    write: bool = True,
) -> dict[str, Any]:
    """Run every scenario on the same synthetic cases and return a record."""
    active = config or ExperimentConfig()
    cases = generate_cases(active)
    dataset_hash = content_hash(
        [item.case.model_dump(mode="json") for item in cases]
    )
    results: list[ScenarioResult] = []
    for spec in SCENARIOS:
        if spec.kind == "single":
            result = asyncio_run(
                _run_single(spec.name, spec.roles[0], cases, active)
            )
        else:
            result = asyncio_run(
                _run_multi(
                    spec.name,
                    spec.roles,
                    cases,
                    active,
                    stale_role=spec.stale_role,
                )
            )
        results.append(result)
    summaries = [result.summary(active) for result in results]
    digest_payload = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "config": active.model_dump(mode="json"),
        "dataset_hash": dataset_hash,
        "scenarios": [
            {
                "scenario": item["scenario"],
                "classification": {
                    key: (
                        None
                        if value is None
                        else round(float(value), 10)
                        if isinstance(value, (int, float))
                        else value
                    )
                    for key, value in item["classification"].items()
                },
                "review_rate": round(float(item["review_rate"]), 10),
                "severe_disagreement_rate": round(
                    float(item["severe_disagreement_rate"]), 10
                ),
                "mean_coverage": round(float(item["mean_coverage"]), 10),
                "mean_confidence": round(float(item["mean_confidence"]), 10),
                "messages_per_case": round(float(item["messages_per_case"]), 10),
                "agent_invocations_per_case": round(
                    float(item["agent_invocations_per_case"]), 10
                ),
            }
            for item in summaries
        ],
    }
    digest = sha256_bytes(canonical_json(digest_payload))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{active.experiment_id}-{stamp}"
    record = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "run_id": run_id,
        "experiment_id": active.experiment_id,
        "reproducibility_digest": digest,
        "dataset_hash": dataset_hash,
        "config_hash": content_hash(active.model_dump(mode="json")),
        "config": active.model_dump(mode="json"),
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "dataset": {
            "n_cases": active.n_cases,
            "positive_rate": active.positive_rate,
            "n_signals": active.n_signals,
            "graph_nodes": active.graph_nodes,
            "synthetic_only": True,
        },
        "scenarios": summaries,
        "limitations": list(limitations()),
        "advisory_only": True,
        "authorization_effect": "none",
    }
    if write:
        output = Path(output_root) / run_id
        output.mkdir(parents=True, exist_ok=False)
        (output / "run.json").write_text(
            json.dumps(record, indent=2, sort_keys=True), encoding="utf-8"
        )
        (output / "config.json").write_text(
            json.dumps(active.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        (output / "report.md").write_text(render_report(record), encoding="utf-8")
        (output / "README.md").write_text(
            render_readme(record), encoding="utf-8"
        )
        record["run_dir"] = str(output)
    return record


def binary_metrics(
    labels: Sequence[int], predictions: Sequence[float | None]
) -> dict[str, Any]:
    """Compute binary classification metrics with explicit UNKNOWN handling."""
    if len(labels) != len(predictions):
        raise ExperimentError("labels and predictions must have equal length")
    total = len(labels)
    scored = [
        (int(label), float(prediction))
        for label, prediction in zip(labels, predictions, strict=True)
        if prediction is not None
    ]
    unknown = total - len(scored)
    tp = fp = tn = fn = 0
    for label, prediction in scored:
        predicted = int(prediction >= THRESHOLD)
        if predicted and label:
            tp += 1
        elif predicted and not label:
            fp += 1
        elif not predicted and label:
            fn += 1
        else:
            tn += 1
    accuracy = (tp + tn) / len(scored) if scored else None
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2.0 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    unknown_positive = sum(
        1
        for label, prediction in zip(labels, predictions, strict=True)
        if prediction is None and label
    )
    unknown_negative = unknown - unknown_positive
    # Abstentions carry no class signal individually, so balanced positive and
    # negative abstentions cancel out. Only the net directional skew is charged
    # as the pessimistic error: excess abstentions on positives are potential
    # missed detections (false negatives); excess abstentions on negatives are
    # potential false alarms (false positives).
    fn += max(0, unknown_positive - unknown_negative)
    fp += max(0, unknown_negative - unknown_positive)
    fail_closed = (
        (tp + tn + unknown_positive) / total if total else None
    )
    fail_open = (tp + tn + unknown_negative) / total if total else None
    return {
        "accuracy_scored": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "auroc": _auroc([item[0] for item in scored], [item[1] for item in scored]),
        "unknown_rate": unknown / total if total else 0.0,
        "scored_fraction": len(scored) / total if total else 0.0,
        "fail_closed_accuracy": fail_closed,
        "fail_open_accuracy": fail_open,
        "true_positive": tp,
        "false_positive": fp,
        "true_negative": tn,
        "false_negative": fn,
    }


def _auroc(labels: Sequence[int], scores: Sequence[float]) -> float | None:
    positives = sum(1 for label in labels if label)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return None
    order = sorted(range(len(scores)), key=lambda index: scores[index])
    ranks = [0.0] * len(scores)
    index = 0
    while index < len(order):
        end = index
        while end + 1 < len(order) and scores[order[end + 1]] == scores[order[index]]:
            end += 1
        average_rank = (index + end + 2) / 2.0
        for position in range(index, end + 1):
            ranks[order[position]] = average_rank
        index = end + 1
    positive_rank_sum = sum(
        rank for rank, label in zip(ranks, labels, strict=True) if label
    )
    return (
        positive_rank_sum - positives * (positives + 1) / 2.0
    ) / (positives * negatives)


def latency_summary(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "p50": None, "p95": None, "max": None}
    ordered = sorted(values)
    return {
        "mean": float(sum(ordered) / len(ordered)),
        "p50": float(ordered[len(ordered) // 2]),
        "p95": float(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]),
        "max": float(ordered[-1]),
    }


def limitations() -> tuple[str, ...]:
    return (
        *ADVISORY_LIMITATIONS,
        (
            "All cases, labels and evidence are synthetic. No public security "
            "dataset or production telemetry was used."
        ),
        (
            "The single-agent baselines and the collaborative system use the "
            "same generated cases, but the synthetic signal design favours "
            "complementary evidence; the measured gain is not a production "
            "guarantee."
        ),
        (
            "Latency includes local Python thread scheduling and in-memory event "
            "publication. It is not a deployed service latency."
        ),
        (
            "The study uses one seed per scenario. Confidence intervals are not "
            "reported and small differences should not be ranked."
        ),
    )


def _find(scenarios: Sequence[dict[str, Any]], name: str) -> dict[str, Any] | None:
    return next((item for item in scenarios if item["scenario"] == name), None)


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def render_report(record: dict[str, Any]) -> str:
    scenarios = record["scenarios"]
    multi = _find(scenarios, "multi_all")
    threat = _find(scenarios, "threat_only")
    behavior = _find(scenarios, "behavior_only")
    graph = _find(scenarios, "graph_only")
    lines = [
        f"# Multi-agent runtime intelligence study ({record['experiment_id']})",
        "",
        f"Reproducibility digest: `{record['reproducibility_digest']}`",
        "",
        "Synthetic research evidence only. Every assessment is advisory and",
        "`authorization_effect=\"none\"`. No result grants, denies or changes a",
        "permission.",
        "",
        "## Protocol",
        "",
        f"- Seed {record['config']['seed']}, {record['config']['n_cases']} synthetic cases, "
        f"positive rate {record['config']['positive_rate']:.2f}.",
        f"- {record['config']['n_signals']} signals per evidence family, "
        f"{record['config']['graph_nodes']} graph nodes per case.",
        "- Each single-agent baseline sees only its own evidence slice.",
        "- The collaborative system runs the same three agents independently and",
        "  aggregates their messages with confidence-aware weights.",
        "- The missing-agent scenarios remove one agent while leaving the others",
        "  and the same aggregation policy in place.",
        "- The stale scenario backdates graph evidence beyond the freshness window.",
        "",
        "## Classification",
        "",
        "| Scenario | Accuracy (scored) | Fail-closed acc. | Precision | Recall | F1 | AUROC | Unknown | Review |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in scenarios:
        metrics = item["classification"]
        lines.append(
            f"| {item['scenario']} | {_fmt(metrics['accuracy_scored'])} | "
            f"{_fmt(metrics['fail_closed_accuracy'])} | {_fmt(metrics['precision'])} | "
            f"{_fmt(metrics['recall'])} | {_fmt(metrics['f1'])} | "
            f"{_fmt(metrics['auroc'])} | {_fmt(metrics['unknown_rate'])} | "
            f"{_fmt(item['review_rate'])} |"
        )
    lines.extend(
        [
            "",
            "## Collaboration, disagreement and coverage",
            "",
            "| Scenario | Severe disagreement | Mean max delta | Mean coverage | Mean confidence | Events |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for item in scenarios:
        lines.append(
            f"| {item['scenario']} | {_fmt(item['severe_disagreement_rate'])} | "
            f"{_fmt(item['mean_max_pairwise_delta'])} | {_fmt(item['mean_coverage'])} | "
            f"{_fmt(item['mean_confidence'])} | {item['events']} |"
        )
    lines.extend(
        [
            "",
            "## Latency and computational overhead",
            "",
            "| Scenario | Mean ms | p50 ms | p95 ms | Agent invocations/case | Messages/case | Wall s |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for item in scenarios:
        latency = item["latency_ms"]
        lines.append(
            f"| {item['scenario']} | {_fmt(latency['mean'], 2)} | "
            f"{_fmt(latency['p50'], 2)} | {_fmt(latency['p95'], 2)} | "
            f"{_fmt(item['agent_invocations_per_case'], 2)} | "
            f"{_fmt(item['messages_per_case'], 2)} | {_fmt(item['wall_seconds'], 2)} |"
        )
    lines.extend(["", "## Findings", ""])
    if multi and threat and behavior and graph:
        best_single = max(
            (threat, behavior, graph),
            key=lambda item: (
                item["classification"]["f1"] or 0.0,
                item["classification"]["auroc"] or 0.0,
            ),
        )
        multi_f1 = multi["classification"]["f1"] or 0.0
        single_f1 = best_single["classification"]["f1"] or 0.0
        multi_auroc = multi["classification"]["auroc"] or 0.0
        single_auroc = best_single["classification"]["auroc"] or 0.0
        lines.extend(
            [
                f"- Best single agent: `{best_single['scenario']}` with F1 "
                f"{single_f1:.4f} and AUROC {single_auroc:.4f}.",
                f"- Collaborative `multi_all`: F1 {multi_f1:.4f} and AUROC "
                f"{multi_auroc:.4f}.",
                f"- Collaboration delta: F1 {multi_f1 - single_f1:+.4f}, AUROC "
                f"{multi_auroc - single_auroc:+.4f}.",
                f"- Severe disagreement rate: "
                f"{multi['severe_disagreement_rate']:.4f}; mean maximum pairwise "
                f"delta {_fmt(multi['mean_max_pairwise_delta'])}.",
                f"- Mean coverage {multi['mean_coverage']:.4f}; review rate "
                f"{multi['review_rate']:.4f}.",
                f"- Multi-agent invokes "
                f"{multi['agent_invocations_per_case']:.2f} agents per case and "
                f"emits {multi['messages_per_case']:.2f} messages per case.",
                "",
                "The measured benefit is conditional on the synthetic design: the",
                "three evidence families carry complementary signal. A deployment",
                "with redundant or adversarial agents would need its own",
                "measurement. Collaboration is not assumed to be beneficial.",
            ]
        )
    lines.extend(["", "## Limitations", ""])
    for item in record["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def render_readme(record: dict[str, Any]) -> str:
    multi = _find(record["scenarios"], "multi_all")
    lines = [
        "# Multi-agent runtime intelligence v1 measured evidence",
        "",
        "Compact snapshot of the synthetic single-agent versus multi-agent",
        "comparison for [`../../multi_agent.md`](../../multi_agent.md). It is",
        "evidence for a research run, not a production validation package.",
        "",
        f"- Run: `{record['run_id']}`",
        f"- Reproducibility digest: `{record['reproducibility_digest']}`",
        f"- Dataset hash: `{record['dataset_hash']}`",
        f"- {record['config']['n_cases']} synthetic cases, seed "
        f"{record['config']['seed']}",
        f"- Environment: {record['environment']['python']}, NumPy "
        f"{record['environment']['numpy']}, {record['environment']['platform']}",
        "",
        "| File | Contents |",
        "|---|---|",
        "| `report.md` | Generated protocol, classification, disagreement, "
        "latency, overhead, findings and limitations. |",
        "| `run.json` | Configuration, dataset summary, scenario metrics and "
        "digest. |",
        "| `config.json` | The exact experiment configuration. |",
        "",
        "## Headline",
        "",
    ]
    if multi:
        metrics = multi["classification"]
        lines.extend(
            [
                f"- `multi_all` F1 {_fmt(metrics['f1'])}, AUROC "
                f"{_fmt(metrics['auroc'])}, unknown rate "
                f"{_fmt(metrics['unknown_rate'])}.",
                f"- Severe disagreement rate "
                f"{_fmt(multi['severe_disagreement_rate'])}, mean coverage "
                f"{_fmt(multi['mean_coverage'])}.",
                f"- Mean latency {_fmt(multi['latency_ms']['mean'], 2)} ms, "
                f"p95 {_fmt(multi['latency_ms']['p95'], 2)} ms.",
            ]
        )
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```bash",
            "python -m ml_engine.multi_agent.experiment \\",
            "  --config ml_engine/configs/multi_agent_v1.json \\",
            "  --output ml_engine/experiments",
            "```",
            "",
            "## Limitations",
            "",
            "Synthetic data, one seed per scenario, local in-process execution and",
            "no public security dataset. See the generated report and",
            "[`../../multi_agent.md`](../../multi_agent.md). No result grants,",
            "denies or changes a permission.",
            "",
        ]
    )
    return "\n".join(lines)


def asyncio_run(coroutine: Any) -> Any:
    """Run one coroutine on a fresh event loop."""
    import asyncio

    return asyncio.run(coroutine)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the synthetic single-agent versus multi-agent study."
    )
    parser.add_argument(
        "--config",
        default="ml_engine/configs/multi_agent_v1.json",
        help="Path to the experiment configuration.",
    )
    parser.add_argument(
        "--output",
        default="ml_engine/experiments",
        help="Directory that receives the run artifacts.",
    )
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Measure without writing artifacts.",
    )
    args = parser.parse_args(argv)
    config = ExperimentConfig.from_file(args.config)
    record = run_experiment(config, output_root=args.output, write=not args.no_write)
    print(f"run={record['run_id']} digest={record['reproducibility_digest']}")
    for item in record["scenarios"]:
        metrics = item["classification"]
        print(
            f"{item['scenario']}: f1={_fmt(metrics['f1'])} "
            f"auroc={_fmt(metrics['auroc'])} "
            f"unknown={_fmt(metrics['unknown_rate'])} "
            f"review={_fmt(item['review_rate'])} "
            f"mean_ms={_fmt(item['latency_ms']['mean'], 2)}"
        )
    if "run_dir" in record:
        print(f"run_dir={record['run_dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
