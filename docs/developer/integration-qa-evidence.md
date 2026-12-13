# Integration QA Evidence — Phase 7 Foundation

Scope: project-wide integration *testing foundation* under `tests/integration/`.
This phase prepares and executes **component-level** boundary tests only. No
service wiring, no adapters, no cross-module architecture changes — final
integration is exclusively Claude Code's Phase 8 scope.

## What was built

| Component | Purpose |
|---|---|
| `tests/integration/conftest.py` | Shared fixtures: canonical org IDs, `bounded()` timeout helper, `LifecycleTracker`, identity/event factories |
| `tests/integration/suite_registry.py` | Registry of all 21 boundary pairs + 5 Phase-8 suites with mode, owners, notes |
| `tests/integration/build_report.py` | Renders `docs/developer/integration-report.md` (declared capability) |
| `tests/integration/test_*.py` | Boundary test files (below) |
| `tests/integration/test_phase8_boundaries.py` | Gated cross-service tests (`requires_integrated_system`) |

## Boundary coverage (21/21 pairs)

| ID | Pair | File | Mode | Result |
|---|---|---|---|---|
| INT-01 | backend ↔ database | test_backend_core_boundaries.py | mock-boundary | pass — memory stores; Postgres/Redis deferred |
| INT-02 | backend ↔ event manager | test_backend_core_boundaries.py | component-live | pass — real EventManager/MemoryTransport |
| INT-03 | backend ↔ authorization | test_backend_core_boundaries.py | component-live | pass — api_access adapter over real AccessController |
| INT-04 | backend ↔ ML inference | test_backend_domain_boundaries.py | mock-boundary | pass — DomainService.submit protocol; recording doubles |
| INT-05 | backend ↔ knowledge/RAG | test_backend_domain_boundaries.py + test_knowledge_boundaries.py | component-live | pass — real RetrievalValidator + LocalVectorStore |
| INT-06 | backend ↔ privacy | test_backend_domain_boundaries.py + test_knowledge_boundaries.py | component-live | pass — real PrivacyEngine at the privacy port |
| INT-07 | backend ↔ digital twin | test_backend_domain_boundaries.py | mock-boundary | pass — submit protocol only; real HTTP is INT-P8-01 |
| INT-08 | identity ↔ authorization | test_security_boundaries.py | component-live | pass — AgentRegistry → AccessController seam |
| INT-09 | authorization ↔ approvals | test_security_boundaries.py | component-live | pass — ApprovalEngine binding/single-use consume |
| INT-10 | authorization ↔ MCP gateway | test_security_boundaries.py | component-live | pass — ToolAuthorizer over real AccessController |
| INT-11 | ML inference ↔ risk | test_intelligence_boundaries.py | mock-boundary | pass — real InferenceResult DTO (MOCK origin) → risk_engine |
| INT-12 | behavioral ↔ trust | test_intelligence_boundaries.py | mock-boundary | pass — placeholder seam pinned (see findings) |
| INT-13 | graph ↔ risk | test_intelligence_boundaries.py | component-live | pass — real SecurityGraph → GraphRiskAnalyzer → risk_engine |
| INT-14 | RAG ↔ vector DB | test_knowledge_boundaries.py | component-live | pass — LocalVectorStore index/search/delete, org isolation |
| INT-15 | RAG ↔ privacy | test_knowledge_boundaries.py | component-live | pass — privacy port backed by real PrivacyEngine |
| INT-16 | multimodal ↔ privacy | test_knowledge_boundaries.py | component-live | pass — TextValidator privacy denial is fail-closed |
| INT-17 | twin ↔ simulation events | test_twin_research_boundaries.py | component-live | pass — real PurePythonEngine event stream |
| INT-18 | research ↔ MLflow | test_twin_research_boundaries.py | mock-boundary | pass — real ExperimentTracker local backend; MLflow server absent |
| INT-19 | frontend ↔ backend API | test_frontend_infra_boundaries.py | component-live | pass — Envelope/error contract via TestClient |
| INT-20 | frontend ↔ WebSocket | test_frontend_infra_boundaries.py | component-live | pass — real ws connect, org scoping, 1008 policy closes |
| INT-21 | infrastructure health | test_frontend_infra_boundaries.py | component-live | pass — live/ready endpoints, no internals leaked |

## Executed results

```
pytest tests/integration -q
240 passed, 8 skipped, 1 xfailed
```

- 8 skips = Phase-8 gated tests (no `SENTINEL_E2E_URL`/`SENTINEL_DATABASE_URL`/
  `SENTINEL_QDRANT_URL`/`SENTINEL_MLFLOW_URL` on this host) — correctly
  reported as awaiting Phase 8, not failures.
- 1 xfail = pre-existing `test_twin_api_qa.py::test_policy_simulate_invalid_config_is_4xx`
  (D-TWIN-6, owner: Cline) — strict xfail, unrelated to this foundation.
- `ruff check tests/integration/` → clean.
- `python -m tests.integration.build_report` → `docs/developer/integration-report.md`.

## Phase 8 handoff (Claude Code exclusive)

`test_phase8_boundaries.py` contains gated stubs for:

- INT-P8-01 backend ↔ twin real HTTP proxy (`SENTINEL_E2E_URL`)
- INT-P8-02 backend ↔ Postgres/Redis (`SENTINEL_DATABASE_URL`)
- INT-P8-03 RAG ↔ Qdrant (`SENTINEL_QDRANT_URL`)
- INT-P8-04 research ↔ MLflow server (`SENTINEL_MLFLOW_URL`)
- INT-P8-05 full assembled-system smoke (`SENTINEL_E2E_URL`)

These consume an already-integrated deployment; they do not wire services.

## Findings / honest limitations

- **INT-12 documented gap**: `ml_engine/behavioral_analysis/` modules are
  0-byte stubs and `TrustSignals.behavioral` is an explicit placeholder the
  baseline scorer ignores. Pinned by test — behavioral intelligence → trust
  assessment is **not wired**; revisit when DeepSeek implements detectors.
- **Suspended-agent seam (INT-08)**: `AccessController.check` is
  grant-bound only; agent lifecycle state (suspended/revoked) is enforced at
  the identity/gateway layer, not inside authz. Pinned explicitly so the
  composition requirement is visible to integrators.
- **Approval ≠ permission (INT-09)**: an APPROVED approval never creates an
  `AccessController` grant — verified; execution-time `consume()` re-validates
  action/resource/hash/context/policy bindings and is single-use.
- **WS frame type**: live frames are `dashboard.event` /
  `dashboard.connected` (not `dashboard.notification`); org scoping verified —
  foreign-org events are never delivered.
- **Vector store**: `LocalVectorStore` is the dev/test double implementing
  the Qdrant surface; real Qdrant path is INT-P8-03 (cygrpc unavailable locally).
- **MLflow**: `mlflow` package absent; `ExperimentTracker` local backend used
  for INT-18 — real tracking server is INT-P8-04.
- **Inference**: `InferenceResult` exercised as a typed DTO with MOCK origin;
  no torch model was loaded. DeepSeek's real inference path remains Phase 8.
- Component-live ≠ deployed integration: all tests are in-process; no
  Docker, no network, no external services were used.

## Mock labeling

Every mock-based suite is declared in `suite_registry.py` (`mode:
mock-boundary`) and labeled in-file: recording `DomainService` doubles,
`MockRiskHistory`, deterministic hash-embedding `EmbedFn`, MOCK-origin
`InferenceResult`, synthetic benchmark dicts, fixed synthetic `Identity`.
`test_suite_registry.py` enforces that mock-boundary files contain explicit
mock labeling.
