# ML Intelligence QA Evidence — Phase 3 advanced components

Scope: centralized QA for `ml_engine/{behavioral_analysis,graph_intelligence,
adaptive_learning,explainable_ai,federated_learning,multi_agent}` under
`tests/unit/`. Owner suites under `ml_engine/tests/` unchanged.

## Test files added (90 tests, all deterministic/synthetic)

| File | Tests | Component |
|---|---|---|
| `test_ml_behavioral_qa.py` | 12 | behavioral (see finding below) |
| `test_ml_graph_qa.py` | 15 | graph intelligence |
| `test_ml_adaptive_qa.py` | 17 | adaptive learning |
| `test_ml_xai_qa.py` | 13 | explainable AI |
| `test_ml_federated_qa.py` | 18 | federated learning |
| `test_ml_multi_agent_qa.py` | 15 | multi-agent intelligence |

## MAJOR FINDING — `ml_engine/behavioral_analysis/` is unimplemented

The three modules (`agent_profiler.py`, `behavioral_fingerprint.py`,
`deviation_detector.py`) are **0-byte placeholders**. No behavioral profile,
fingerprint, baseline-comparison or deviation-scoring API exists.
`ml_engine/research_evaluation/adapters/agent_adapter.py` explicitly
documents that the multi-agent behavior agent is used as a "behavioral
proxy" because no standalone implementation exists.

QA consequence: `TestStandaloneModuleAvailability` asserts the stub state
so a silent fill-in is detected; `TestBehaviorAgentAssessment` /
`TestBehavioralColdStart` exercise the actual behavioral component
(`multi_agent.behavior_analysis_agent.BehaviorAnalysisAgent`) for
deviation scoring, confidence, cold-start and the advisory invariant.

Checklist items **not testable because the module does not exist**:
profile creation, fingerprint generation, baseline comparison,
deviation scoring API, profile versioning. Reported as **unavailable**,
not failed — owner: DeepSeek.

## Coverage vs checklist

- **Graph:** construction/builder validation, node+edge schema
  (incl. ground-truth leakage rejection), temporal snapshots (ordering,
  `at()` lookup, cross-org leakage), feature extraction (fixed-width,
  synthetic-only fit, missing-relationship/isolated-node handling),
  risk report schemas + advisory validators, missing-model fail-closed.
- **Adaptive:** PSI/JS/KS statistics (hand-verified bounds + shift
  detection), insufficient-evidence handling, drift event envelope
  (advisory, minimized, publisher-failure safe), threshold recommend →
  never auto-applies, apply requires content-hash-bound independent
  approval (wrong-hash/self-approval/rejection all rejected),
  promotion denied under `DenyAllApprovalGateway`, training-contamination
  rejection, history hash-chain tamper detection, rollback requires
  approval, `affects_authorization=False` everywhere.
- **XAI:** linear + permutation importance (hand-verified
  `|w|*sd`, determinism), exact-Shapley additivity, frontend payload
  privacy (`_assert_no_raw_values`), strict/non-strict timeout
  degradation, missing-evidence and determinism, advisory boundary.
- **Federated:** IID/Dirichlet sharding determinism + coverage, FedAvg
  sample-weighted correctness (hand-verified 2.5), update validation
  (hash/stale-round/schema/non-finite rejection), failure schedule
  determinism, crash/down scenarios fail closed, same-seed reproducibility,
  checkpoint hash chain.
- **Multi-agent:** message sender/withheld/workflow/duplicate validation,
  aggregation coverage/disagreement/missing-agent degradation, freshness
  classification, resource-limit rejection (case limits + orchestrator
  `resource_limit_exceeded`), advisory boundary on every agent and the
  aggregate.

## Verified locally

- `pytest tests/unit/test_ml_{behavioral,graph,adaptive,xai,federated,multi_agent}_qa.py`
  → **90 passed**
- `pytest tests/unit/` → **618 passed**
- `ruff check tests/unit/` → clean

## Availability notes (honest status)

- **GNN/torch paths:** torch is installed; QA exercises the statistical/
  feature/anomaly surfaces. Full GNN training is owner-suite covered
  (`test_graph_intelligence.py` ~100%); expensive training not run in CI.
- **`shap` package:** NOT installed — not required; `shap_explainer.py`
  implements its own attribution (`exact_shapley`, `linear_additive`,
  occlusion fallback). No optional dependency was treated as mandatory.
- **`federated_learning`:** implemented and fully tested (simulated
  clients, no network) — not experimental.
- **`behavioral_analysis`:** **unavailable** (empty stubs) — see finding.
- **`multi_agent`:** implemented; owner suite has 3 pre-existing
  failures (`test_agent_interface_is_standardized_and_advisory`,
  `test_aggregator_confidence_weighting_and_coverage`,
  `test_binary_metrics_account_for_unknowns`) plus one timing-flaky —
  recorded for DeepSeek, unchanged by QA.

## Invariant verified

Adaptive learning, drift events, threshold recommendations, graph/hybrid
assessments, agent assessments and federated updates all carry
`advisory=True`/`authorization_effect="none"` (or pydantic validators
that reject non-advisory flags). Promotion, threshold application and
rollback each require a content-hash-bound, independent, non-self human
approval. **No ML component can modify approved security policies or
production models autonomously.**
