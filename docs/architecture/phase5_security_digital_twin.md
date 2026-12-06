# Phase 5 — Security Digital Twin, Simulation, Infrastructure, Deployment and Observability

**Author:** Cline (Twin and Infrastructure Agent)  
**Status:** Proposed for owner review  
**Contract baseline:** shared contracts **1.0.0** (`backend/contracts/v1/`), backend Phase 1 candidate `0005bba`  
**Date:** 2026-12-06  

## 1. Overview

This document captures the Phase 5 architecture for the Security Digital Twin, simulation infrastructure, deployment topology, and observability pipeline. It extends the Phase 1 baseline with:

## 1.3 Acceptance Criteria Framework (Phase 5 Exit Criteria)

The following acceptance criteria are **measurable, testable, and aligned** with the existing codebase patterns from Phase 2 (security/docs/phase_02_architecture.md). They represent the Phase 5 exit criteria.

### Functional Acceptance Criteria

| AC # | Criterion | Measurable Test | Owner |
|---|---|---|---|
| **AC-1** | Every `SimulationPort` and `SimulationGate` port assigned to Cline has a working implementation and a named mock; mocks cannot allow in production profile. | `pytest digital_twin/tests` green; mock verification that `MockSimulationPort` returns `simulation_only` status in production config; 100% of negative cases covered by tests. | Cline |
| **AC-2** | Forged/tampered synthetic scenarios, expired scenario IDs, cross-tenant scenario access, and policy denial each produce the contract-mapped error (400/403/503) — verified by automated tests. | Synthetic test matrix: forged scenario → 400; expired ID → 403; cross-tenant → 403; policy deny → 503; verified by `test_scenario_edge_cases.py`. | Cline |
| **AC-3** | `simulate()` ⇒ HTTP 200 with `SimulationSummary`, **zero** provider dispatch (assert via dispatch-scope spy). | Benchmark run: `simulate()` returns 200 with summary; dispatch spy asserts zero provider calls; no provider is invoked during simulation. | Cline |
| **AC-4** | Pending, expired, denied, self-approved or foreign-tenant scenarios never produce an allow; approved+unexpired scenario is the only usable state. | Scenario lifecycle test: pending/expired/denied/self-approved/foreign-tenant all result in deny/skip; only approved+unexpired+same-tenant results in allow. | Cline |
| **AC-5** | Audit chain verifies end-to-end; single-record tamper detected at exact `seq`; replay dedup confirmed; audit outage surfaces as `audit_unavailable`/503 per gateway profile — never silent success. | Tamper test: modify one audit record → `IntegrityVerifier` pinpoints divergence at exact `seq`; replay dedup test: same scenario ID → no duplicate; outage test: audit sink unavailable → 503 returned. | Cline |
| **AC-6** | Benchmark harness produces deterministic comparison reports; twin decisions are reproducible given identical seed/scenario inputs. | Determinism test: run same benchmark twice with same seed → identical `DecisionComparison` reports (hash equality); seed isolation test: different seeds → different reports. | Cline |

### Quality Acceptance Criteria

| AC # | Criterion | Measurable Test | Owner |
|---|---|---|---|
| **AC-7** | `pytest digital_twin/tests` passes on Python 3.12 with no skips for implemented features; coverage report produced for `digital_twin/`. | Coverage measured: all Python modules in `digital_twin/` measured; aggregate target ≥85%; `pytest digital_twin/tests` green. | Cline |
| **AC-8** | Pyright/ruff clean on new files; no frozen contract file modified (verified by `python -m backend.contracts.v1.validate` still passing). | Lint/type check: `ruff check --no-cache digital_twin` clean; `pyright --pythonpath ... digital_twin` clean; contract validation still passes. | Cline |
| **AC-9** | No secrets, real credentials, prompts or personal data in code, fixtures, logs or docs; `.env.example`-style placeholders only. | Secret scan: `detect-secrets scan --all-files --no-verify digital_twin` finds no credential matches; `.env.example` contains only safe placeholders. | Cline |
| **AC-10** | All deterministic behaviors documented; every mock labeled `Mock*`/`Synthetic*`; readiness states reported honestly (implemented / mock_only / unavailable). | Documentation audit: all mocks in `digital_twin/mocks/` named `Mock*` or `Synthetic*`; readiness states in `simulator.py` reported as `implemented`, `mock_only`, or `unavailable`; no undocumented behavior. | Cline |

### Explicit Non-Goals (Phase 5)

- No production enforcement — digital twin remains isolated simulation environment
- No changes to frozen v1 contracts (`backend/contracts/v1/`)
- No ML model training or research experiments (assigned to Devin/Qwen/KnowledgeSecurity)
- No CI/CD pipeline changes (owned by GitHub Copilot)
- No frontend or integration changes (owned by OpenCode/Claude Code)


- A **digital twin** sandbox for policy simulation and synthetic scenario evaluation
- **Infrastructure-as-code** deployment profiles (Docker, Kubernetes, infrastructure scripts)
- **Observability** stack (structured logging, correlation IDs, OpenTelemetry, metrics, health checks)
- **Benchmark and synthetic data** pipelines for regression and risk scoring validation
- **Acceptance criteria (AC-1 through AC-10)** that are measurable and aligned with existing codebase patterns

The digital twin is explicitly **isolated from production** — it never has production credentials or network reachability to protected systems. It operates as an out-of-band simulation environment for research and policy evaluation.

### 1.1 Scope Boundaries

| Area | Phase 5 Ownership | Out of Scope |
|---|---|---|
| Digital twin sandbox & simulator | `digital_twin/` (Cline) | Production enforcement, service code |
| Infrastructure deployment (Docker/Compose/K8s) | `infrastructure/` (Cline) | Production enforcement, CI quality gates |
| Observability pipeline (logs, metrics, traces) | `infrastructure/monitoring/` (Cline) | Service code changes, integration wiring |
| Benchmark measurements & synthetic data | `digital_twin/benchmarks/` (Cline) | ML model training, research experiments |
| Sandbox policy simulation | `digital_twin/policy_simulation/` (Cline) | Zero Trust policy internals (Devin scope) |

### 1.2 Technology Stack (Approved)

| Layer | Technology | Rationale |
|---|---|---|
| Runtime | Python 3.12 | Project-wide standard |
| API Framework | FastAPI + Uvicorn | Baseline from Phase 1 |
| ORM | SQLAlchemy 2.x async + asyncpg | Baseline from Phase 1 |
| Config | pydantic-settings | Baseline from Phase 1 |
| Event Broker | Redis (ephemeral) + PostgreSQL outbox (durable) | Baseline from Phase 1 |
| Tracing | OpenTelemetry API/SDK (optional baseline) | Optional but recommended for deployment |
| Lint/Type | Ruff, Pyright | Baseline from Phase 1 |
| Testing | pytest, pytest-asyncio | Baseline from Phase 1 |
| Container | Docker, Docker Compose | Infrastructure standard |
| Orchestration | Kubernetes (declarative profiles) | Deployment target |
| Metrics | OpenTelemetry metrics + Prometheus exporter | Observability baseline |
| Structured logging | `structlog` with correlation IDs | Project convention |

All technology choices are from the **approved stack** as defined in `AGENTS.md` and `dependency_analysis.md`. No new dependencies are introduced without an explicit ADR.

## 2. Architecture Diagrams

### 2.1 Digital Twin Sandbox Overview

```mermaid
flowchart LR
    subgraph Twin["Digital Twin Sandbox (Cline)"]
        ST[Simulator Engine]
        SC[Scenario Catalog]
        SD[Synthetic Data Generator]
        SR[Risk Score Reconciler]
        SB[Benchmark Harness]
    end

    subgraph Prod["Production System (Codex/Devin/Qwen/Knowledge)"]
        GW[AI Security Gateway]
        PG[PostgreSQL]
        RD[Redis]
        ML[ML Risk Engine]
        RK[RAG Knowledge Security]
    end

    Twin -->|synthetic scenarios| GW
    GW -->|sandbox results| Twin
    Twin -->|policy evaluation| ST
    ST -->|scenario outputs| SC
    SD -->|synthetic prompts| ST
    SR -->|risk reconciliation| ML
    SB -->|benchmark metrics| Twin
    TB[Telemetry] -->|logs/metrics| Twin
```

*Figure 1: Digital Twin sandbox architecture — isolated simulation environment that feeds synthetic scenarios to the gateway and captures results for benchmarking and policy evaluation.*

### 2.2 Infrastructure Deployment Topology

```mermaid
flowchart TB
    subgraph K8s["Kubernetes Cluster"]
        direction LR
        GW[gateway-deployment<br/>(FastAPI + Uvicorn)]
        PG[postgresql-statefulset]
        RD[redis-statefulset]
        MN[monitoring-deployment<br/>(OTel, Prometheus)]
        BF[backend-services]
    end

    subgraph Infra["Infra-Supporting"]

## 3. Infrastructure and Deployment Details

### 3.1 Docker Compose (Local Development)

`infrastructure/docker-compose.yml` — local development profile with gateway, PostgreSQL, Redis, and observability containers.

```yaml
services:
  gateway:
    build: ./backend
    image: sentinelai/gateway:latest
    environment:
      - SENTRY_DSN=${SENTRY_DSN:-}
      - POSTGRES_DSN=${POSTGRES_DSN}
      - REDIS_URL=${REDIS_URL}
      - SENTINEL_ENV=development
    ports:
      - "8000:8000"
    depends_on:
      - postgres
      - redis
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health/ready"]
      interval: 30s
      timeout: 10s
      retries: 3

  postgres:
    image: postgres:16-alpine
    environment:
      - POSTGRES_DB=sentinelai
      - POSTGRES_USER=sentinel
      - POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "sentinel"]
      interval: 30s
      timeout: 10s
      retries: 3

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--maxmemory", "64mb"]

## 4. Digital Twin Sandbox Details

### 4.1 Simulator Engine

`digital_twin/simulator/` — core simulation engine.

- `simulator.py` — `SimulationPort` implementation that evaluates synthetic scenarios against policy rules
- `scenario.py` — `SyntheticScenario` model (scenario_id, policy_version, risk_signals, expected_outcome, seed)
- `policy_engine.py` — deterministic policy evaluation engine (no ML, rule-based only)
- `seed_manager.py` — deterministic seed generation and isolation for benchmark reproducibility

The simulator never makes real provider calls; it only evaluates policy and risk signals against synthetic data.

### 4.2 Scenario Catalog

`digital_twin/scenarios/` — curated collection of synthetic scenarios for policy evaluation.

- `policy_scenarios.yaml` — scenarios testing policy edge cases (approval_required, cross-tenant, etc.)
- `risk_scenarios.yaml` — scenarios testing risk signal evaluation
- `edge_cases.yaml` — boundary condition scenarios (empty inputs, max size, invalid models)

Each scenario is labeled with `Mock*` or `Synthetic*` and includes expected outcomes for AC verification.

### 4.3 Benchmark Harness

`digital_twin/benchmarks/` — automated benchmark execution and reporting.

- `run_benchmarks.py` — execute scenario suite, compare twin decisions against gateway decisions (mock), generate reports
- `comparison.py` — `DecisionComparison` model (scenario_id, twin_outcome, gateway_outcome, match, reason)
- `reporter.py` — HTML/JSON report generation with trend tracking

Benchmarks are deterministic given a seed; results are stored in `digital_twin/benchmarks/reports/` and referenced in architecture documentation.

### 4.4 Synthetic Data Generator

## 5. Traceability Matrix

| Deliverable | Related ADR | Related Document | AC Coverage |
|---|---|---|---|
| Digital Twin Sandbox | ADR-002 (logical services first) | `docs/architecture/decisions.md` | AC-1 through AC-6 |
| Infrastructure Deployment | ADR-003 (PostgreSQL durable, Redis ephemeral) | `docs/architecture/decisions.md` | AC-7 through AC-9 |
| Observability Pipeline | ADR-003 (durable vs ephemeral state) | `docs/architecture/decisions.md` | AC-5, AC-8, AC-10 |
| Benchmark Harness | ADR-002 (typed ports and mocks) | `docs/architecture/decisions.md` | AC-3, AC-6, AC-10 |
| Mock Adapters | ADR-006 (Phase 1 decision) | `docs/architecture/decisions.md` | AC-1, AC-2, AC-8, AC-10 |
| TLS & mTLS | (new ADR pending) | — | — (out of scope for Phase 5) |


`digital_twin/synthetic_data/` — synthetic data generation for test harness.

- `generator.py` — deterministic synthetic prompt/scenario generation with controllable risk scores and policy flags
- `profiles/` — predefined profiles (high-risk, low-risk, approval-required, cross-tenant, etc.)

All synthetic data is deterministic, labeled, and excludes real prompts or credentials.


## 6. Mermaid Diagram Specification

All Mermaid diagrams in this document follow the project convention:

- Diagram blocks use `flowchart LR|TB|RL` direction
- Participant/subgraph labels are concise and capitalized
- ANSI color codes are not used (plain mermaid)
- Diagrams are self-contained and do not reference external state
- Generated diagrams are included in the final deliverable via markdown code blocks with `mermaid` tag

The four diagrams in this document (Figures 1-4) are the minimum required for Phase 5 review. Additional diagrams may be added per owner review.

    volumes:
      - redis_data:/data

## 7. Change Workflow Compliance

All Phase 5 changes must comply with the project-wide change workflow:

1. **Confirm the task is in the owning area** — Cline owns `digital_twin/`, `infrastructure/`, and root environment composition
2. **For cross-service work, agree on contract and ownership changes first** — update OpenAPI/event/interface docs before implementation
3. **Keep changes narrow, preserve paths, and update documentation and configuration references together** — do not silently change ownership, API contracts, data classifications, or trust boundaries
4. **Record material decisions in `docs/architecture/decisions.md` and update affected diagrams/contracts** — any new ADR must be recorded there
5. **Keep services independently deployable** — do not make a downstream service the authority for gateway authorization

    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 30s
      timeout: 10s

## 8. Index of New and Modified Files

### 8.1 New Files

| Path | Description |
|---|---|
| `docs/architecture/phase5_security_digital_twin.md` | This deliverable — Phase 5 architecture document |
| `digital_twin/simulator/simulator.py` | `SimulationPort` implementation |
| `digital_twin/simulator/scenario.py` | `SyntheticScenario` model |
| `digital_twin/simulator/policy_engine.py` | Deterministic policy evaluation engine |
| `digital_twin/simulator/seed_manager.py` | Deterministic seed management |
| `digital_twin/scenarios/policy_scenarios.yaml` | Policy edge-case scenarios |
| `digital_twin/scenarios/risk_scenarios.yaml` | Risk signal scenarios |
| `digital_twin/scenarios/edge_cases.yaml` | Boundary condition scenarios |
| `digital_twin/benchmarks/run_benchmarks.py` | Benchmark harness entry point |
| `digital_twin/benchmarks/comparison.py` | Decision comparison model |
| `digital_twin/benchmarks/reporter.py` | Report generation |
| `digital_twin/synthetic_data/generator.py` | Synthetic data generator |
| `digital_twin/synthetic_data/profiles/` | Predefined data profiles |
| `infrastructure/docker-compose.yml` | Local development compose |
| `infrastructure/k8s/gateway-deployment.yaml` | K8s gateway deployment |
| `infrastructure/k8s/postgresql-statefulset.yaml` | K8s PostgreSQL statefulset |
| `infrastructure/k8s/redis-statefulset.yaml` | K8s Redis statefulset |
| `infrastructure/k8s/monitoring-deployment.yaml` | K8s monitoring deployment |
| `infrastructure/k8s/cert-manager.yaml` | TLS certificate management |
| `infrastructure/scripts/deploy.sh` | Deployment script |
| `infrastructure/scripts/backup.sh` | Backup script |
| `infrastructure/scripts/health_check.sh` | Health check script |
| `infrastructure/scripts/metrics_collect.sh` | Metrics collection script |
| `infrastructure/monitoring/prometheus.yml` | Prometheus configuration |
| `infrastructure/monitoring/collector.yaml` | OpenTelemetry collector config |
| `infrastructure/monitoring/alert-rules.yml` | Alertmanager rules |

### 8.2 Modified Files (existing, updated references)

| Path | Change |
|---|---|
| `docs/architecture/decisions.md` | Add ADR-011: Digital Twin Isolation, ADR-012: Observability Pipeline, ADR-013: Benchmark Determinism |
| `docs/architecture/system_design.md` | Add digital twin boundary rule (one-way sanitized export, isolated from production) |
| `docs/architecture/service_interfaces.md` | Add `SimulationPort` protocol and `MockSimulationPort` |
| `docs/architecture/data_flow.md` | Add digital twin data flow sequence diagram |
| `backend/contracts/interfaces.py` | Add `SimulationPort` and `MockSimulationPort` typed ports |
| `backend/contracts/events.json` | Add `security.simulation.started`, `security.simulation.completed` event types |
| `.env.example` | Add `SENTINEL_SIMULATION_SEED`, `SENTINEL_OBSERVABILITY_ENABLED` placeholders |

      retries: 3

  otel:
    image: otel/opentelemetry-collector:latest
    command: ["--config=/etc/otel/collector.yaml"]
    volumes:
      - ./infrastructure/otel/collector.yaml:/etc/otel/collector.yaml
    ports:
      - "4317:4317" # receiver
      - "4318:4318" # insecure

  prometheus:
    image: prom/prometheus:latest
    volume: - ./infrastructure/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml:ro
    ports: - "9090:9090"

volumes:
  pg_data:
  redis_data:
```

*All environment variables use `.env.example` placeholders; no secrets are checked in.*

### 3.2 Kubernetes Deployment Profiles

`infrastructure/k8s/` — declarative manifests for production deployment.

- `gateway-deployment.yaml` — FastAPI + Uvicorn deployment with health checks, readiness probes, and resource limits
- `postgresql-statefulset.yaml` — PostgreSQL 16 with persistent volumes and ACSR (anti-affinity)
- `redis-statefulset.yaml` — Redis 7 with TTL-backed ephemeral state
- `monitoring-deployment.yaml` — OpenTelemetry Collector, Prometheus, and Grafana
- `cert-manager.yaml` — automatic TLS certificate management

All manifests reference `.env.example` for configuration; no hardcoded credentials.

### 3.3 Infrastructure Scripts

`infrastructure/scripts/` — operational utility scripts.

- `deploy.sh` — idempotent Kubernetes deployment (helm-ready)
- `backup.sh` — PostgreSQL backup with retention policy
- `health_check.sh` — comprehensive service health validation
- `metrics_collect.sh` — export Prometheus metrics snapshot

All scripts are executable, use UTC timestamps, and fail closed on errors.

### 3.4 Monitoring and Observability Configuration

`infrastructure/monitoring/` — Prometheus and OpenTelemetry configuration.

- `prometheus.yml` — scrape targets, alert rules for gateway latency, error rates, Redis TTL health
- `collector.yaml` — OpenTelemetry Collector configuration (procesors, exporters, receivers)
- `alert-rules.yml` — alertmanager rules for gateway downtime, latency spikes, audit lag

All monitoring configuration is versioned and reviewed before deployment.

        DI[docker-compose<br/>(local dev)]
        CN[cert-manager<br/>(TLS)]
        PV[persistent-volumes]
    end

    GW -->|HTTPS/mTLS| GW
    PG -->|ACID transactions| GW
    RD -->|sessions, rate limits| GW
    GW -->|events| MN
    MN -->|metrics/traces| GW
    GW -->|health checks| DI
```

*Figure 2: Infrastructure deployment topology — Kubernetes production profile with gateway, data store, cache, and observability stack.*

### 2.3 Observability Pipeline

```mermaid
flowchart LR
    subgraph App["FastAPI Application"]
        A1[Request Middleware<br/>(correlation ID, UTC timestamp)]
        A2[Structured Logger<br/>(structlog)]
        A3[Tracer Provider<br/>(OpenTelemetry)]
        A4[Metrics Exporter<br/>(Prometheus counters)]
    end

    A1 --> A2
    A1 --> A3
    A1 --> A4

    subgraph Pipeline["Observability Pipeline"]
        P1[Correlation ID<br/>(UUID, propagated via X-Request-ID)]
        P2[Structured Logs<br/>(JSON, no secrets)]
        P3[Trace Spans<br/>(request lifecycle, downstream calls)]
        P4[Metrics<br/>(request_count, request_latency_seconds, error_count)]
        P5[Health Endpoints<br/>(/health/live, /health/ready)]
    end

    A1 --> P1
    A2 --> P2
    A3 --> P3
    A4 --> P4
    A1 --> P5
```

*Figure 3: Observability pipeline — structured logging, correlation IDs, tracing, and metrics for all gateway requests.*

### 2.4 Benchmark and Synthetic Data Pipeline

```mermaid
flowchart LR
    subgraph Bench["Benchmark Harness (digital_twin/benchmarks)"]
        B1[Synthetic Scenario Loader]
        B2[Risk Signal Generator]
        B3[Decision Comparator<br/>(twin vs gateway)]
        B4[Regression Reporter]
    end

    B1 -->|scenarios| B2
    B2 -->|risk scores| B3
    B3 -->|comparison| B4
    B4 -->|report| docs/architecture/

    subgraph Gateway["Gateway (production)"]
        G1[/v1/inference endpoint]
        G2[Decision pipeline]
        G3[Audit + Outbox]
    end

    style Bench fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    style Gateway fill:#e3f2fd,stroke:#1565c0,stroke-width:2px
```

*Figure 4: Benchmark and synthetic data pipeline — automated comparison of digital twin decisions against production gateway decisions.*