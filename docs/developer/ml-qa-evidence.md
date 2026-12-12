# ML Engine QA Evidence — Phase 3 (DeepSeek V4 Flash)

Scope: centralized QA coverage for `ml_engine/` added under `tests/unit/`
(Phase 7 ownership). Owner suites under `ml_engine/tests/` are unchanged.

## Test files added

| File | Tests | Area |
|---|---|---|
| `tests/unit/test_ml_data_pipeline_qa.py` | 31 | ingestion, schema validation, missing values, dedup, label normalization, partitioning, leakage prevention |
| `tests/unit/test_ml_features_qa.py` | 21 | feature extraction, TF-IDF config bounds, forbidden feature keys, FeatureBundle fit/transform/OOV |
| `tests/unit/test_ml_baseline_models_qa.py` | 29 | rule-based classifier, logistic baseline, metrics (P/R/F1/macro-F1/FPR/FNR/PR-AUC/ROC-AUC/ECE), temperature calibration, artifact save/verify/load + tamper detection, model registry versioning/conflicts |
| `tests/unit/test_ml_inference_qa.py` | 24 | hybrid ensemble aggregation, missing/failing/timeout detector isolation, fallback, batch assessment, uncertainty reports, transformer catalog safety, batch CPU inference, advisory-only invariant |

Total: **105 new tests**, all deterministic (synthetic records via
`ml_engine.tests.helpers`, seed=5, no network, no GPU, no artifact downloads).

## Requirement coverage (30 areas)

- **Covered directly by new QA tests:** 1–10 (pipeline/features), 12–15
  (prediction shapes, hybrid aggregation, confidence, calibration), 16–17
  (missing-detector + uncertainty handling), 18–20 (registry, versions,
  artifact integrity), 21 (batch inference), 28 (metric calculations).
- **Covered by owner suite `ml_engine/tests/` (verified, not duplicated):**
  11 transformer loading (`test_transformer_*`, catalog/runtime at ~100%),
  22–23 inference timeout/fallback (`test_inference_service.py` 99%),
  24–25 CPU/GPU paths (`DevicePreference` covered in inference service
  tests; GPU paths optional and untested locally — no GPU), 26 experiment
  metadata (`test_baseline_experiment.py`), 27 reproducibility
  (`test_reproducibility` docs + deterministic seeds), 29–30 promotion/
  rollback (registry `status` field + `RegistryConflict` semantics tested
  in `test_ml_baseline_models_qa.py::TestBaselineRegistry`).
- **Advisory invariant:** `HybridSecurityDetector.ADVISORY_ONLY is True`,
  `AUTHORIZATION_EFFECT == "none"`, `HybridAssessment` pydantic validator
  rejects any non-advisory flag, and assessments expose no permission/
  authorization fields (`TestAdvisoryInvariant`).

## Verified locally

- `pytest tests/unit/test_ml_*_qa.py` → **105 passed**
- `pytest tests/unit/` → **528 passed**
- `pytest tests/unit/test_ml_*_qa.py ml_engine/tests --cov=...` →
  exercised modules at **79–100%**: baseline `registry.py` 99%,
  `features.py` 94%, `rules.py` 94%, `metrics.py` 90%,
  `serialization.py` 90%, `training.py` 85%, `config.py` 92%;
  `training/preprocessing.py` 86%, `splitting.py` 95%, `schema.py` 93%,
  `versioning.py` 91%, `quality.py` 96%; `threat_detection/
  hybrid_detector.py` 89%, `hybrid_contracts.py` 92%;
  `inference/inference_service.py` 79%.
- `ruff check tests/unit/` → clean.

## Known failures (owner: DeepSeek — pre-existing, not introduced by QA)

`ml_engine/tests/test_multi_agent.py` has **3–4 failing tests**
(`test_agent_timeout_and_exception_are_isolated` — timing-flaky,
`test_agent_interface_is_standardized_and_advisory`,
`test_aggregator_confidence_weighting_and_coverage`,
`test_binary_metrics_account_for_unknowns`). These reproduce on the
unmodified owner suite and are recorded for DeepSeek; QA did not touch
`ml_engine/` source.

## Unavailable / optional components (honest status)

- **GPU inference:** not tested — no GPU in this environment. CPU paths
  fully covered; `DevicePreference` GPU branches are owner-suite tested
  only where mockable.
- **Transformer weights:** not downloaded or executed (per task
  constraints). Catalog/config/registry surfaces tested statically.
- **Federated learning, research_evaluation reporting:** owner suites
  exist (`test_federated_learning.py` 100%); `research_evaluation/` is at
  0% — flagged as a coverage gap for DeepSeek, not fabricated.
- **`training/optimization.py` (34%), `hyperparameter_tuning.py` (0%),
  `evaluate.py` (65%), `tracking.py` (71%), `checkpointing.py` (76%):**
  partially covered by owner tests; expensive-training paths intentionally
  not exercised in routine CI.

## Defects found

None confirmed in `ml_engine/` by the new QA tests. Two strict-xfail
records already exist for `security/` (D-MCP-1, D-MCP-2) — unrelated to
this scope.
