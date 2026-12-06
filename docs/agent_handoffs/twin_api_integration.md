# Digital Twin API — Integration Specification (for Claude Code)

Service: `digital_twin/api/app.py` → `create_app()` (FastAPI).
Base path: `/v1/`. Auth: `Authorization: Bearer <token>` — dev stub accepts
`Bearer dev-<org_uuid>`; production path delegates to Phase 2 authentication
(`require_identity` / `require_action` are the wiring points).

## Endpoint inventory (18 surfaces)

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/simulations` | create simulation (scenario_id enum-validated) |
| GET | `/v1/simulations` | list own-org sims (offset/limit/state filter) |
| GET | `/v1/simulations/history` | org-scoped history (declared before `{sim_id}`) |
| GET | `/v1/simulations/{id}` | status |
| POST | `/v1/simulations/{id}/config` | bounded config (pending only) |
| POST | `/v1/simulations/{id}/agents` | register virtual agent |
| POST | `/v1/simulations/{id}/start` | start → async job |
| POST | `/v1/simulations/{id}/pause` `/resume` `/cancel` | lifecycle |
| GET | `/v1/simulations/{id}/events` | paginated events |
| GET | `/v1/simulations/{id}/result` | report |
| POST | `/v1/datasets/generate` | synthetic dataset (JSON/JSONL/CSV metadata) |
| POST | `/v1/policy/simulate` | read-only policy comparison |
| POST | `/v1/benchmarks` | submit benchmark job (202 + job_id) |
| GET | `/v1/benchmarks/{job_id}` | poll result |
| GET | `/v1/resources` | org resource/utilization report |
| GET | `/health` | liveness |

## Contracts

- Schemas: `digital_twin/api/schemas.py` — all pydantic, `extra="forbid"`.
- Errors: `TwinError{code,message,correlation_id}`; codes in `TwinErrorCode`.
- Pagination: `Page{items,total,offset,limit,has_more}`.
- Org isolation: every query filters `organization_id == caller org`;
  cross-org create → 403, cross-org read → 404.
- Job manager: `JobManager` — semaphore-bounded (4), 300s timeout,
  cancellation via task.cancel(), status queued/running/completed/failed.
- No arbitrary command execution; `scenario_id` validated against
  `SCENARIO_REGISTRY`; config keys bounded.

## Integration notes for Claude Code

1. **Auth wiring**: replace `require_identity` dev-stub with Phase 2
   `authentication.py` token verification; `require_action` should call
   `AccessController.check(org, subject, "twin.simulations.read|write")`.
2. **Engine wiring**: `_run_simulation` currently routes scenario_ids to
   `ScenarioRunner` and defaults to `EventGenerator`; wire
   `PurePythonEngine`/`SimPyEngine` for full simulation semantics when needed.
3. **Persistence**: `SIMULATIONS`/`HISTORY`/`JOBS._jobs` are in-memory —
   swap for a store at integration; keep org-scoped filtering.
4. **Events**: simulation events are collected in-memory (`s["events"]`);
   publish via `EventPublisher` port to backend event bus at integration.
5. **Bounded surface**: do not expose engine internals, filesystem, or
   arbitrary config — the API intentionally restricts to declared enums.

## Frontend-ready (OpenCode)

All response schemas are JSON-serializable pydantic models; `Page` wrapper
supports table pagination; `SimulationState`/`TwinErrorCode` are string enums
safe for UI mapping. OpenAPI at `/openapi.json` is auto-generated.

## Not done (explicit)

- No final cross-service integration performed.
- In-memory state only; no DB migrations.
- Auth is a documented stub, not Phase 2-verified.
