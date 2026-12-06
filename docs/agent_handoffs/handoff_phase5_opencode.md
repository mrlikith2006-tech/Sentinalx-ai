# Phase 5 → OpenCode handoff: digital twin dashboard contracts

Owner of `frontend/`. Consume the twin API read-mostly; do NOT implement
server-side authorization or expose credentials in the browser.

## API surface (base `/twin/` via nginx, or direct service)

Auth: `Authorization: Bearer <token>` — production token from Phase 2;
dev stub `Bearer dev-<org_uuid>` only on localhost.

| View | Endpoint | Schema |
|---|---|---|
| Simulation list/status | `GET /v1/simulations?state=&offset=&limit=` | `Page<SimulationView>` |
| Simulation detail | `GET /v1/simulations/{id}` | `SimulationView` |
| Create simulation | `POST /v1/simulations` | `CreateSimulationRequest`→`SimulationView` |
| Lifecycle controls | `POST /v1/simulations/{id}/start|pause|resume|cancel` | →`SimulationView` |
| Config / agents | `POST .../config`, `POST .../agents` | see service_contracts.md |
| Event timeline | `GET /v1/simulations/{id}/events?offset=&limit=` | `Page<SimulationEventView>` |
| Result | `GET /v1/simulations/{id}/result` | `SimulationResultView` |
| History | `GET /v1/simulations/history` | `Page<HistoryEntry>` |
| Scenario catalog | `GET /v1/scenarios` | `Page<ScenarioInfo>` |
| Dataset generation | `POST /v1/datasets/generate` | `DatasetGenerateRequest`→`DatasetView` |
| Policy simulate | `POST /v1/policy/simulate` | `PolicySimulateRequest`→`PolicySimulateResponse` |
| Benchmarks | `POST /v1/benchmarks` (202) + `GET /v1/benchmarks/{job_id}` | `BenchmarkResultView` |
| Resources | `GET /v1/resources` | `ResourceReport` |
| Health | `GET /health`, `GET /metrics` | `HealthView`, Prometheus text |
| Alerts | `GET /v1/alerts` | `AlertCatalogView` |
| Research | `GET /v1/research/experiments`, `GET /v1/research/results` | experiment list + exported JSON |

OpenAPI: `GET /openapi.json` — generate TS client from it.

## Dashboard contracts to build

1. **Twin dashboard**: sim cards (name/state/clock/event_count), create
   form (name + scenario picker from `/v1/scenarios`), lifecycle buttons
   gated by state (start only when `pending`, pause only `running`…).
2. **Virtual enterprise visualization**: render `DatasetView.counts` +
   entity kinds; NO entity-level geometry exists yet — show aggregate
   counts per kind (orgs/departments/employees/agents/docs) only.
3. **Virtual agent visualization**: `AgentRegistration` list per sim;
   capabilities as chips; no runtime agent telemetry exists — display
   registered config only.
4. **Simulation controls**: state machine UI matching
   pending→running→paused/completed/failed/cancelled; disable illegal
   transitions client-side AND handle 409 `TwinError` gracefully.
5. **Event timeline**: poll `/events` (no WS yet); columns
   occurred_at/kind/severity/activity; correlation_id for grouping.
6. **Benchmark visualization**: submit → poll job; render stats
   (mean/p50/p95, p99 only when present — `-1`/`null` means n/a),
   throughput, error_rate, hardware block.
7. **Resource dashboard**: `ResourceReport` gauges — active sims,
   queued jobs, events processed, utilization ratios.
8. **Infrastructure health**: twin `/health` + `/metrics` is twin-only;
   platform health comes via Grafana (see MONITORING.md) — link out,
   don't re-implement.
9. **Research visualization**: `/v1/research/experiments` cards
   (id/title/kind badge — mock results MUST be visually distinguished)
   + `/v1/research/results` metric tables; respect `kind` labels and the
   `disclaimer` field — never present mock-kind results as verified.

## Rules

- Errors: parse `TwinError{code,message}`; show `code`, not raw HTTP.
- Pagination: use `offset`/`limit`/`has_more`; `limit≤200`.
- Never send org_id in body expecting override — server enforces caller org.
- Benchmark jobs: poll `GET /v1/benchmarks/{job_id}` until
  completed/failed; show `error` string on failure.
- All data is synthetic/fictional — label datasets `LicenseRef-SentinelAI-Synthetic-1.0`.
