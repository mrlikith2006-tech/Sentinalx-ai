"""Centralized performance benchmark registry for SentinelAI X.

Every benchmark area requested for the framework is registered here with
its measurement status:

- ``wired``       — runnable offline through ``workloads.py`` (synthetic
                    data, mocks/loopback only, bounded profiles)
- ``owner-suite`` — authoritative measurement lives with the owning
                    agent's harness; the framework records the pointer
                    and reports NOT_RUN rather than duplicating it
- ``planned``     — no harness exists yet; reported honestly

Thresholds are PROVISIONAL until validated against recorded hardware —
they are regression indicators, not SLAs. Comparison is only meaningful
under comparable conditions (see ``harness.comparable``).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BenchmarkSpec:
    id: str
    title: str
    component: str
    owner: str
    kind: str  # latency | memory | startup | vitals | throughput
    status: str  # wired | owner-suite | planned
    runner: str = ""          # "module:callable" or evidence pointer
    default_profile: str = "lightweight"
    metric_kinds: tuple[str, ...] = ("latency",)
    # provisional regression thresholds — pending hardware validation
    thresholds: dict = field(default_factory=dict)
    notes: str = ""


_COMMON_PROVISIONAL = {
    "provisional": True,
    "p95_regression_pct": 25.0,   # flag if p95 worsens >25% vs baseline
    "mean_regression_pct": 20.0,
    "error_rate_max": 0.01,
}

BENCHMARKS: tuple[BenchmarkSpec, ...] = (
    # ---------------------------------------------------------- wired -----
    BenchmarkSpec(
        "BEN-API-LAT", "Backend API latency (gateway mock path)",
        "backend", "Codex", "latency", "wired",
        runner="tests.performance.workloads:gateway_eval",
        metric_kinds=("latency", "throughput", "error_rate", "cpu", "memory"),
        thresholds=_COMMON_PROVISIONAL,
        notes="SecurityGateway.evaluate with deterministic mock services — "
              "measures orchestration cost, NOT provider or DB latency"),
    BenchmarkSpec(
        "BEN-RISK", "Risk aggregation (six-signal scorer)",
        "backend", "Codex", "latency", "wired",
        runner="tests.performance.workloads:risk_score",
        metric_kinds=("latency",),
        thresholds=_COMMON_PROVISIONAL,
        notes="backend.core.risk_engine.score — pure function microbench"),
    BenchmarkSpec(
        "BEN-EVT", "Event processing (publish/subscribe)",
        "backend", "Codex", "latency", "wired",
        runner="tests.performance.workloads:event_delivery",
        metric_kinds=("latency", "throughput"),
        thresholds=_COMMON_PROVISIONAL,
        notes="EventManager publish+receive over in-memory transport"),
    BenchmarkSpec(
        "SEC-AUTHZ", "Authorization evaluation (policy engine)",
        "security", "Devin", "latency", "wired",
        runner="tests.performance.workloads:policy_evaluate",
        metric_kinds=("latency",),
        thresholds=_COMMON_PROVISIONAL,
        notes="PolicyEvaluator.evaluate against default_policy.yaml bundle"),
    BenchmarkSpec(
        "SEC-MCP", "MCP gateway tool validation",
        "security", "Devin", "latency", "wired",
        runner="tests.performance.workloads:mcp_validate",
        metric_kinds=("latency",),
        thresholds=_COMMON_PROVISIONAL,
        notes="ToolValidator.validate_arguments — schema validation path"),
    # ------------------------------------------------------- owner-suite --
    BenchmarkSpec(
        "BEN-DB", "Database operations", "backend", "Codex",
        "latency", "owner-suite",
        runner="backend/tests (postgres service)",
        notes="requires PostgreSQL; measured in backend test workflows"),
    BenchmarkSpec(
        "SEC-PERM", "Permission verification", "security", "Devin",
        "latency", "owner-suite",
        runner="security/tests", notes="permission_manager + continuous verification"),
    BenchmarkSpec(
        "SEC-APPROVAL", "Human approval processing", "security", "Devin",
        "latency", "owner-suite",
        runner="security/tests", notes="ApprovalWorkflow async paths"),
    BenchmarkSpec(
        "ML-INFER", "ML inference", "ml_engine", "DeepSeek",
        "latency", "owner-suite",
        runner="ml_engine research_eval + tests",
        notes="model-dependent; recorded in experiment reports"),
    BenchmarkSpec(
        "ML-BEHAVIOR", "Behavioral assessment", "ml_engine", "DeepSeek",
        "latency", "owner-suite", runner="ml_engine/tests",
        notes="behavioral_analysis currently stubbed — see D-* defects"),
    BenchmarkSpec(
        "ML-GRAPH", "Graph assessment", "ml_engine", "DeepSeek",
        "latency", "owner-suite", runner="ml_engine/tests",
        notes="torch_geometric path; optional graph requirements"),
    BenchmarkSpec(
        "ML-EXPLAIN", "Explanation generation", "ml_engine", "DeepSeek",
        "latency", "owner-suite", runner="ml_engine/tests"),
    BenchmarkSpec(
        "KNOW-RAG", "RAG retrieval", "knowledge_security", "Qwen",
        "latency", "owner-suite", runner="knowledge_security/tests"),
    BenchmarkSpec(
        "KNOW-PRIVACY", "Privacy detection", "knowledge_security", "Qwen",
        "latency", "owner-suite", runner="knowledge_security/tests"),
    BenchmarkSpec(
        "KNOW-REDACT", "Data redaction", "knowledge_security", "Qwen",
        "latency", "owner-suite", runner="knowledge_security/tests"),
    BenchmarkSpec(
        "KNOW-MULTIMODAL", "Multimodal processing", "knowledge_security",
        "Qwen", "latency", "owner-suite",
        runner="knowledge_security/tests"),
    BenchmarkSpec(
        "KNOW-VECTOR", "Vector database retrieval", "knowledge_security",
        "Qwen", "latency", "owner-suite",
        runner="knowledge_security/vector_store + tests"),
    BenchmarkSpec(
        "TWIN-EXEC", "Digital twin execution", "digital_twin", "Cline",
        "latency", "owner-suite",
        runner="digital_twin/benchmarks/latency_benchmark.py",
        notes="Cline's BenchmarkHarness — lightweight/standard/extended"),
    BenchmarkSpec(
        "MEM", "Memory consumption", "digital_twin", "Cline",
        "memory", "owner-suite",
        runner="digital_twin/benchmarks/memory_benchmark.py"),
    BenchmarkSpec(
        "FE-RENDER", "Frontend page rendering", "frontend", "OpenCode",
        "vitals", "owner-suite",
        runner="frontend/tests/performance-browser.mjs",
        notes="requires fixture server (SENTINEL_PERF_URL, loopback only)"),
    BenchmarkSpec(
        "FE-CHART", "Chart rendering", "frontend", "OpenCode",
        "vitals", "owner-suite",
        runner="frontend/tests/performance-browser.mjs"),
    BenchmarkSpec(
        "FE-GRAPH", "Graph visualization", "frontend", "OpenCode",
        "vitals", "owner-suite",
        runner="frontend/tests/performance-browser.mjs"),
    BenchmarkSpec(
        "FE-VITALS", "LCP / INP / CLS", "frontend", "OpenCode",
        "vitals", "owner-suite",
        runner="frontend/tests/performance-browser.mjs",
        notes="real-browser fixture measurements; mock mode only pre-Phase 8"),
    BenchmarkSpec(
        "FE-BUNDLE", "Frontend bundle size", "frontend", "OpenCode",
        "startup", "owner-suite",
        runner="next build output / frontend-tests.yml production-build"),
    BenchmarkSpec(
        "SVC-STARTUP", "Service startup time", "infrastructure", "Cline",
        "startup", "owner-suite",
        runner="docker healthchecks / backend verification", ),
    BenchmarkSpec(
        "GPU", "GPU consumption", "ml_engine", "DeepSeek",
        "memory", "planned",
        notes="no GPU in CI/dev environment; recorded only when CUDA is "
              "actually present — never assumed"),
)

BY_ID = {b.id: b for b in BENCHMARKS}


def validate_registry() -> list[str]:
    """Return a list of registry problems (empty = valid)."""
    problems = []
    ids = [b.id for b in BENCHMARKS]
    if len(ids) != len(set(ids)):
        problems.append("duplicate benchmark ids")
    for b in BENCHMARKS:
        if b.status == "wired" and ":" not in b.runner:
            problems.append(f"{b.id}: wired benchmark needs module:callable")
        if b.status == "planned" and b.runner:
            problems.append(f"{b.id}: planned benchmark must not have a runner")
        if b.status == "owner-suite" and not b.runner:
            problems.append(f"{b.id}: owner-suite needs an evidence pointer")
        if b.thresholds and b.thresholds.get("provisional") is not True:
            problems.append(f"{b.id}: thresholds must stay provisional")
    return problems
