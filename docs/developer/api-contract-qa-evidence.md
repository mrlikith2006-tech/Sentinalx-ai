# API & service contract QA evidence

Owner: GitHub Copilot (verification). No application contract was modified
to make tests pass — all checks are read-only against the frozen v1
surface (`backend/contracts/`, `freeze.json`) and each service's own
schema modules.

## Framework delivered (`tests/api_contract/`)

| File | Tests | Covers |
|---|---|---|
| `contract_discovery.py` | — | shared helpers: OpenAPI loader, model discovery, structural JSON-schema diff engine |
| `test_openapi_document.py` | 17 | OpenAPI 3.x integrity, operationIds, $ref resolution, request/response typing, bounded strings, enum hygiene, error envelope, pagination bounds (limit 1–100 / offset ≥0), security declarations, `/v1`+`/api/v1` versioning, auth scheme |
| `test_model_contracts.py` | ~1330 parametrized | every discovered `BaseModel` across backend/security/ml_engine/knowledge_security/digital_twin contract modules: JSON-schema generation, extra-policy, bounded strings on input DTOs, plus ~30 domain spot checks (identity, policy outcomes, approvals, MCP, audit integrity fields, ML/RAG/privacy/multimodal/twin/settings/dashboard contracts) |
| `test_events_contracts.py` | 20 | event envelope (closed Kind/producer/category/severity, frozen extra=forbid, aware timestamps, schema_version pin, `from_wire` rejection), EventFilter, dashboard WS frames, frozen `events.json`/`dashboard_frames.json`, WS route registration |
| `test_consumer_provider.py` | 13 | frontend zod↔backend alignment (kind/producer enums, collection params, page/envelope shape, record identity fields, analysis-request family), generated-api.ts freshness via real `openapi-typescript` regeneration + diff, cross-service vocabulary pins |
| `test_breaking_changes.py` | 14 | frozen-export semantic drift (events.json, dashboard_frames.json vs live models), pinned request-DTO shapes, ListQuery/Envelope/ErrorEnvelope contracts, diff-engine self-tests (property removal, new required, type change, enum narrowing, nullability) |
| `build_matrix.py` + `compatibility_matrix.yaml` | — | 12-entry provider→consumer matrix artifact |
| `test_compatibility_matrix.py` | 9 | matrix schema/status/owner/incompatible-issue validation |

Pre-existing files retained: `test_backend_openapi_contract.py`,
`test_contract_freeze.py`, `test_event_envelope_contract.py`, and the
per-service QA schema files (`test_*_schemas_qa.py`).

## Actual results

- `pytest tests/api_contract` → **1133 passed, 323 skipped (scoped),
  1 failed** — the sole failure is the pre-existing intentional R-09
  freeze-manifest drift (`test_contract_freeze.py`, Codex-owned), not a
  regression from this work.
- `ruff check tests/api_contract/` → clean.
- `frontend/src/types/generated-api.ts` regenerated via
  `openapi-typescript` and **diffed clean** against the committed file —
  the frontend consumer types are in sync with the published OpenAPI.
- Model sweep covered ~1000 parametrized hygiene checks across 5 owners'
  contract modules; skips are deliberate scoping (non-input models,
  models without explicit extra policy).

## Compatibility matrix summary (`compatibility_matrix.yaml`)

- **compatible (5)**: backend OpenAPI ↔ generated TS types; zod mirrors ↔
  rest.py; WS frames ↔ event contract; plus recorded minor observations.
- **incompatible (3) — for Claude Code:**
  - **D-CONTRACT-1**: `security.zero_trust.Outcome` emits
    `require_approval`/`unavailable`; frozen `backend.contracts
    .interfaces.Decision.outcome` Literal accepts only
    `allow|deny|approval_required`. Boundary adapter mapping required.
  - **D-CONTRACT-4**: twin API `SimulationState` {pending,…} vs engine
    `SimulationState` {created,initializing,ready,…} — divergent
    vocabularies need an explicit mapping layer.
  - **D-CONTRACT-5**: intra-security split — `Outcome.REQUIRE_APPROVAL`
    = `require_approval` vs `InvocationOutcome.APPROVAL_REQUIRED` =
    `approval_required` (mcp_gateway/audit/backend convention).
- **unverified (3)**: ml_engine, knowledge_security, and twin-benchmark
  DTOs vs frozen wire shapes — pinned for Phase 8 integration.
- **placeholder (1)**: `integration/contracts/{service_registry,
  compatibility_matrix}.yaml` are 0-byte files — Claude Code must populate
  during Phase 8 wiring (**D-CONTRACT-7**).

## Minor observations (non-blocking)

- **O-CONTRACT-1**: `security.mcp_gateway.tool_validator.ValidationErrorDetail`
  lacks explicit `extra` policy (error-detail DTO, low risk) — Devin.
- **O-KNOW-1**: knowledge vector-store DTOs (`SearchHit`, `IndexedDocument`,
  `StoreMetrics`) lack `extra="forbid"` — carried from Phase 4 QA — Qwen.
- OpenAPI heuristic guards (unbounded-string count ≤60, non-envelope error
  refs ≤80, open-status-field count ≤40) are regression tripwires, not
  conformance proofs; thresholds documented inline.

## Honest limits

- Contract tests verify *shape and vocabulary*, not runtime behavior —
  no cross-service calls were made (Phase 8 scope, Claude Code).
- The zod extractor is line-oriented for the current prettier format; a
  formatting change could reduce coverage (tests would fail loudly, not
  silently pass).
- `unverified` matrix entries are explicitly pending; nothing here claims
  assembled-system compatibility.
- The 323 skips are scoped assertions (input-model-only string bounds,
  explicit-extra-policy models), not coverage gaps in discovery — all
  ~1300 discovered models were enumerated.
