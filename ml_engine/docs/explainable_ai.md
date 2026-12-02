# Explainable AI for SentinelAI X

Advisory explanations for model, detector, behavioural and graph evidence.
This page describes the implemented contracts, the attribution methods, the
confidentiality boundary and the measured synthetic study. It is research
documentation, not a production runbook.

**Advisory boundary.** Every explanation is an association between supplied
evidence and a model output under a stated background. It is not a causal
effect, not proof of malicious intent, and not a permission decision.
`causal_claim` is fixed `False`, `association_only` is fixed `True`,
`advisory` is fixed `True`, and `authorization_effect` is fixed `"none"`.
Nothing in this package can grant, deny or modify access.

| Path | Contents |
|---|---|
| [`explainable_ai/shap_explainer.py`](../explainable_ai/shap_explainer.py) | Local attribution engines: exact Shapley, KernelSHAP, closed-form linear Shapley, Integrated Gradients and occlusion, plus the local explanation schema and cache. |
| [`explainable_ai/feature_importance.py`](../explainable_ai/feature_importance.py) | Global importance by permutation, mean absolute SHAP and linear coefficients; stability and deletion-fidelity measurement. |
| [`explainable_ai/decision_explainer.py`](../explainable_ai/decision_explainer.py) | Decision-level composition: global, local, detector, behavioural, graph and composite explanations; confidence summaries, caching, timeouts, version tracking and the frontend contract. |
| [`explainable_ai/experiment.py`](../explainable_ai/experiment.py) | Reproducible synthetic stability, fidelity, cost and usefulness study. |
| [`tests/test_explainable_ai.py`](../tests/test_explainable_ai.py) | 25 focused tests for attribution mechanics, composition, confidentiality, caching, timeouts, version tracking, uncertainty invariants, the frontend contract and experiment determinism. |
| [`configs/explainable_ai_v1.json`](../configs/explainable_ai_v1.json) | Committed configuration for the measured study. |
| [`reports/explainable_ai_v1/README.md`](reports/explainable_ai_v1/README.md) | Committed snapshot of the measured study, its reproducibility digest and limitations. |

## Explanation families

`DecisionExplainer` turns already-computed evidence into one versioned
envelope. It does not re-attribute a model when a surface already exposes its
own contributions.

| Kind | Entry point | Evidence source |
|---|---|---|
| `GLOBAL_MODEL` | `explain_global_importance(report)` | `ImportanceReport` from permutation, mean absolute SHAP or linear coefficients. |
| `LOCAL_PREDICTION` | `explain_local_prediction(explanation)` | `LocalExplanation` from any local attribution method. |
| `LOCAL_PREDICTION` | `explain_integrated_gradients(...)` | Computes a path integral from a supplied baseline and then wraps it as a local explanation. |
| `DETECTOR_CONTRIBUTIONS` | `explain_detector_contributions(assessment)` | `DetectorExplanationInput`, or a `HybridAssessment`-shaped object. |
| `BEHAVIORAL_ANOMALY` | `explain_behavioral_anomaly(evidence)` | `BehavioralAnomalyInput` with label-free deviation signals. |
| `GRAPH_NODE_RISK` | `explain_graph_node(report, node_id=...)` | `GraphNodeExplanationInput`, or a `GraphRiskReport`-shaped object. |
| `GRAPH_RELATIONSHIP_RISK` | `explain_graph_relationship(report, edge_id=...)` | `GraphRelationshipExplanationInput`, or a `GraphRiskReport`-shaped object. |
| `COMPOSITE_ASSESSMENT` | `compose(sections, subject_id=...)` | Several `DecisionExplanation` sections for one subject. |

A `DecisionExplanation` carries `explanation_id`, schema and method versions,
`generated_at`, subject and model identifiers, score and baseline, evidence
rows, an uncertainty summary, a deterministic human summary, frontend chart
payloads, provenance, degradation state and a content hash. An
`AssessmentExplanation` groups sections and reports an evidence-weighted
overall confidence; sections answer different questions and must not be summed
into a single truth claim.

## Attribution methods and guidance

`recommend_method(family, n_features=..., differentiable=...)` is the
pre-registered selection rule. Exact enumeration is preferred whenever it is
affordable because it has no sampling error; `max_features_exact` defaults to
8. `explanation_method_guidance(n_features=...)` exposes the same rule for the
dashboard.

| Method | What it computes | Assumption and limit |
|---|---|---|
| `exact_shapley` | Every coalition value, so the Shapley values are exact for the supplied value function. | Cost is `2**n` coalitions times the background size; limited to `max_features_exact` features. |
| `kernel_shap` | Sampled coalitions plus an efficiency-corrected weighted least-squares solve. | Sampling error depends on `kernel_samples` and `seed`; works for black boxes. |
| `linear_additive` | `phi_i = w_i * (x_i - E[x_i])` for an additive model. | Exact only when the model is linear and the background expectation is interventional. |
| `integrated_gradients` | Midpoint path integral from a baseline to the instance. | Requires a gradient; completeness holds only when the path is smooth. The residual is reported as `additivity_error`. |
| `occlusion` | Replace one feature with its background value and record the score change. | Cheap and honest, but not additive. It is the timeout fallback and a diagnostic, not a substitute for Shapley values. |

Global importance methods:

- **Permutation importance** shuffles one column and measures the mean score
  drop. On additive models this statistic can cancel because shuffling
  preserves the feature mean; it was also unstable in the measured study.
  Treat it as a dependence diagnostic, not a ranking guarantee.
- **Mean absolute SHAP** aggregates local absolute attributions. Its stability
  is measured by resampling instances, not by treating signed per-instance
  attributions as repeats.
- **Linear coefficient importance** uses coefficient magnitude times a feature
  scale. It is exact for the model's linear form but is not the same quantity
  as mean absolute attribution over a finite sample.

Deletion fidelity replaces the top-k features with background means and
compares the score change against random k-subsets. The experiment uses
held-out instances and absolute per-instance changes, because a mean signed
drop cancels to zero on additive models. The module-level signed ratio is
retained in the run record for transparency.

## Confidence and uncertainty

Confidence is a deterministic composition of available evidence. It is a
review aid, not a calibrated probability that the model output or the
explanation is correct.

- `score` is uncertainty on `[0, 1]`; `confidence` is its complement after
  method, coverage and degradation penalties. The schema rejects any summary
  where `confidence != 1 - score`, where either tier disagrees with its
  numeric value, or where a composite assessment's `overall_confidence`
  differs from its uncertainty summary. A payload therefore cannot claim
  high confidence and high uncertainty at the same time.
- Tiers are `low` at or below 0.33, `moderate` up to 0.66, and `high` above
  0.66. `coverage` reports how much of the expected evidence was available.
- Local confidence falls with additivity error, a small background, a degraded
  fallback or a timeout. For linear and Integrated Gradients explanations the
  background supplies display buckets only, so it does not reduce confidence.
- Detector confidence combines reported confidence, coverage, disagreement and
  unavailable detectors. An unavailable detector is not evidence of benign
  activity.
- Behavioural confidence combines signal count, distance from the review
  threshold and deviation strength. It does not assert malicious intent.
- Graph confidence combines the graph model's reported confidence and
  uncertainty with contributor availability. Graph risk is advisory only.
- A review is recommended when confidence is below the configured floor, the
  explanation is degraded or timed out, the label is suspicious or high risk,
  or expected evidence is missing.

## Confidentiality and data minimisation

The schemas deliberately have no field for a raw feature value, prompt,
credential or secret:

- Local evidence reduces each value to a coarse `ValueBucket` (`low`,
  `typical`, `high` or `unknown`).
- Detector free-form evidence dictionaries are ignored. Only identifiers,
  status, risk, confidence, weights, latency and short reason codes are
  copied.
- Graph contributor values are not copied; only the name, contribution,
  direction and a screened description are retained.
- Free text is length-limited, control characters are stripped, and
  secret-shaped strings (bearer tokens, `sk-` keys, password/secret/token
  assignments and private-key markers) are replaced with a fallback.
- `VisualizationPayload` rejects forbidden series keys such as `raw_value`,
  `feature_value`, `prompt`, `token`, `password` and `credential`.
- `to_frontend()` emits no raw values and no internal configuration.

This is defence in depth, not a complete data-loss-prevention system. A
reviewer who needs the underlying record must use an authorized audit path,
not this payload.

## Caching, timeouts and versioning

`DecisionExplainerConfig` controls composition:

| Field | Default | Meaning |
|---|---:|---|
| `max_seconds` | 2.0 | Decision-layer composition budget. |
| `top_k` | 5 | Maximum top factors in a summary. |
| `max_evidence` | 12 | Maximum evidence rows retained. |
| `cache_ttl_seconds` | 300.0 | Per-entry cache lifetime. |
| `cache_max_entries` | 256 | LRU capacity. |
| `strict_timeout` | false | Raise instead of degrading when the budget expires. |
| `include_visualizations` | true | Include frontend chart payloads. |
| `review_confidence_floor` | 0.5 | Below this, review is recommended. |
| `causal_claim` | false | Fixed; cannot be enabled. |

- The cache key binds explanation kind, subject, source hash and the full
  configuration fingerprint. Changing any policy field produces a different
  key. The cache is a bounded LRU with per-entry TTL and exposes hit, miss,
  eviction and expiration counters.
- The attribution engines enforce their own budgets. The decision layer adds a
  composition budget. In non-strict mode an exhausted budget reduces
  confidence by 0.20, caps coverage at 0.5, marks the payload `degraded` and
  `timeout_reached`, and recommends review. In strict mode it raises
  `DecisionExplanationTimeout` with the stage name.
- `ExplanationVersionStore` keeps a bounded, in-memory history per
  `(model_id, model_version, kind)`. Each record carries the explanation hash
  and the hash it supersedes. It is an observability aid, not an audit ledger;
  durable audit records belong to the security audit path.

## Frontend contract

`DecisionExplanation.to_frontend()` returns a flat, JSON-safe payload intended
for OpenCode's future dashboard:

```json
{
  "schema_version": "1.0.0",
  "method_version": "1.0.0",
  "explanation_id": "uuid",
  "generated_at": "UTC timestamp",
  "kind": "local_prediction",
  "subject_id": "subject",
  "model": {"model_id": "model", "model_version": "1.0.0"},
  "score": {"label": "risk", "value": 0.82, "baseline": 0.41, "direction": "increases"},
  "confidence": {"value": 0.78, "tier": "high", "coverage": 1.0},
  "uncertainty": {"score": 0.22, "tier": "low", "reasons": [], "interpretation": "..."},
  "summary": {"headline": "...", "narrative": "...", "top_factors": ["..."], "review_recommended": false, "caveats": ["..."]},
  "evidence": [
    {"evidence_id": "...", "kind": "feature_attribution", "label": "feature", "contribution": 0.12, "abs_contribution": 0.12, "share": 0.4, "direction": "increases", "confidence": 0.8, "rank": 1, "bucket": "typical", "available": true, "description": "..."}
  ],
  "charts": [{"chart": "waterfall", "title": "...", "series": [], "notes": []}],
  "versions": {"schema_version": "1.0.0", "method_version": "1.0.0"},
  "provenance": {},
  "state": {"degraded": false, "timeout_reached": false, "cache_hit": false, "elapsed_ms": 1.2},
  "explanation_hash": "sha256:...",
  "association_only": true,
  "causal_claim": false,
  "advisory": true,
  "authorization_effect": "none",
  "limitations": ["..."]
}
```

`AssessmentExplanation.to_frontend()` adds `assessment_id`, `overall_confidence`,
`confidence_tier` and a `sections` list of the same payloads.

Dashboard integration rules:

1. Check `schema_version` and `method_version` before rendering; unknown
   versions must be rejected or displayed as unsupported, not guessed.
2. Render `evidence` and `charts` as supplied. Do not recompute attributions in
   the browser and do not request raw feature values.
3. Surface `degraded`, `timeout_reached` and `cache_hit` so a reviewer knows the
   explanation was composed from reduced or cached evidence.
4. Treat `authorization_effect="none"` as binding. The dashboard must not use an
   explanation to allow or deny an action.
5. Show the caveats and limitations; a bar chart without them invites a causal
   reading that the numbers do not support.

Detector adapters accept a `HybridAssessment`-shaped object without importing
backend transport code. Graph adapters accept a `GraphRiskReport`-shaped
object. Free-form evidence is ignored by design.

## Measured synthetic study

Command:

```bash
python -m ml_engine.explainable_ai.experiment \
  --config ml_engine/configs/explainable_ai_v1.json
```

The committed configuration is
[`configs/explainable_ai_v1.json`](../configs/explainable_ai_v1.json). The run
writes `run.json`, `config.json` and `report.md` under `ml_engine/experiments/`
(git-ignored). The committed snapshot is
[`reports/explainable_ai_v1/README.md`](reports/explainable_ai_v1/README.md),
reproducibility digest
`sha256:503d9cfcbc5bcec78232422374b89f13ed0bfef70b0dbbb575231618a3e96d3b`.
Two consecutive runs of the same configuration produced this digest; timing
fields vary and are excluded from it.

Protocol: seed 7, 32 instances, 32 background rows, 6 features, top-k 3. Three
synthetic families are explained: a linear additive model, a
piecewise-constant stump ensemble and a small tanh network. Local methods are
exact Shapley, closed-form linear Shapley (linear model only), KernelSHAP,
Integrated Gradients (differentiable models only) and occlusion. Stability is
measured by resampling the background and perturbing the instance. Fidelity is
measured by deleting top-k attributed features against random k-subsets.
Global importances are fit on 70% of instances and scored against exact
mean-|SHAP| on the held-out 30%.

Headline measurements from the committed run:

| Family | Method | Mean background stability | Mean top-k vs exact | Mean cost (ms) |
|---|---|---:|---:|---:|
| Local | Exact Shapley | 0.939 | 1.000 | 1.93 |
| Local | Closed-form linear | 0.932 | 1.000 | 0.06 |
| Local | KernelSHAP | 0.932 | 0.958 | 2.95 |
| Local | Integrated Gradients | 0.927 | 0.930 | 0.11 |
| Local | Occlusion | 0.939 | 0.932 | 0.33 |

- Exact, closed-form, KernelSHAP and Integrated Gradients had additivity
  residuals at or below `0.00063`; occlusion is non-additive and reported as
  `n/a`.
- Global mean-|SHAP| had 0.922 mean bootstrap stability and 0.833 held-out
  top-k agreement with exact mean-|SHAP|. Permutation importance was weaker
  (0.401 stability, 0.300 held-out top-k); coefficient ranking was perfectly
  stable but only 0.500 top-k agreement with held-out mean-|SHAP|.
- Detector, behavioural and graph surfaces preserved input ordering with
  stability 0.889-1.000, fidelity 1.000 and summary top-factor match 1.000
  across ten synthetic trials each. All confidentiality checks passed.
- No result is a causal claim and no result changes a permission.

## Tests actually run

```bash
python -m pytest ml_engine/tests/test_explainable_ai.py -q \
  --confcutdir=ml_engine/tests
# 25 passed
```

Coverage includes exact Shapley additivity and hash binding, global importance
and decision composition, Integrated Gradients completeness, detector
contributions with unavailable members, behavioural secret redaction, graph
node and relationship explanations, cache hits and TTL expiration, strict and
degraded timeout behaviour, version supersession, composite assessment and
confidence binding, contradictory uncertainty rejection, advisory-boundary
rejection, visualization key screening, mean-|SHAP|
bootstrap stability, experiment determinism, artifact writing and metric
sanity. Ruff is clean for `ml_engine/explainable_ai/` and the test file.

## Limitations

- All models and inputs are synthetic. The measured numbers describe
  explanation mechanics on these models, not production security data.
- Exact Shapley is affordable only at six features. At production width,
  KernelSHAP or Integrated Gradients are the practical methods and their
  sampling error matters.
- Stability and fidelity are model-behaviour measurements. They do not show
  that a human reviewer found an explanation useful, and they do not identify
  a causal driver.
- The detector, behavioural and graph surfaces rank structured synthetic
  evidence. Their contribution rankings are definitional, not independent
  evidence that the underlying risk score is correct.
- Confidence is a deterministic heuristic, not a calibrated probability of
  correctness.
- Timing is single-process wall-clock on the experiment host and varies with
  machine load; it is excluded from the reproducibility digest.
- The version store is in-memory and bounded. It is not an audit ledger.
