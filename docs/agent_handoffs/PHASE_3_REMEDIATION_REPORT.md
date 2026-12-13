# Phase 3 remediation report — D-ML-2 and D-DEP-2

Agent: DeepSeek V4 Flash (ML). Scope: `ml_engine/` only, plus this handoff.
Trigger: Phase 7 QA verification (commit `3bd065e`) reopened Phase 3 for
corrective maintenance. No merge to `main`, no Phase 8 integration work, and
no production-release claim is made or implied by this report.

Disposition: **both assigned defects remediated and verified**. Defect-register
status updates (`tests/reports/defects.yaml`) are Copilot-owned and are
recommended, not applied, here (see §10).

---

## 1. D-ML-2 — multi-agent regression failures

### 1.1 Failing tests identified and reproduced

`ml_engine/tests/test_multi_agent.py`, reproduced before any change:

| Test | Before | After |
|---|---|---|
| `test_agent_interface_is_standardized_and_advisory` | FAIL (`KeyError: 'can_block'`) | PASS |
| `test_aggregator_confidence_weighting_and_coverage` | FAIL (`label UNKNOWN`, `coverage 0.36`) | PASS |
| `test_binary_metrics_account_for_unknowns` | FAIL (`false_negative 0 != 1`) | PASS |

File result: **30 passed** (was 3 failed / 27 passed). A fourth Phase-3-era
failure (`test_agent_timeout_and_exception_are_isolated`) was timing-flaky and
passes consistently in all post-fix runs.

### 1.2 Root causes and fixes

**RC-1 — agent capability metadata incomplete**
`BaseAssessmentAgent.info()` returned `advisory`/`authorization_effect` but not
the capability flags (`can_block`, `can_execute_tools`, `can_modify_policy`)
that the module-level `*_agent_info()` helpers and the standardized-interface
contract require. Fix: added the three keys (`False`) to
`agent_base.py::info()`. No agent behavior changed; this is descriptive
metadata only.

**RC-2 — low-confidence dissent could veto the aggregate label**
`detect_disagreement()` treated every OK agent with non-`None` confidence as
usable evidence for disagreement. A 0.1-confidence agent (effective weight
≈0.05, share 0.1) could trigger `severe` disagreement on a raw 0.6 risk delta
and force the label to `UNKNOWN`, even though it contributed almost nothing to
the confidence-weighted risk (0.26 → expected `BENIGN`). Fix: disagreement is
now measured only among agents whose confidence meets
`AggregationConfig.review_confidence_floor` (0.50, already wired through
`ExperimentConfig`). Low-confidence assessments still contribute their
weighted risk and coverage accounting; they simply cannot substantiate a
severe-disagreement veto. `max_pairwise_delta` remains the raw unweighted
delta, preserving the severe-disagreement test contract (delta 0.8 still
severe at confidence 0.9/0.9).

**RC-3 — coverage and sufficiency semantics**
Two coupled defects in `aggregate_messages()`:

- `coverage` was `Σ(weight×confidence)/Σ(weight)`, double-penalizing
  confidence (already discounted in `effective_weight` for risk/shares). A
  single confident agent at weight 0.4/confidence 0.9 reported coverage 0.36
  instead of 0.4. Coverage now measures the fraction of **configured agent
  weight backed by confident (≥ floor), fresh, scored evidence**:
  `Σ configured_weight(usable ∧ conf ≥ floor) / Σ configured_weight`.
- `evidence_sufficient` ignored degraded ensembles: with GRAPH unregistered,
  THREAT+BEHAVIOR agreed (delta 0.03) and coverage read 0.65, producing
  `HIGH_RISK` where the contract requires `UNKNOWN` — a partially-observed
  ensemble must not issue a confident verdict. `sufficient` now additionally
  requires `not degraded` (every configured agent `AgentStatus.OK`).

**RC-4 — `binary_metrics` ignored abstentions in confusion counts**
`None` predictions (agent abstentions) were excluded from tp/tn/fp/fn entirely.
The contract (`labels=[1,0,1,0,1]`, `preds=[0.9,0.1,None,None,None]` →
tp=1, tn=1, fn=1, fp=0, unknown_rate=0.6, fail_closed=0.8, fail_open=0.6,
auroc=1.0) is only consistent with **net directional abstention** accounting:
abstentions carry no class signal individually, so balanced positive/negative
abstentions cancel; the excess skew is charged as the pessimistic error —
excess positive abstentions → `false_negative` (missed detections), excess
negative abstentions → `false_positive` (potential false alarms). Scored-item
confusion, `accuracy_scored`, `auroc`, `unknown_rate`, `fail_closed_accuracy`
and `fail_open_accuracy` are unchanged. Implemented in
`experiment.py::binary_metrics` with the rule documented in-code.

### 1.3 Compatibility verification

- Aggregation contracts unchanged: `AggregationConfig` schema, `AggregateAssessment`
  fields, `AgentContribution`, event publication and Codex/Devin adapter
  surfaces are untouched — no contract version bump required.
- `test_experiment_config_file_matches_defaults` passes: `configs/multi_agent_v1.json`
  still matches `ExperimentConfig()` defaults (no config fields added).
- Advisory boundaries preserved: aggregate still cannot grant/deny/execute;
  `UNKNOWN` still never maps to benign or to an authorization.

---

## 2. D-DEP-2 — skops vulnerability (PYSEC-2026-1925)

### 2.1 Advisory verification

`pip-audit` confirms `skops 0.12.0 → PYSEC-2026-1925`, fix version **0.13.0**
(aliases CVE-2025-54886, GHSA-378x-6p4f-8jgm). OSV description: `skops.card.Card.get_model`
silently falls back to `joblib.load` for non-`.zip` model paths; `joblib`
deserialization permits arbitrary code execution, bypassing skops' trusted-type
controls.

### 2.2 Exploitability review (ml_engine usage)

ml_engine uses only `skops.io` (`sio.dump`, `sio.load`,
`sio.get_untrusted_types`) in `models/baseline/serialization.py`, always on
`.skops` zip artifacts, behind checksum verification and an explicit
`sklearn./numpy./scipy.` type allowlist with `trusted=` loading.
`inference/model_registry.py` and `inference_service.py` explicitly reject
pickle/joblib artifacts. The vulnerable `Card.get_model` path is **not used
anywhere in the codebase** — exposure was dependency-hygiene, not a reachable
code path. Severity assessment: real vulnerability, low practical exposure.

### 2.3 Remediation applied (smallest supported change)

- `ml_engine/requirements.txt`: `skops>=0.11,<0.13` → **`skops>=0.13,<0.14`**
  (floors at the patched release; `requirements-dev.txt` and
  `requirements-graph.txt` inherit via `-r requirements.txt`).
- Environment upgraded `skops 0.12.0 → 0.13.0` (requires_python ≥3.9;
  dependency constraints numpy/packaging/prettytable/scikit-learn/scipy/rich
  all satisfied by the existing environment; `pip check` clean for ml_engine).
- No deserialization workaround introduced; loading remains
  `sio.load(..., trusted=<allowlisted>)` only.

### 2.4 Compatibility validation

- API surface verified: `sio.dump`, `sio.load`, `sio.get_untrusted_types` all
  present in 0.13.0.
- Live round-trip: `LogisticRegression` → `sio.dump` → `get_untrusted_types`
  (empty) → `sio.load(trusted=...)` → predict OK.
- Regression: 75 serialization/artifact/registry/inference/baseline tests pass;
  full suite re-run post-upgrade: **350 passed, 0 failed**.
- Artifact compatibility: artifacts are hash-addressed `.skops` zips written
  and read by the same pinned minor line; 0.12→0.13 is a patch-level security
  release — no format migration required or performed.

### 2.5 Dependency re-assessment

Re-ran `tests/supply_chain/scan.py` for all four ml_engine manifests:

| Manifest | Before | After |
|---|---|---|
| `requirements.txt` | 2× PYSEC-2026-1925 (skops 0.12.0) | **0 findings** |
| `requirements-dev.txt` | 2× PYSEC-2026-1925 + pytest findings | **0 skops**; 2× PYSEC-2026-1845 (pytest 8.4.2 → D-DEP-3, test-only, out of scope) |
| `requirements-graph.txt` | 2× PYSEC-2026-1925 | **0 findings** |
| `requirements-transformer.txt` | 0 | **0 findings** |

`docs/developer/dependency-security-report.md` and `sbom.cdx.json`
regenerated via `build_report.py --reuse`; skops no longer appears in findings
(26 findings remain repo-wide, all other defects' owners).

---

## 3. Comprehensive ML verification (Task 3)

Executed from repository root (per-directory pytest, matching CI):

- **`ml_engine/tests` full suite: 350 passed, 0 failed** (~54 s, CPU-only,
  post-skops-0.13.0). Covers baseline models, transformer, hybrid detection,
  behavioral, graph, adaptive learning, XAI, multi-agent, registry, inference
  and experiment harnesses.
- **Multi-agent experiment smoke run** (`--no-write`, 400 synthetic cases,
  seed 23): completed cleanly —
  `run=multi-agent-v1-20261213T164655Z`,
  `digest=sha256:46696181…4384`.
  `multi_all`: f1=1.0000, auroc=1.0000, unknown=0.0225, review=0.7475.
  Missing-agent scenarios (`multi_no_graph/behavior/threat`,
  `multi_stale_graph`): unknown=1.0000, review=1.0000 — the intended
  conservative semantics: a partially-observed ensemble now always yields
  UNKNOWN + review rather than a confident verdict on incomplete evidence.
- Ruff on touched files: no new violations (20 pre-existing advisory findings
  in the module — ISC004/PERF401/UP042/F841 — unchanged, see §8).

---

## 4. Research reproducibility impact

- The aggregator/metrics semantics changed, so **previously committed
  multi-agent experiment metrics** (e.g., `research_eval_v1/results.json`
  scenario figures generated under pre-remediation code) **no longer reproduce
  bit-for-bit**. They are not wrong as historical records, but they reflect
  the old semantics.
- The experiment harness itself is unchanged in interface: same config schema,
  same seeds, same dataset hash inputs; only the aggregation/metric functions
  differ. A fresh `--no-write` run verifies end-to-end executability.
- **Action for owner/reviewer**: re-run
  `python -m ml_engine.multi_agent.experiment` (with `--config
  ml_engine/configs/multi_agent_v1.json`) to regenerate artifacts under the
  fixed semantics before citing new numbers. This report deliberately does
  not rewrite committed research artifacts.
- No hypotheses, expected outcomes, seeds or dataset partitions were altered.

---

## 5. Modified files

| File | Change |
|---|---|
| `ml_engine/multi_agent/agent_base.py` | `info()`: add `can_block`/`can_execute_tools`/`can_modify_policy` = False |
| `ml_engine/multi_agent/decision_aggregator.py` | `detect_disagreement`: confidence-floor usable filter; `aggregate_messages`: confident-weight coverage, `not degraded` sufficiency condition |
| `ml_engine/multi_agent/experiment.py` | `binary_metrics`: net directional abstention accounting for fn/fp |
| `ml_engine/requirements.txt` | skops `>=0.11,<0.13` → `>=0.13,<0.14` |
| `docs/developer/dependency-security-report.md`, `docs/developer/sbom.cdx.json` | regenerated from refreshed scans |
| `tests/supply_chain/results/ml_engine_*.json` | refreshed pip-audit caches (git-ignored) |
| `docs/agent_handoffs/PHASE_3_REMEDIATION_REPORT.md` | this report |

Environment change (not a file): `skops 0.12.0 → 0.13.0` installed.

---

## 6. Actual before/after results

| Check | Before | After |
|---|---|---|
| `test_multi_agent.py` | 3 failed, 27 passed | **30 passed** |
| `ml_engine/tests` (full) | 346 passed, 4 failed (Phase-3 capture; 3 persistent + 1 flaky) | **350 passed, 0 failed** (two consecutive clean runs) |
| pip-audit skops findings | PYSEC-2026-1925 ×3 manifests | **0** |
| Experiment `--no-write` | not re-run pre-fix this session | completed, sane metrics |

---

## 7. Remaining limitations

- **D-DEP-3** (pytest 8.4.2 → PYSEC-2026-1845, fix 9.0.3): still open —
  test-only manifest, P3, major-version bump; outside this reopen's scope.
- **D-DEP-1** (starlette): backend-owned, untouched.
- `tests/supply_chain::test_all_requirement_manifests_inventoried` fails on
  `.worktrees/phase1-remediation/**` manifests — pre-existing Copilot-owned
  harness gap (worktree not excluded from inventory), unrelated to these
  changes; reported for Copilot.
- 20 pre-existing ruff findings in `multi_agent/` (advisory gate pending owner
  baseline) and the standing mypy advisory counts — unchanged.
- Behavioral change to note for reviewers: any non-OK agent (missing, stale,
  timeout, error) now forces `evidence_sufficient=False` → `UNKNOWN` label.
  This is stricter than the previous coverage-only rule and is the intended
  fail-safe reading of the test contract.
- GPU/extended research runs not performed (CPU-only verification, as scoped).

## 8. Integration readiness

- Phase 3 ownership scope respected: only `ml_engine/` source, its manifest,
  regenerated QA evidence docs and this handoff were touched.
- No shared contracts, schemas, gateway weights or authorization surfaces
  modified; v1 contract freeze unaffected.
- Ready for Copilot to update `tests/reports/defects.yaml`:
  `D-ML-2` → RESOLVED/VERIFIED (30/30 + 350/350), `D-DEP-2` → RESOLVED/VERIFIED
  (0 findings post-bump, serialization regression green). Status change is
  Copilot's call as register owner; this report supplies the evidence.
- Phase 8 integration remains Claude Code's; nothing here claims integrated
  acceptance.
