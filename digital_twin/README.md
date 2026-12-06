# SentinelAI X — Digital Twin (`digital_twin/`)

Phase 5 (Cline) security digital twin: a fully synthetic, isolated
discrete-event simulation environment plus the HTTP API that drives it.
Everything here runs on fictional data and in-memory/mock services — no
production enforcement, no real credentials, no external targets.

## Architecture

```
api/app.py            FastAPI service (21 endpoints, contract v1.0.0)
  ├─ schemas.py       pydantic request/response models (extra="forbid")
  ├─ metrics.py       dependency-free Prometheus exporter (/metrics)
  ├─ alerting.py      AlertRule evaluator + grouping/dedup (13-rule catalog)
  ├─ backup_recovery.py  manifest-based backup/verify/restore engine
  └─ experiment_bridge.py  logs runs via DeepSeek's ExperimentTracker

simulator/            discrete-event engine (PurePythonEngine; SimPyEngine
                      optional when simpy installed)
  ├─ types.py         SimulationConfig, ResourceLimit, events, reports
  ├─ simulation_engine.py  lifecycle: init→ready→running→paused/completed/
  │                        failed/cancelled; checkpoint/restore; limits
  ├─ environment_manager.py  isolation policies (deny-by-default)
  ├─ virtual_enterprise.py   fictional org topology generation
  └─ virtual_agent.py        fictional agent definitions

synthetic_data/       deterministic generators (seed → identical output)
  ├─ data_generator.py       enterprise datasets (orgs→experiment metadata)
  ├─ agent_activity_generator.py  per-agent activity streams
  ├─ event_generator.py      TwinEvent envelopes (backend-compatible)
  └─ DATASET_CARD.md         dataset documentation

scenarios/            validation suites
  ├─ normal_operations/      baseline behavior scenarios
  ├─ authorization_validation/  policy decision correctness
  ├─ privacy_validation/     PII/redaction/vector-store isolation
  └─ reliability_validation/ failure injection + recovery

policy_simulation/    PolicyValidator + PolicyConfig + reports
benchmarks/           latency / memory / reliability / scalability harnesses
research_eval/        15-experiment registry + evaluate.py + results export
sandbox/              isolation helpers
```

## Simulation methodology

- **Engine**: heap-based discrete-event scheduler (`PurePythonEngine`),
  deterministic given `SimulationConfig.seed`. Lifecycle enforced by a
  state machine; illegal transitions raise. `ResourceLimit` bounds
  events/agents/environments/sim-seconds/CPU-seconds — violations end the
  run in `FAILED`, never silently.
- **Isolation**: `IsolationPolicy` is deny-by-default; environments,
  agents and services register explicitly; services are in-process mocks
  only (no network, no subprocess).
- **Events**: `TwinEvent` envelopes carry `correlation_id`,
  `organization_id`, `activity`, `severity`, `ground_truth` (kept
  separate from payload — never a feature).

## Scenario inventory

| Suite | Coverage |
|---|---|
| normal_operations | baseline task completion, latency, false-positive behavior (15 scenarios) |
| authorization_validation | correct/incorrect grant decisions, unauthorized denial (via real `AccessController`) |
| privacy_validation | PII detection/redaction, vector-store authz isolation (17 scenarios) |
| reliability_validation | injected failures, safe-failure behavior, recovery ticks (15 scenarios) |

## Synthetic data

See `synthetic_data/DATASET_CARD.md`. Seeded generation; `content_sha256`
provenance; fictional vocabularies only; export JSON/JSONL/CSV
(parquet requires optional `pyarrow`).

## Benchmarks

`benchmarks/` provides `BenchmarkHarness` (warmup + trials, bounded
concurrency, p50/p95 always, p99 only when n≥100) plus memory,
reliability and scalability sweeps. Profiles: `lightweight` (50 req /
10 s), `standard`, `extended`. Results include hardware block,
error_rate, peak memory and reproducibility hash.

## Resource requirements

- **Minimum (student laptop)**: Python ≥3.11, 2 CPU cores, 4 GB RAM —
  the twin is CPU-only; full suite runs in ~15 s on a 24-core/17 GB
  Windows dev host.
- **Optional**: `simpy` (SimPyEngine), `pyarrow` (parquet export),
  `torch`+CUDA (GPU benchmark path), `psutil` (CPU/mem sampling —
  gracefully absent otherwise).
- **Service**: uvicorn, port 8000, in-memory state (no DB).

## Reproducibility

- All generators/engines/scenarios accept `seed`; identical seed ⇒
  identical `reproducibility_hash` and dataset `content_sha256`
  (verified by research exp15 = 1.0 and dataset tests).
- Research results: `python -m digital_twin.research_eval.evaluate`
  writes `research_eval/results/phase5_research_results.json` +
  `RESULTS.md` (see RESULTS.md disclaimer — mock-kind experiments are
  heuristic, not verified detectors).
- Tests: `python -m pytest digital_twin/tests -q` → 137 passed, 1 skipped.

## Contracts & docs

- `docs/service_contracts.md` — full v1.0.0 endpoint contracts.
- Handoffs: `docs/agent_handoffs/handoff_phase5_{opencode,copilot,claude_code}.md`.
- Architecture: `docs/architecture/phase5_security_digital_twin.md`.
- Verification: `infrastructure/VERIFICATION.md`.
