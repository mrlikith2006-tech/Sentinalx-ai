# Cline — Digital twin and infrastructure — contract 1.0.0

**Ownership:** digital_twin/ and infrastructure/. Run isolated synthetic simulations, collect measurements and supply deployment infrastructure and readiness probes.

| Contract ID | Responsibility and acceptance check |
|---|---|
| digital-twin | Submit scenario_ref and evidence_ref, return ServiceReceipt on real queue acceptance. Validate synthetic scenario ownership and apply resource limits. Twin downtime must not prevent unrelated production authorization. |
| benchmark | Backend GET exposes Benchmark with experiment_id, metric, unit and finite value. Cline supplies measurements linked to the correct experiment and unit. Verify deterministic fixture identity and tenant scope. |
| infra-readiness | Probe gateway readiness after migrating PostgreSQL to the backend's expected head. Test unavailable database gives 503 and healthy migrated database gives 200. Use liveness separately for process monitoring. |

## Dependencies, security and readiness

Depends on synthetic scenario catalog, Qwen's opaque dataset references, resource isolation, backend event and metadata APIs, PostgreSQL and optional Redis. Do not use production credentials or send simulation workload to a production tool. Real simulation queue, benchmark runs and deployment configuration are owner work. Read-only backend metadata and health routes are implemented.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.

## Phase 5 finalization (addendum)

Service API contract v1.0.0 is implemented and documented in
[digital_twin/docs/service_contracts.md](../../digital_twin/docs/service_contracts.md):
21 endpoints covering simulation lifecycle, datasets, policy simulation,
benchmarks, resources, health/metrics, alerts and research metadata —
all pydantic `extra="forbid"`, org-scoped, `TwinError` envelopes, job-based
long work (4 concurrent / 300s). New read endpoints added at finalization:
`GET /v1/scenarios`, `GET /v1/alerts`, `GET /v1/research/experiments`,
`GET /v1/research/results` (404 until `research_eval` export present).

Handoffs issued: [OpenCode](handoff_phase5_opencode.md) (dashboard
contracts), [GitHub Copilot](handoff_phase5_copilot.md) (test/acceptance
matrix), [Claude Code](handoff_phase5_claude_code.md) (integration spec).

Known contract-level limitations (documented, not breaking):
- pause/resume are state flags — no engine checkpointing yet.
- dataset generate returns metadata view; file export deferred.
- authN is dev-stub (`Bearer dev-<org>`); Phase 2 wiring at integration.
- in-memory state; persistence swap deferred to integration.
- `_run_benchmark` import-path bug fixed (benchmarks live under
  `digital_twin/benchmarks/`, not `api/`).

No breaking changes to v1 contracts introduced; all additions additive.

## Phase 5 completion (final)

Full verification pass completed — see
[PHASE_5_COMPLETION_REPORT.md](PHASE_5_COMPLETION_REPORT.md) and
[infrastructure/VERIFICATION.md](../../infrastructure/VERIFICATION.md):
137 tests passing / 1 skipped, 92% coverage of `digital_twin/`, ruff
clean, mypy clean for Phase-5-owned files, pip-audit clean.
Defects fixed during verification: `SimulationReport` schema mismatch
(every `engine.run()` raised), stray `ResourceTracker` members, empty
`EventPublisher` protocol, benchmark profile narrowing, fastapi/starlette
CVE bump. Infrastructure delivered: compose environments, nginx, optional
K8s reference manifests, Prometheus/Grafana/Alertmanager, MLflow
research override, backup/recovery, cross-platform scripts, 15-experiment
research evaluation with exported results.

Phase 5 milestone proposed: **SentinelAI X v0.5.0** — pending human review;
not merged to main. Docker image builds, `compose config`, `nginx -t`,
K8s apply and live DB backup paths remain unverified (no Docker/nginx/
kubectl on dev host) — documented as blocked, not failed.
