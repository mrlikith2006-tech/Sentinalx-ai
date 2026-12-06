# Digital Twin Service Contracts — v1.0.0 (Phase 5 finalization)

Base URL (dev): `http://127.0.0.1:<twin-port>` — compose service `digital_twin`,
nginx route `/twin/` (prefix stripped → `/v1/...`). OpenAPI: `/openapi.json`.
Metrics: `/metrics` (Prometheus text). Liveness: `/health`.

All endpoints: **REST/JSON**, request/response schemas are pydantic
`extra="forbid"` models in `api/schemas.py`. AuthN: `Authorization: Bearer`
(dev stub `Bearer dev-<org_uuid>`; production = Phase 2 token verify).
AuthZ: org-scoped — every object carries `organization_id`; cross-org
access → 404 (reads) / 403 (creates). No arbitrary command execution;
scenario/config surfaces are enum- and bound-validated.

Common error envelope `TwinError{code,message,correlation_id}` with codes:
`twin.not_found|invalid_input|unauthorized|forbidden|conflict|timeout|
unavailable|not_implemented`. Timeouts: job execution 300s (JobManager),
HTTP handlers bounded by uvicorn; long work is async-job based (202 + poll).

---

## 1. VirtualEnterpriseConfig (embedded in dataset/simulation requests)

- **Responsibility**: declarative size/shape of a fictional enterprise.
- **Request schema**: `VirtualEnterpriseConfig{orgs≤50, departments_per_org≤20,
  employees_per_dept≤200, agents_per_org≤50, docs_per_dept≤100, seed}`.
- **Response**: embedded — produces `GeneratedDataset` (entities + provenance).
- **Protocol**: REST JSON. **AuthN**: bearer. **AuthZ**: org member.
- **Errors**: `invalid_input` on bound violations. **Timeout**: <30s typical.
- **Failure**: validation error → 400 TwinError; generation is in-memory,
  no external deps. **Resources**: CPU/memory scale with entity counts.
- **Deps**: none (pure synthetic). **Example**: `{"orgs":3,"seed":42}`.
- **Version**: v1 additive-only. **Acceptance**: bounds enforced; deterministic
  per seed; `content_sha256` stable.

## 2. Virtual agent configuration — `AgentRegistration`

- **Responsibility**: register a named fictional agent on a simulation.
- **Request**: `AgentRegistration{name≤128, role≤64, capabilities[]}`.
- **Response**: `SimulationView` (agents list internal).
- **Protocol/AuthN/AuthZ**: REST; bearer; same-org write.
- **Errors**: 404 unknown sim; 409 if terminal state (implicit via sim state).
- **Timeout/failure**: synchronous, <100ms; in-memory append only.
- **Deps**: simulation must exist. **Example**: `{"name":"sentinel-bot","role":"analyst"}`.
- **Acceptance**: registration persists on sim record; no execution effect
  until start (documented limitation).

## 3. Simulation creation — `POST /v1/simulations`

- **Responsibility**: create PENDING simulation in caller's org.
- **Request**: `CreateSimulationRequest{name, scenario_id?, config?, organization_id?}`.
- **Response**: `SimulationView` 201.
- **Errors**: 400 `unknown_scenario`; 403 `cross_org_creation_denied`.
- **Timeout**: <100ms. **Failure**: state stays PENDING; no side effects.
- **Deps**: SCENARIO_REGISTRY validation. **Example**: `{"name":"baseline-run","scenario_id":"routine_assistant_requests"}`.
- **Acceptance**: org enforced server-side; scenario validated; idempotent? NO — each POST creates new sim (documented).

## 4. Scenario registration — `GET /v1/scenarios`

- **Responsibility**: expose registered scenario catalog (read-only;
  registration itself is code-level via SCENARIO_REGISTRY — no runtime
  arbitrary registration, by design).
- **Response**: `Page<ScenarioInfo>` — id, objective, participants,
  resources, expected_outcomes, seed, time_limit, suite.
- **Protocol/AuthN/AuthZ**: GET; bearer; any org member.
- **Errors**: 401 only. **Timeout**: <50ms. **Failure**: n/a (static registry).
- **Deps**: normal_operations registry (authz/privacy/reliability suites
  exposed via research_eval metadata, not scenario execution).
- **Acceptance**: lists all 15 normal-ops scenarios; pagination works.

## 5. Simulation execution — `POST /v1/simulations/{id}/start`

- **Responsibility**: transition PENDING→RUNNING; submit `_run_simulation`
  to JobManager (semaphore 4, timeout 300s).
- **Request**: none (path param). **Response**: `SimulationView`.
- **Errors**: 404, 409 `invalid_state_transition`.
- **Timeout**: ack <100ms; job bounded 300s → `failed/job_timeout`.
- **Failure**: job failure recorded; sim state reflects outcome on result poll.
- **Deps**: ScenarioRunner / EventGenerator (synthetic only).
- **Acceptance**: only PENDING→RUNNING; job queued; metrics counters emitted.

## 6. Lifecycle management — pause/resume/cancel/config

- `POST .../pause` RUNNING→PAUSED; `.../resume` PAUSED→RUNNING;
  `.../cancel` any non-terminal→CANCELLED (cancels job);
  `POST .../config` PENDING-only `SimulationConfigRequest{seed,duration_seconds≤3600,max_events≤1e6,resource_limits}`.
- **Errors**: 409 `cannot_pause|cannot_resume|already_terminal|simulation_already_started`.
- **Acceptance**: legal transitions only; cancel propagates to JobManager.
- **Limitation**: pause/resume are state flags — engine checkpointing is
  NOT implemented (documented; engine runs to completion in job).

## 7. Simulation event streaming — `GET /v1/simulations/{id}/events`

- **Responsibility**: paginated event retrieval (pull model; no WS push yet —
  WS endpoint `/api/v1/ws` is backend's, twin WS deferred to integration).
- **Response**: `Page<SimulationEventView>{event_id,occurred_at,kind,severity,activity,correlation_id}`.
- **Pagination**: `offset`/`limit≤200`. **Errors**: 404.
- **Acceptance**: events bounded to first 200 generated; `has_more` correct.

## 8. Status retrieval — `GET /v1/simulations/{id}` + `GET /v1/simulations`

- **Response**: `SimulationView` / `Page<SimulationView>`; filters `state`,
  pagination. **Errors**: 404 cross-org (isolation). **Timeout** <50ms.
- **Acceptance**: org filtering enforced; state enum stable.

## 9. Result retrieval — `GET /v1/simulations/{id}/result`

- **Response**: `SimulationResultView{simulation_id,state,report,completed_at}`.
- **Failure**: `report={}` until job completes; `state` shows progress.
- **Acceptance**: report contains scenario outcome + metrics on completion.

## 10. Synthetic dataset generation — `POST /v1/datasets/generate`

- **Request**: `DatasetGenerateRequest{config:VirtualEnterpriseConfig, export_format:json|jsonl|csv}`.
- **Response**: `DatasetView{dataset_id,version,counts,content_sha256,entities,license_id}` 201.
- **Errors**: 400 bounds; 403. **Timeout**: <30s for max config.
- **Failure**: in-memory only — dataset NOT persisted/exported to client
  (limitation: view returns metadata; file export deferred).
- **Deps**: SyntheticDataGenerator (deterministic, fictional-only,
  `LicenseRef-SentinelAI-Synthetic-1.0`). **Acceptance**: provenance +
  sha256 returned; seed reproducibility.

## 11. Policy simulation — `POST /v1/policy/simulate`

- **Responsibility**: read-only compare of two PolicyConfigs via Devin's
  real AccessController — never modifies active policies.
- **Request**: `PolicySimulateRequest{baseline,candidate,requests≤500}`
  (dicts validated into PolicyConfig/SyntheticRequest).
- **Response**: `PolicySimulateResponse{comparison,report_hash}`.
- **Errors**: 400 schema; 403. **Timeout**: <30s (≤500 requests).
- **Acceptance**: comparison includes decision flips + recommendation
  metadata with `requires_human_review`; report_hash deterministic.

## 12. Benchmark execution — `POST /v1/benchmarks` (202) + `GET /v1/benchmarks/{job_id}`

- **Request**: `BenchmarkRequest{benchmark:latency|memory|scalability|reliability, profile:lightweight|standard|extended, seed, params}`.
- **Response**: `BenchmarkResultView{job_id,benchmark,status,result,error}`.
- **Errors**: 202 queued; job `failed` carries error string; 404 unknown job.
- **Timeout**: job 300s cap; profiles bounded (max_requests, max_seconds).
- **Failure**: isolated job; no uncontrolled load (synthetic workloads only).
- **Deps**: `digital_twin/benchmarks/*` (fixed import bug v1.0.1).
- **Acceptance**: p50/p95 always, p99 only n≥100; hardware metadata recorded.

## 13. Benchmark result retrieval — covered by #12 GET.

## 14. Resource utilization — `GET /v1/resources`

- **Response**: `ResourceReport{organization_id,active_simulations,queued_jobs,events_processed,resource_limits,utilization}`.
- **Acceptance**: org-scoped counts; utilization ratios 0..1+.

## 15. Service health — `GET /health` + `GET /metrics`

- **Response**: `HealthView{status:healthy|degraded|unavailable,version,uptime_seconds,checks{engine,job_manager,scenarios,benchmarks}}`.
- **Metrics**: Prometheus text — `twin_http_requests_total`,
  `twin_http_request_duration_seconds`, `twin_simulations_total`,
  `twin_simulations_running`, `twin_jobs_completed_total`,
  `twin_uptime_seconds` (bounded labels only).
- **Acceptance**: checks dict all-true when healthy; compose HEALTHCHECK
  targets `/health`.

## 16. Infrastructure alert reporting — `GET /v1/alerts`

- **Response**: `AlertCatalogView` — 13 rules {name,severity,window_seconds,description}.
- **Note**: definitions only; live firing is Prometheus+Alertmanager's job.
  Synthetic evaluation harness: `api/alerting.py` (test-only).
- **Acceptance**: catalog matches ALERT_CATALOG.md; severities bounded.

## 17. Research experiment metadata — `GET /v1/research/experiments` + `GET /v1/research/results`

- **Experiments**: `ResearchExperimentList` — 15 specs {id,title,kind
  (component|mock|integration_deferred),description,default_trials}.
- **Results**: exported `phase5_research_results.json` (404 until exported);
  contains disclaimer + per-experiment float metrics only.
- **Acceptance**: kinds honest; no fabricated metrics; sentinel −1.0 = n/a.

---

## Version compatibility

- Contract version `0.1.0` (service) / schemas v1 — additive-only changes;
  breaking changes need Codex approval + parallel version per AGENTS.md.
- `TwinErrorCode` enum is closed; new codes are additive.

## Global acceptance criteria

1. Every endpoint enforces bearer authN + org scoping (tested).
2. No endpoint executes arbitrary commands or accepts unrestricted config.
3. All responses validate against declared pydantic schemas.
4. Errors use `TwinError` envelope; no stack traces leak.
5. Long work is job-based with timeout + cancellation.
6. Cross-org access returns 404/403 — never data.
