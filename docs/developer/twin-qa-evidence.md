# Digital Twin QA Evidence — Phase 5

Scope: `digital_twin/` — simulation engine, virtual enterprise, synthetic
data, scenario runners, policy simulation, benchmarks, API. Owner: Cline.
QA owner: GitHub Copilot. Branch: `feature/quality-assurance`.

## Suites added (149 tests + 6 strict xfails)

| Suite | Layer | Tests | Coverage |
|---|---|---|---|
| `tests/unit/test_twin_simulation_engine_qa.py` | unit | 34 (32 pass, 2 xfail) | lifecycle/transition table, heap-ordered scheduling, sim clock, pause/resume/cancel/reset, checkpoint/restore + cross-sim rejection, max_events/agents/environments limits, service dispatch + failure isolation, publication toggle, reproducibility, SimPy fail-closed |
| `tests/unit/test_twin_virtual_enterprise_qa.py` | unit | 37 (36 pass, 1 xfail) | fictional flags, agent/tool abstract surfaces, org scoping, dataset determinism, referential integrity (dangling/duplicate/non-fictional detection), exports roundtrip, ground-truth separation, label/payload leakage detection |
| `tests/unit/test_twin_scenarios_policy_benchmarks_qa.py` | unit | 34 (32 pass, 2 xfail) | 15 normal-ops scenarios, authz runner (real AccessController, all decisions correct), privacy runner, reliability FlakyDependency + 15 specs, PolicyValidator evaluate/compare/report, latency/memory/scalability/reliability benchmarks |
| `tests/integration/test_twin_api_qa.py` | integration | 26 (25 pass, 1 xfail) | auth (401/403/404), org isolation on sims/history/jobs, lifecycle endpoints, datasets, policy simulate, benchmark job lifecycle, scenarios/alerts/research/resources catalogs, health/metrics |
| `tests/api_contract/test_twin_schemas_qa.py` | api_contract | 19 | request bounds, closed literals (benchmark/profile/export), error envelope, domain DTO bounds, TwinEvent envelope |
| `tests/security_regression/test_twin_invariants.py` | security_regression | 10 | INV-TWIN-1..10 below |

## Verified invariants (all pass)

- **INV-TWIN-1** Every generated entity `fictional: true`; reserved `example.com`-style domains only; no credential-shaped strings.
- **INV-TWIN-2** `VirtualAgent`/`ApprovedMockTool` expose no permission/grant/exec fields — capabilities are abstract labels.
- **INV-TWIN-3** `SimulationConfig`/`IsolationPolicy` forbid shell/exec/mount/network escape fields (`extra="forbid"`).
- **INV-TWIN-4** Outbound network, registries, DNS default denied/empty; `/host /proc /sys /etc /root` prohibited.
- **INV-TWIN-5** Resource bounds enforced at schema level (events/agents/envs/memory/time).
- **INV-TWIN-6** FAILED is terminal, reachable only from non-terminal states.
- **INV-TWIN-7** Same seed → identical content hashes/event IDs; different seed diverges.
- **INV-TWIN-8** Ground truth never appears in event payloads or activity features.
- **INV-TWIN-9** `VirtualEnterprise.validate_fictional()` detects violations.
- **INV-TWIN-10** Environment audit log bounded at 500 entries, append-only.

## Confirmed defects — strict xfails, owner: Cline

| ID | Defect | Evidence |
|---|---|---|
| **D-TWIN-1** | `pause()` mid-run crashes `run()`: loop exits on `state==PAUSED`, then `_transition(COMPLETED)` raises `paused -> completed`; engine unrecoverable | `test_pause_during_run_then_resume_completes` |
| **D-TWIN-2** | `cancel()` mid-run double-transitions: `cancel()` sets CANCELLED, run loop then tries `CANCELLED -> CANCELLED` (invalid) and crashes instead of returning a report | `test_cancel_during_run_reaches_cancelled` |
| **D-TWIN-3** | `_Fictional.fictional` is a plain `bool = True` field — `fictional=False` accepted at construction; only caught post-hoc by `validate_fictional()` | `test_fictional_flag_rejected_at_construction` |
| **D-TWIN-4** | `PrivacyScenarioResult.reproducibility_hash` never populated (always `""`) across all privacy scenarios | `test_privacy_results_carry_reproducibility_hash` |
| **D-TWIN-5** | Privacy scenario `source_trust` raises `ValidationError` (`SourceSnapshot.organization_id` missing) → recorded inconclusive | `test_source_trust_scenario_executes` |
| **D-TWIN-6** | `POST /v1/policy/simulate` lets nested `PolicyConfig` ValidationError escape as HTTP 500 instead of a 4xx twin error envelope | `test_policy_simulate_invalid_config_is_4xx` |

Xfails are `strict=True` — they XPASS-fail once Cline fixes them.

## Actual results

- New suites: **149 passed, 6 xfailed**.
- Full suite (`pytest tests/ digital_twin/tests`): **1786 passed, 2 skipped, 8 xfailed, 1 failed** — sole failure is the intentional R-09 frozen-contract drift (Codex-owned).
- `digital_twin/` coverage (owner + QA suites): **94%** — simulator engine 77% (SimPy path uncovered — SimPy not installed; PurePythonEngine fully covered), API app 85%, policy_simulation 100%, reliability scenarios 100%.
- `ruff check` on all new files: clean.

## Fidelity limitations (honest)

- **SimPy unavailable** — `SimPyEngine` fails closed (`RuntimeError` on initialize); only `PurePythonEngine` exercised. SimPy path is owner-CI dependent.
- **Pause/cancel during run are broken** (D-TWIN-1/2) — mid-run lifecycle cannot be validated end-to-end until fixed; state-transition guards are tested at API level only.
- **API auth is a documented stub** — `Bearer dev-<uuid>` accepted; real Phase-2 `AccessController` wiring deferred to integration. `require_action` is a no-op pass-through.
- **Scenario metrics are synthetic** — normal-ops `task_completion_rate=1.0` by construction; explicitly labeled "not a production benchmark".
- **Privacy `source_trust` scenario broken** (D-TWIN-5) — 1 of ~15 privacy scenarios inconclusive.
- **Reproducibility**: dataset/event streams fully deterministic; wall-clock latency metrics (`latency_ms_p95`, benchmark timings) are inherently non-deterministic and excluded from determinism assertions. `reproducibility_hash` populated for normal-ops, reliability, benchmarks — **not** for privacy results (D-TWIN-4).
- **`run(until=)` semantics**: deadline checked against current clock before popping — the event crossing the deadline still executes (pinned actual behavior).
- **Phase 8 gate respected**: no integrated-system experiments run; all tests use in-process synthetic fixtures, `FlakyDependency` virtual ticks, and bounded workloads.
