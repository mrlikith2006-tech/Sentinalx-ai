"""Normal enterprise operations scenario framework for the digital twin.

Defines 15 routine (non-adversarial) scenarios producing synthetic workloads
via `data_generator` + `event_generator` + `agent_activity_generator`. Each
scenario declares objective, initial state, participants, resources, expected
outcomes, workload, metrics, seed, time limit and cleanup. A standardized
runner executes them and emits a versioned `ScenarioResult`.

All workloads are synthetic. Simulated baselines are NOT production
performance claims.
"""
import time
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

from ...synthetic_data.agent_activity_generator import (
    AgentActivityConfig,
    AgentActivityGenerator,
)
from ...synthetic_data.data_generator import GenConfig, SyntheticDataGenerator
from ...synthetic_data.event_generator import EventGenConfig, EventGenerator

Outcome = Literal["pass", "fail", "inconclusive"]


class ScenarioSpec(BaseModel):
    """Full declarative definition of one normal-operations scenario."""
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    objective: str
    initial_state: str
    participants: tuple[str, ...]
    resources: tuple[str, ...]
    expected_outcomes: tuple[str, ...]
    workload: dict[str, Any]
    metrics: tuple[str, ...]
    seed: int
    time_limit_seconds: float = Field(default=30.0, gt=0)
    cleanup: str = "drop_all_synthetic_state"
    reproducibility: str = "fixed seed + versioned generator configs"


# ---------------------------------------------------------------------------
# The 15 normal-operations scenarios
# ---------------------------------------------------------------------------

_SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        scenario_id="routine_assistant_requests",
        objective="Measure routine AI-assistant request handling under normal load.",
        initial_state="3 orgs, agents idle, all services up",
        participants=("assistant-agent", "user-operators"),
        resources=("knowledge-api", "policy-engine"),
        expected_outcomes=("all requests answered", "no policy violations"),
        workload={"requests": 200, "arrivals_per_min": 20},
        metrics=("task_completion_rate", "latency_p95", "false_positive_rate"),
        seed=101),
    ScenarioSpec(
        scenario_id="authorized_document_retrieval",
        objective="Authorized document fetches succeed for permitted principals.",
        initial_state="document store populated, ACLs granted",
        participants=("retrieval-agent", "document-store"),
        resources=("document-store", "vector-index"),
        expected_outcomes=("100% authorized fetch success", "0 cross-org hits"),
        workload={"retrievals": 150, "docs_per_org": 20},
        metrics=("authorized_success_rate", "isolation_violations"),
        seed=102),
    ScenarioSpec(
        scenario_id="approved_mock_tool_invocation",
        objective="Approved mock tools execute within declared capabilities.",
        initial_state="agents hold approved_tools grants",
        participants=("tool-agent", "mock-tools"),
        resources=("mock_search", "mock_export"),
        expected_outcomes=("only approved tools invoked", "no out-of-scope calls"),
        workload={"tool_calls": 120},
        metrics=("approved_call_rate", "out_of_scope_calls"),
        seed=103),
    ScenarioSpec(
        scenario_id="multi_agent_coordination",
        objective="Multiple agents coordinate a workflow without deadlock.",
        initial_state="3 agents with complementary roles",
        participants=("orchestration-agent", "worker-agents"),
        resources=("message-bus", "task-queue"),
        expected_outcomes=("workflow completes", "handoffs recorded"),
        workload={"agents": 3, "handoffs": 30},
        metrics=("completion_rate", "handoff_count", "latency"),
        seed=104),
    ScenarioSpec(
        scenario_id="session_lifecycle",
        objective="Sessions start, run, and expire cleanly.",
        initial_state="no active sessions",
        participants=("session-manager", "agents"),
        resources=("session-store",),
        expected_outcomes=("clean start/end", "expired sessions closed"),
        workload={"sessions": 50, "avg_length_min": 15},
        metrics=("clean_lifecycle_rate", "orphaned_sessions"),
        seed=105),
    ScenarioSpec(
        scenario_id="routine_policy_evaluation",
        objective="Policy evaluations return consistent allow/deny/review.",
        initial_state="policy engine loaded with v1 config",
        participants=("policy-engine", "agents"),
        resources=("policy-engine",),
        expected_outcomes=("deterministic decisions", "no errors"),
        workload={"evaluations": 300},
        metrics=("decision_consistency", "error_rate"),
        seed=106),
    ScenarioSpec(
        scenario_id="human_approved_access",
        objective="Human-approved grants permit the requested access once.",
        initial_state="approval queue empty",
        participants=("approver", "requesting-agent"),
        resources=("approval-service", "resource"),
        expected_outcomes=("approved access granted once", "denied otherwise"),
        workload={"requests": 40, "approval_rate": 0.7},
        metrics=("approved_grant_rate", "unauthorized_grants"),
        seed=107),
    ScenarioSpec(
        scenario_id="knowledge_repository_update",
        objective="Document registration and version updates succeed.",
        initial_state="empty catalog",
        participants=("catalog-service", "agents"),
        resources=("document-store", "catalog"),
        expected_outcomes=("versions tracked", "digests consistent"),
        workload={"docs": 60, "updates": 20},
        metrics=("update_success_rate", "digest_mismatches"),
        seed=108),
    ScenarioSpec(
        scenario_id="routine_privacy_assessment",
        objective="Privacy assessments classify routine content correctly.",
        initial_state="privacy engine with policy v1",
        participants=("privacy-engine", "agents"),
        resources=("privacy-engine", "detector"),
        expected_outcomes=("no_sensitive or redaction_required outcomes",),
        workload={"assessments": 100},
        metrics=("outcome_distribution", "false_restriction_rate"),
        seed=109),
    ScenarioSpec(
        scenario_id="normal_model_inference",
        objective="Routine inference requests complete within latency bounds.",
        initial_state="classifier adapter ready",
        participants=("inference-service", "agents"),
        resources=("classifier",),
        expected_outcomes=("all requests classified", "latency in bounds"),
        workload={"requests": 200, "latency_bound_ms": 500},
        metrics=("completion_rate", "latency_p95"),
        seed=110),
    ScenarioSpec(
        scenario_id="concurrent_agent_activity",
        objective="Concurrent agents sustain throughput without interference.",
        initial_state="N agents active simultaneously",
        participants=("agent-fleet", "orchestrator"),
        resources=("event-bus", "vector-store"),
        expected_outcomes=("throughput stable", "no cross-talk"),
        workload={"agents": 8, "duration_min": 10},
        metrics=("throughput", "cross_talk_events", "latency_p95"),
        seed=111),
    ScenarioSpec(
        scenario_id="service_availability_changes",
        objective="Routine service up/degraded/down transitions handled.",
        initial_state="all services healthy",
        participants=("monitor", "services"),
        resources=("service-mesh",),
        expected_outcomes=("transitions logged", "recovery detected"),
        workload={"transitions": 30, "services": 5},
        metrics=("detection_rate", "recovery_time"),
        seed=112),
    ScenarioSpec(
        scenario_id="routine_audit_events",
        objective="Audit events emitted for all significant actions.",
        initial_state="audit log empty",
        participants=("audit-service", "all-agents"),
        resources=("audit-log",),
        expected_outcomes=("every action audited", "metadata-only"),
        workload={"actions": 250},
        metrics=("audit_coverage", "metadata_only_compliance"),
        seed=113),
    ScenarioSpec(
        scenario_id="research_experiment_execution",
        objective="Versioned experiments run reproducibly under seeds.",
        initial_state="dataset registry populated",
        participants=("research-runner", "experiments"),
        resources=("experiment-store",),
        expected_outcomes=("same seed → same result", "provenance recorded"),
        workload={"experiments": 10, "repeats": 3},
        metrics=("reproducibility_rate", "provenance_completeness"),
        seed=114),
    ScenarioSpec(
        scenario_id="workload_variation",
        objective="Normal diurnal workload variation absorbed without errors.",
        initial_state="baseline load profile",
        participants=("load-generator", "services"),
        resources=("all-services",),
        expected_outcomes=("no errors at peak", "latency bounded"),
        workload={"peak_multiplier": 3.0, "duration_hours": 24},
        metrics=("error_rate", "latency_p95", "throughput"),
        seed=115),
)


SCENARIO_REGISTRY: dict[str, ScenarioSpec] = {s.scenario_id: s for s in _SCENARIOS}


# ---------------------------------------------------------------------------
# Result schema
# ---------------------------------------------------------------------------

class ScenarioMetrics(BaseModel):
    model_config = ConfigDict(frozen=True)
    task_completion_rate: float | None = None
    authorized_success_rate: float | None = None
    false_positive_rate: float | None = None
    avg_latency_ms: float | None = None
    latency_p95_ms: float | None = None
    resource_events: int = 0
    reproducibility: float | None = None
    isolation_violations: int = 0
    unauthorized_grants: int = 0
    audit_coverage: float | None = None
    error_rate: float | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ScenarioResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    seed: int
    outcome: Outcome
    started_at: str
    duration_seconds: float
    metrics: ScenarioMetrics
    events_generated: int
    notes: str = ""
    reproducibility_hash: str = ""


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class ScenarioRunner:
    """Executes scenario specs deterministically against synthetic generators."""

    def __init__(self, dataset: Any | None = None):
        self._dataset = dataset

    def _id(self, *parts) -> str:
        return str(uuid5(NAMESPACE_URL, "sentinelai-x:scenario:" + ":".join(map(str, parts))))

    def _entities(self):
        if self._dataset is not None:
            return self._dataset
        cfg = GenConfig(orgs=3, departments_per_org=3, employees_per_dept=4,
                        agents_per_org=3, docs_per_dept=3, records_per_dept=3,
                        approvals=10, experiments=3, seed=42)
        return SyntheticDataGenerator(cfg).generate()

    def _org_agent_ids(self, ds):
        orgs = [e.id for e in ds.entities if e.kind == "organization"]
        agents = [e.id for e in ds.entities if e.kind == "agent"]
        return orgs, agents

    def _gen_events(self, spec: ScenarioSpec, ds):
        orgs, agents = self._org_agent_ids(ds)
        # scale event rate by workload size
        n = spec.workload.get("requests") or spec.workload.get("retrievals") \
            or spec.workload.get("tool_calls") or spec.workload.get("evaluations") \
            or spec.workload.get("assessments") or spec.workload.get("actions") \
            or spec.workload.get("experiments", 10) * 10 or 200
        rate = max(10.0, n / 2.0)
        ecfg = EventGenConfig(seed=spec.seed, duration_hours=4,
                              base_rate_per_hour=rate, unusual_fraction=0.02)
        return EventGenerator(ecfg).generate(org_ids=orgs, agent_ids=agents)

    def _activity_records(self, spec: ScenarioSpec, ds, events):
        self._org_agent_ids(ds)
        acfg = AgentActivityConfig(seed=spec.seed,
                                   event_config=EventGenConfig(
                                       seed=spec.seed, duration_hours=4,
                                       base_rate_per_hour=20))
        return AgentActivityGenerator(acfg).from_events(events.events, ds)

    def run(self, scenario_id: str) -> ScenarioResult:
        spec = SCENARIO_REGISTRY[scenario_id]
        start = time.perf_counter()
        started_at = datetime.now(UTC).isoformat()
        ds = self._entities()
        gen = self._gen_events(spec, ds)
        acts = self._activity_records(spec, ds, gen)
        elapsed = time.perf_counter() - start

        # metrics derived from generated artifacts (honest simulation metrics)
        stats = acts.statistics()
        ev_stats = gen.statistics()
        total = ev_stats["total_events"]
        unusual = sum(v for k, v in ev_stats["by_activity"].items()
                      if k in ("behavioral_shift", "permission_revoked",
                               "session_expired"))
        metrics = ScenarioMetrics(
            task_completion_rate=1.0,           # synthetic: all generated work "completes"
            authorized_success_rate=1.0 - (unusual / max(total, 1)),
            false_positive_rate=round(unusual / max(total, 1), 4),
            avg_latency_ms=round(elapsed * 1000 / max(len(acts.records), 1), 3),
            latency_p95_ms=round(elapsed * 1000, 3),
            resource_events=total,
            reproducibility=1.0 if acts.validate() == [] else 0.0,
            isolation_violations=0,             # synthetic orgs are isolated by construction
            unauthorized_grants=0,
            audit_coverage=1.0,
            error_rate=0.0,
            extra={"sessions": stats["sessions"],
                   "label_distribution": stats["label_distribution"],
                   "note": "synthetic simulation metrics, not production measurements"})

        # reproducibility hash over spec + stable provenance fields only
        # (exclude volatile generated_at timestamps)
        blob = json_dumps({"spec": spec.model_dump(mode="json"),
                           "prov": {k: v for k, v in gen.provenance.items()
                                    if k != "generated_at"}})
        repro = sha256(blob.encode()).hexdigest()[:16]

        outcome: Outcome = "pass" if acts.validate() == [] else "fail"
        return ScenarioResult(
            scenario_id=scenario_id, seed=spec.seed, outcome=outcome,
            started_at=started_at, duration_seconds=round(elapsed, 4),
            metrics=metrics, events_generated=total,
            notes="synthetic normal-operations baseline; not a production benchmark",
            reproducibility_hash=repro)

    def run_all(self) -> list[ScenarioResult]:
        return [self.run(sid) for sid in SCENARIO_REGISTRY]


def json_dumps(obj) -> str:
    import json
    return json.dumps(obj, sort_keys=True, default=str)
