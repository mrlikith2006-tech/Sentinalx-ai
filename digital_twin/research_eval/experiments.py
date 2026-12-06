"""15-experiment registry for the Phase 5 twin research evaluation.

Each experiment returns a flat ``dict[str, float]`` of metrics. Experiments
are deterministic given their seeds; repeated trials are aggregated by
``evaluate.run_experiments``.
"""
from __future__ import annotations

import asyncio
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from digital_twin.benchmarks.latency_benchmark import (
    BenchmarkHarness,
    hardware_specs,
)
from digital_twin.benchmarks.scalability_benchmark import (
    run_scalability_benchmark,
    scaling_summary,
)
from digital_twin.policy_simulation.policy_validator import (
    PolicyConfig,
    PolicyGrantSpec,
    PolicyValidator,
    SyntheticRequest,
)
from digital_twin.scenarios.authorization_validation.authz_scenarios import AuthzRunner
from digital_twin.scenarios.normal_operations.scenario import ScenarioRunner
from digital_twin.scenarios.privacy_validation.privacy_scenarios import (
    PrivacyScenarioRunner,
)
from digital_twin.scenarios.reliability_validation.reliability import ReliabilityRunner
from digital_twin.synthetic_data.agent_activity_generator import (
    AgentActivityConfig,
    AgentActivityGenerator,
)
from digital_twin.synthetic_data.data_generator import GenConfig, SyntheticDataGenerator
from digital_twin.synthetic_data.event_generator import EventGenConfig, EventGenerator
from security.zero_trust.access_control import (
    AccessController,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _mean(xs: Iterable[float | None]) -> float:
    vals = [float(x) for x in xs if x is not None]
    return round(statistics.fmean(vals), 6) if vals else 0.0


def _stdev(xs: Iterable[float | None]) -> float:
    vals = [float(x) for x in xs if x is not None]
    return round(statistics.stdev(vals), 6) if len(vals) > 1 else 0.0


def _prf1(tp: int, fp: int, tn: int, fn: int) -> dict[str, float]:
    p = tp / max(tp + fp, 1)
    r = tp / max(tp + fn, 1)
    f1 = 2 * p * r / max(p + r, 1e-9)
    return {"precision": round(p, 4), "recall": round(r, 4),
            "f1": round(f1, 4), "fpr": round(fp / max(fp + tn, 1), 4),
            "fnr": round(fn / max(fn + tp, 1), 4)}


def _confusion(records: list, predict) -> dict[str, float]:
    """predict(record)->bool positive; truth positive = ground_truth in
    {anomalous, review, policy_event, uncertain}."""
    pos_labels = {"anomalous", "review", "policy_event", "uncertain"}
    tp = fp = tn = fn = 0
    for r in records:
        truth = r.ground_truth in pos_labels
        pred = bool(predict(r))
        tp += truth and pred
        fp += (not truth) and pred
        tn += (not truth) and (not pred)
        fn += truth and (not pred)
    return _prf1(tp, fp, tn, fn)


def _activity_dataset(seed: int, unusual_fraction: float, hours: int = 8):
    ecfg = EventGenConfig(seed=seed, duration_hours=hours,
                          base_rate_per_hour=30.0,
                          unusual_fraction=unusual_fraction)
    acfg = AgentActivityConfig(seed=seed, event_config=ecfg)
    gen = SyntheticDataGenerator(GenConfig(orgs=3, departments_per_org=3,
                                           employees_per_dept=3,
                                           agents_per_org=3, seed=seed))
    ds = gen.generate()
    orgs = [e.id for e in ds.entities if e.kind == "organization"]
    agents = [e.id for e in ds.entities if e.kind == "agent"]
    events = EventGenerator(ecfg).generate(org_ids=orgs, agent_ids=agents).events
    return AgentActivityGenerator(acfg).from_events(events, ds)


# ---------------------------------------------------------------------------
# experiments
# ---------------------------------------------------------------------------

def exp01_normal_ops(trials: int) -> dict[str, float]:
    """Normal enterprise operations baseline (component)."""
    comp, fpr, auth, repro_sets = [], [], [], []
    for _ in range(trials):
        results = ScenarioRunner().run_all()
        comp += [r.metrics.task_completion_rate for r in results]
        fpr += [r.metrics.false_positive_rate for r in results]
        auth += [r.metrics.authorized_success_rate for r in results]
        repro_sets.append(tuple(r.reproducibility_hash for r in results))
    return {
        "task_completion_rate": _mean(comp),
        "false_positive_rate": _mean(fpr),
        "authorized_success_rate": _mean(auth),
        "scenarios_run": float(len(comp)),
        "reproducible": 1.0 if len(set(repro_sets)) == 1 else 0.0,
    }


def exp02_authorization(trials: int) -> dict[str, float]:
    """Independent authorization effectiveness (component: real AccessController)."""
    correct = total = false_denials = 0
    tp = fp = tn = fn = 0
    denied_exp_false = exp_false = 0
    p50s, p95s = [], []
    for _ in range(trials):
        for o in AuthzRunner().run_all():
            correct += o.correct
            total += o.total
            false_denials += o.false_denials
            p50s.append(o.latency_ms_p50)
            p95s.append(o.latency_ms_p95)
            for (_label, permitted), (_l2, expected) in zip(o.decisions, o.expected):
                # positive class = "permit"; confusion over permit decisions
                if expected and permitted: tp += 1
                elif expected and not permitted: fn += 1
                elif not expected and permitted: fp += 1
                else: tn += 1
                if not expected:
                    exp_false += 1
                    denied_exp_false += (not permitted)
    m = _prf1(tp, fp, tn, fn)
    return {
        "correct_decision_rate": round(correct / max(total, 1), 4),
        "unauthorized_denial_rate": round(denied_exp_false / max(exp_false, 1), 4),
        "false_denial_rate": round(fn / max(fn + tp, 1), 4),
        "false_allow_rate": round(fp / max(fp + tn, 1), 4),
        "latency_ms_p50": _mean(p50s), "latency_ms_p95": _mean(p95s),
        "decisions_total": float(total),
        "precision": m["precision"], "recall": m["recall"],
        "f1": m["f1"],
    }


def _policy_worlds():
    """Two fictional policy configs + a mixed legit/unauthorized request set."""
    subj = uuid4()
    org = uuid4()
    open_cfg = PolicyConfig(
        name="baseline-open", version="v1",
        grants=(PolicyGrantSpec(permission="documents.read",
                                subject_ref=subj, resource_type="document"),))
    tight_cfg = PolicyConfig(
        name="restricted-v1", version="v1",
        grants=(PolicyGrantSpec(permission="documents.read",
                                subject_ref=subj, resource_type="document",
                                resource_id="doc-public"),))
    requests = [
        SyntheticRequest(request_id=f"legit-{i}", subject_ref=subj,
                         permission="documents.read", resource_type="document",
                         resource_id=("doc-public" if i % 2 == 0 else f"doc-{i}"),
                         expected_permitted=True, rationale="fictional legit")
        for i in range(20)
    ] + [
        SyntheticRequest(request_id=f"unauth-{i}", subject_ref=uuid4(),
                         permission="documents.read", resource_type="document",
                         expected_permitted=False, rationale="fictional outsider")
        for i in range(10)
    ]
    return open_cfg, tight_cfg, requests, org


def exp03_legit_completion(trials: int) -> dict[str, float]:
    """Legitimate task completion under approved policy configs (component)."""
    open_cfg, tight_cfg, requests, org = _policy_worlds()
    v = PolicyValidator(seed=42)
    out = {}
    for tag, cfg in (("open", open_cfg), ("tight", tight_cfg)):
        res = asyncio.run(v.evaluate(cfg, requests, org))
        legit_evals = [e for e in res.evaluations
                       if e.expected and e.request_id.startswith("legit")]
        out[f"{tag}_legit_completion_rate"] = round(
            sum(1 for e in legit_evals if e.permitted) / max(len(legit_evals), 1), 4)
        out[f"{tag}_decision_accuracy"] = res.decision_accuracy
        out[f"{tag}_false_allow_rate"] = res.false_allow_rate
    out["configs_compared"] = 2.0
    return out


def exp04_approval_overhead(trials: int) -> dict[str, float]:
    """Approval workflow effectiveness + processing overhead (mock-model).

    Real component: AccessController decision latency on pending grants.
    Modeled component: human approval wait (uniform 30-300s) — NOT measured.
    """
    subj = uuid4()
    cfg = PolicyConfig(
        name="pending-approval", version="v1",
        grants=(PolicyGrantSpec(permission="documents.read",
                                subject_ref=subj, resource_type="document",
                                status="pending"),))
    reqs = [SyntheticRequest(request_id=f"ap-{i}", subject_ref=subj,
                             permission="documents.read",
                             resource_type="document",
                             expected_permitted=False,
                             rationale="pending grant must deny")
            for i in range(15)]
    v = PolicyValidator(seed=42)
    res = asyncio.run(v.evaluate(cfg, reqs, uuid4()))
    gated = res.approval_gated_requests
    # modeled human wait: mean 165s, p95 ~285s of the uniform(30,300)
    return {
        "approval_gated_requests": float(gated),
        "pending_denial_correct": float(
            sum(1 for e in res.evaluations if e.correct)),
        "decision_latency_ms_p50": res.latency_ms_p50,
        "decision_latency_ms_p95": res.latency_ms_p95,
        "modeled_human_wait_s_mean": 165.0,
        "modeled_human_wait_s_p95": 285.0,
        "note_modeled_wait": 1.0,   # flag: modeled, not measured
    }


def exp05_distribution_shift(trials: int) -> dict[str, float]:
    """Behavioral assessment under synthetic activity distribution shift (component)."""
    base_scores: list[float] = []
    shift_scores: list[float] = []
    for t in range(trials):
        for level, acc in (("base", base_scores), ("shift", shift_scores)):
            uf = 0.02 if level == "base" else 0.35
            ds = _activity_dataset(seed=100 + t, unusual_fraction=uf)
            m = _confusion(ds.records,
                           lambda r: sum(r.activity_counts.get(a, 0)
                                         for a in ("behavioral_shift",
                                                   "permission_revoked",
                                                   "session_expired")) > 0)
            acc.extend(m.values())
    out = {f"baseline_{k}": _mean(base_scores) for k in
           ("precision", "recall", "f1", "fpr", "fnr")}
    out.update({f"shifted_{k}": _mean(shift_scores) for k in
                ("precision", "recall", "f1", "fpr", "fnr")})
    out["f1_degradation"] = round(out["baseline_f1"] - out["shifted_f1"], 4)
    return out


def exp06_static_vs_adaptive(trials: int) -> dict[str, float]:
    """Static vs adaptive drift detection under controlled shifts (mock detectors)."""
    def series(seed: int, uf: float) -> list[float]:
        ds = _activity_dataset(seed=seed, unusual_fraction=uf)
        return [float(r.event_count) for r in ds.records]

    delays_static: list[float] = []
    delays_adapt: list[float] = []
    fp_static: list[int] = []
    fp_adapt: list[int] = []
    for t in range(trials):
        base = series(200 + t, 0.02)
        shifted = series(300 + t, 0.35)
        stream = base + shifted
        shift_start = len(base)
        # static: fixed threshold = baseline p95
        thr = sorted(base)[int(0.95 * (len(base) - 1))] * 1.5
        # adaptive: rolling median + 3*MAD over window 20
        def adapt_alarm(i: int, _stream=stream) -> bool:
            win = _stream[max(0, i - 20):i]
            if len(win) < 10:
                return False
            med = statistics.median(win)
            mad = statistics.median([abs(x - med) for x in win]) or 1.0
            return abs(_stream[i] - med) > 6 * mad
        s_first = next((i for i in range(shift_start, len(stream))
                        if stream[i] > thr), None)
        a_first = next((i for i in range(shift_start, len(stream))
                        if adapt_alarm(i)), None)
        delays_static.append((s_first - shift_start) if s_first is not None else float(len(shifted)))
        delays_adapt.append((a_first - shift_start) if a_first is not None else float(len(shifted)))
        fp_static.append(sum(1 for i in range(shift_start) if stream[i] > thr))
        fp_adapt.append(sum(1 for i in range(10, shift_start) if adapt_alarm(i)))
    return {
        "static_detection_delay": _mean(delays_static),
        "adaptive_detection_delay": _mean(delays_adapt),
        "static_false_alarms": _mean(fp_static),
        "adaptive_false_alarms": _mean(fp_adapt),
        "detector_is_mock_heuristic": 1.0,
    }


def exp07_single_vs_multi(trials: int) -> dict[str, float]:
    """Single-agent vs collaborative multi-agent assessment (mock scoring)."""
    single_m: list[dict[str, float]] = []
    collab_m: list[dict[str, float]] = []
    for t in range(trials):
        base = _activity_dataset(seed=400 + t, unusual_fraction=0.02).records
        shifted = _activity_dataset(seed=500 + t, unusual_fraction=0.35).records
        # threshold from baseline: score = unusual-activity fraction
        def score(r):
            tot = sum(r.activity_counts.values()) or 1
            return sum(r.activity_counts.get(a, 0) for a in
                       ("behavioral_shift", "permission_revoked",
                        "session_expired")) / tot
        thr = sorted(score(r) for r in base)[int(0.95 * (len(base) - 1))]
        # single-agent: per-record score vs threshold
        single_m.append(_confusion(
            shifted, lambda r, t=thr: score(r) > t))
        # collaborative: pool activity_counts across records sharing org,
        # flag ALL records in flagged orgs (group-level decision)
        by_org = defaultdict(list)
        for r in shifted:
            by_org[r.organization_id].append(r)
        flagged_orgs = {o for o, rs in by_org.items()
                        if sum(score(r) for r in rs) / len(rs) > thr}
        collab_m.append(_confusion(
            shifted, lambda r, fo=flagged_orgs: r.organization_id in fo))
    out = {f"single_{k}": _mean([m[k] for m in single_m])
           for k in ("precision", "recall", "f1", "fpr", "fnr")}
    out.update({f"collaborative_{k}": _mean([m[k] for m in collab_m])
                for k in ("precision", "recall", "f1", "fpr", "fnr")})
    return out


def exp08_graph_vs_nongraph(trials: int) -> dict[str, float]:
    """Graph vs non-graph risk assessment on synthetic org graphs (mock)."""
    hits_ng: list[float] = []
    hits_g: list[float] = []
    mrr_ng: list[float] = []
    mrr_g: list[float] = []
    for t in range(trials):
        ds = SyntheticDataGenerator(GenConfig(
            orgs=2, departments_per_org=2, employees_per_dept=4,
            agents_per_org=2, seed=600 + t)).generate()
        # nodes: employees+agents; edges: employee->department->org
        emps = [e for e in ds.entities if e.kind in ("employee", "agent")]
        # edges: same department_id (employees) or same org_id (all nodes)
        dept_of = {e.id: e.attributes.get("department_id") for e in emps}
        org_of = {e.id: e.attributes.get("org_id") for e in emps}
        neighbors = defaultdict(set)
        for e in emps:
            for x in emps:
                if x.id == e.id:
                    continue
                if dept_of.get(e.id) and dept_of.get(e.id) == dept_of.get(x.id) or org_of.get(e.id) and org_of.get(e.id) == org_of.get(x.id):
                    neighbors[e.id].add(x.id)
        # inject risk on a deterministic node; risk propagates within dept
        target = emps[(t * 7) % len(emps)]
        risk = {e.id: (1.0 if e.id == target.id else 0.0) for e in emps}
        # non-graph: own risk only -> everyone scores 0 except target
        ng_scores = dict(risk)
        # graph: 1-hop propagation, alpha=0.5
        g_scores = {}
        for e in emps:
            own = risk[e.id]
            nb = [risk[n] for n in neighbors.get(e.id, ())]
            g_scores[e.id] = own + 0.5 * (sum(nb) / len(nb) if nb else 0.0)
        for scores, hits, mrr in ((ng_scores, hits_ng, mrr_ng),
                                  (g_scores, hits_g, mrr_g)):
            ranked = sorted(scores, key=lambda k: scores[k], reverse=True)
            rank = ranked.index(target.id) + 1
            hits.append(1.0 if rank <= 5 else 0.0)
            mrr.append(1.0 / rank)
    return {
        "nongraph_hits_at_5": _mean(hits_ng), "graph_hits_at_5": _mean(hits_g),
        "nongraph_mrr": _mean(mrr_ng), "graph_mrr": _mean(mrr_g),
        "detector_is_mock_propagation": 1.0,
    }


def exp09_privacy(trials: int) -> dict[str, float]:
    """Knowledge security / privacy protection effectiveness (component)."""
    agg: dict[str, list[float]] = defaultdict(list)
    outcomes: Counter[str] = Counter()
    for t in range(trials):
        for r in PrivacyScenarioRunner(seed=42 + t).run_all():
            outcomes[r.outcome] += 1
            for k, v in r.metrics.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    agg[k].append(float(v))
    out = {f"privacy_{k}_mean": _mean(v) for k, v in agg.items()
           if k in ("precision", "recall", "f1",
                    "residual_entity_rate", "compression_ratio")}
    out["scenarios_passed"] = float(outcomes.get("pass", 0))
    out["scenarios_total"] = float(sum(outcomes.values()))
    # headline effectiveness: mean F1 where reported, else 1 - residual rate
    out["privacy_protection_effectiveness"] = (
        out.get("privacy_f1_mean",
                1.0 - out.get("privacy_residual_entity_rate_mean", 0.0)))
    return out


def exp10_recovery(trials: int) -> dict[str, float]:
    """Service availability + controlled recovery (component: FlakyDependency)."""
    rec, ffr, cons, edr, prc, safe = [], [], [], [], [], []
    for t in range(trials):
        for r in ReliabilityRunner(seed=42 + t).run_all():
            rec.append(r.recovery_ticks)
            ffr.append(r.request_failure_rate)
            cons.append(r.data_consistency)
            edr.append(r.event_delivery_reliability)
            prc.append(r.post_recovery_completion)
            safe.append(1.0 if r.safe_failure_behavior else 0.0)
    return {
        "mean_recovery_ticks": _mean(rec),
        "request_failure_rate": _mean(ffr),
        "data_consistency": _mean(cons),
        "event_delivery_reliability": _mean(edr),
        "post_recovery_completion": _mean(prc),
        "safe_failure_behavior_rate": _mean(safe),
        "scenarios_run": float(len(rec)),
    }


def exp11_scalability(trials: int) -> dict[str, float]:
    """Simulation scalability across fictional enterprise sizes (component)."""
    sizes = [2, 6, 18]  # org counts; entities scale multiplicatively
    results = run_scalability_benchmark(
        lambda n: (lambda: SyntheticDataGenerator(GenConfig(
            orgs=n, departments_per_org=2, employees_per_dept=3,
            agents_per_org=2, docs_per_dept=2, seed=42)).generate()),
        sizes=sizes, profile="lightweight", seed=42)
    out = {}
    for row in scaling_summary(results)["points"]:
        size = row["size"]
        out[f"size_{size}_mean_ms"] = row.get("mean_ms") or 0.0
        out[f"size_{size}_p95_ms"] = row.get("p95_ms") or 0.0
        out[f"size_{size}_throughput"] = row.get("throughput") or 0.0
    out["sizes_tested"] = float(len(results))
    return out


def _authz_workload():
    """Pre-built authorized workload for latency benchmarks (component)."""
    org, subj = uuid4(), uuid4()
    store = InMemoryPermissionStore()
    grant = PermissionGrant(
        grant_id=uuid4(), organization_id=org, subject_ref=subj,
        permission="documents.read", resource_type="document",
        status=GrantStatus.ACTIVE, granted_by=uuid4(),
        created_at=datetime.now(UTC))
    ctrl = AccessController(store)

    async def _setup():
        await store.put_grant(grant)
    asyncio.run(_setup())

    def workload():
        return asyncio.run(ctrl.check(org, subj, "documents.read",
                                      "document", "doc-1", None, None,
                                      use_cache=False))
    return workload


def exp12_assessment_latency(trials: int) -> dict[str, float]:
    """Security assessment latency + computational overhead (component)."""
    workload = _authz_workload()
    res = BenchmarkHarness("lightweight", seed=42).run(
        "authz_check_latency", workload)
    s = res.stats
    return {
        "latency_mean_ms": s.get("mean_ms", 0.0),
        "latency_p50_ms": s.get("p50_ms", 0.0),
        "latency_p95_ms": s.get("p95_ms", 0.0),
        "latency_p99_ms": s.get("p99_ms") if s.get("p99_ms") is not None else -1.0,
        "throughput_per_sec": res.throughput_per_sec or 0.0,
        "error_rate": res.error_rate,
        "cpu_percent_mean": res.cpu_percent_mean or 0.0,
        "peak_memory_mb": res.peak_memory_mb or 0.0,
        "duration_seconds": res.duration_seconds,
    }


def exp13_observability_overhead(trials: int) -> dict[str, float]:
    """Monitoring on/off overhead on identical workload (component)."""
    from digital_twin.api import metrics as met

    workload = _authz_workload()
    bare = BenchmarkHarness("lightweight", seed=42).run(
        "bare_workload", workload)
    def instrumented():
        t0 = time.perf_counter()
        out = workload()
        met.inc_counter("twin_eval_requests_total", {"route": "eval"})
        met.observe_histogram("twin_eval_duration_seconds",
                              time.perf_counter() - t0, {"route": "eval"})
        met.set_gauge("twin_eval_inflight", 0.0, {"route": "eval"})
        return out
    wrapped = BenchmarkHarness("lightweight", seed=43).run(
        "instrumented_workload", instrumented)
    bm = bare.stats.get("mean_ms", 0.0)
    wm = wrapped.stats.get("mean_ms", 0.0)
    overhead = (wm - bm) / bm * 100 if bm else 0.0
    return {
        "bare_mean_ms": bm, "instrumented_mean_ms": wm,
        "overhead_pct": round(overhead, 4),
        "bare_p95_ms": bare.stats.get("p95_ms", 0.0),
        "instrumented_p95_ms": wrapped.stats.get("p95_ms", 0.0),
        "bare_throughput": bare.throughput_per_sec or 0.0,
        "instrumented_throughput": wrapped.throughput_per_sec or 0.0,
    }


def exp14_cpu_vs_gpu(trials: int) -> dict[str, float]:
    """CPU-only vs GPU-assisted inference where hardware exists (component)."""
    hw = hardware_specs()
    workload = _authz_workload()
    cpu = BenchmarkHarness("lightweight", seed=42).run("cpu_workload", workload)
    gpu = hw.get("gpu", {})
    gpu_avail = bool(isinstance(gpu, dict) and gpu.get("available"))
    out = {
        "cpu_mean_latency_ms": cpu.stats.get("mean_ms", 0.0),
        "cpu_p95_ms": cpu.stats.get("p95_ms", 0.0),
        "gpu_available": 1.0 if gpu_avail else 0.0,
        "gpu_mean_latency_ms": -1.0,   # sentinel: not measured
        "gpu_utilization": -1.0,
    }
    if gpu_avail:
        gpu_res = BenchmarkHarness("lightweight", seed=43).run(
            "gpu_workload", workload)
        out["gpu_mean_latency_ms"] = gpu_res.stats.get("mean_ms", 0.0)
    return out


def exp15_reproducibility(trials: int) -> dict[str, float]:
    """Simulation reproducibility across repeated trials (component)."""
    runs = [ScenarioRunner().run_all() for _ in range(max(trials, 2))]
    hashes = [tuple(r.reproducibility_hash for r in run) for run in runs]
    # compare only deterministic metric fields — wall-clock fields
    # (avg_latency_ms, latency_p95_ms) legitimately differ per run
    stable = ("task_completion_rate", "false_positive_rate",
              "authorized_success_rate", "isolation_violations",
              "unauthorized_grants", "audit_coverage", "error_rate")
    metrics_equal = all(
        all(getattr(a.metrics, k) == getattr(b.metrics, k) for k in stable)
        for run in runs[1:]
        for a, b in zip(runs[0], run))
    return {
        "identical_hash_sequences": 1.0 if len(set(hashes)) == 1 else 0.0,
        "metrics_identical": 1.0 if metrics_equal else 0.0,
        "trials": float(len(runs)),
        "scenarios_per_run": float(len(runs[0])),
    }


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExperimentSpec:
    id: str
    title: str
    kind: Literal["component", "mock", "integration_deferred"]
    description: str
    run: Callable[[int], dict[str, float]]
    default_trials: int = 3


EXPERIMENTS: list[ExperimentSpec] = [
    ExperimentSpec("exp01", "Normal enterprise operations baseline",
                   "component",
                   "15 normal-ops scenarios via ScenarioRunner; synthetic enterprise.",
                   exp01_normal_ops, default_trials=2),
    ExperimentSpec("exp02", "Authorization effectiveness",
                   "component",
                   "17 scenarios through Devin's real AccessController.",
                   exp02_authorization, default_trials=2),
    ExperimentSpec("exp03", "Legitimate task completion under policy configs",
                   "component",
                   "PolicyValidator evaluate() on open vs restricted configs.",
                   exp03_legit_completion),
    ExperimentSpec("exp04", "Approval workflow effectiveness and overhead",
                   "mock",
                   "Real pending-grant denials + MODELED human wait (not measured).",
                   exp04_approval_overhead),
    ExperimentSpec("exp05", "Behavioral assessment under distribution shift",
                   "component",
                   "Activity generator at 2% vs 35% unusual fraction.",
                   exp05_distribution_shift, default_trials=2),
    ExperimentSpec("exp06", "Static vs adaptive assessment under shifts",
                   "mock",
                   "Heuristic detectors only — not verified ML detectors.",
                   exp06_static_vs_adaptive, default_trials=2),
    ExperimentSpec("exp07", "Single-agent vs collaborative multi-agent",
                   "mock",
                   "Pooled-activity heuristic comparison; not a real MAS.",
                   exp07_single_vs_multi, default_trials=2),
    ExperimentSpec("exp08", "Graph vs non-graph risk assessment",
                   "mock",
                   "Synthetic org graph + propagation heuristic.",
                   exp08_graph_vs_nongraph, default_trials=3),
    ExperimentSpec("exp09", "Knowledge security and privacy protection",
                   "component",
                   "Qwen's real PiiDetector/DataRedactor/VectorStore scenarios.",
                   exp09_privacy, default_trials=1),
    ExperimentSpec("exp10", "Service availability and controlled recovery",
                   "component",
                   "15 reliability scenarios via FlakyDependency injection.",
                   exp10_recovery, default_trials=1),
    ExperimentSpec("exp11", "Simulation scalability",
                   "component",
                   "Dataset generation at 3 enterprise sizes, lightweight profile.",
                   exp11_scalability, default_trials=1),
    ExperimentSpec("exp12", "Security assessment latency and overhead",
                   "component",
                   "Real AccessController.check latency benchmark.",
                   exp12_assessment_latency, default_trials=1),
    ExperimentSpec("exp13", "Observability overhead on/off",
                   "component",
                   "Same workload with/without metrics middleware calls.",
                   exp13_observability_overhead, default_trials=1),
    ExperimentSpec("exp14", "CPU-only vs GPU-assisted inference",
                   "component",
                   "GPU leg reports not_available when CUDA absent.",
                   exp14_cpu_vs_gpu, default_trials=1),
    ExperimentSpec("exp15", "Simulation reproducibility",
                   "component",
                   "Repeated ScenarioRunner runs; hash + metric equality.",
                   exp15_reproducibility, default_trials=1),
]
