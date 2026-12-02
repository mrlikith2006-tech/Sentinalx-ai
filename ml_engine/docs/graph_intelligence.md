# Advisory graph security intelligence (synthetic)

This document describes the experimental graph intelligence engine in
[`../graph_intelligence/`](../graph_intelligence/) and the measured comparison
run `graph-v1`. It is research evidence, not a production runbook.

**Every output is advisory.** No graph score grants, denies or modifies a
permission, and no graph model is wired into gateway authorization. All graphs
are synthetic; the engine never reads, infers or maps a real organization,
identity, endpoint or network.

## Boundaries

| Rule | Enforcement |
|---|---|
| Synthetic only | `SecurityGraph.synthetic` defaults to `True`; `validate_graph` reports `non_synthetic_graph`, and training, inference and analysis reject non-synthetic graphs. |
| Advisory only | Every report, prediction, visualization and artifact sets `advisory_only=True` and `authorization_effect="none"`; Pydantic validators reject any other value. |
| No labels in the graph | Node, edge and metadata keys containing `label`, `ground_truth`, `target`, `y_true` or `risk_label` are rejected, and `SyntheticSnapshot` carries ground truth beside the graph. |
| No permission effect | `build_graph_visualization` and `GraphRiskAnalyzer` accept risk scores but expose no permission field; `advisory_boundary()` lists prohibited uses. |
| No real-world mapping | The generator draws bounded synthetic entities only; there is no importer for external telemetry. |

## Implemented surface

| Requirement | Implementation |
|---|---|
| Graph construction | `GraphBuilder`, `build_graph_from_records` |
| Schema validation | `validate_graph`, `GraphValidationReport`, `ALLOWED_EDGE_ENDPOINTS` |
| Node feature extraction | `GraphFeatureExtractor` (50 node features) |
| Edge feature extraction | `GraphFeatureExtractor` (15 edge features) |
| Temporal snapshots | `TemporalGraphSequence`, `build_temporal_sequence`, generator snapshots |
| Graph statistics | `compute_graph_statistics`, `GraphStatistics` |
| Graph anomaly scoring | `GraphAnomalyScorer` (training-only robust z-score) |
| Node risk estimation | `GraphRiskAnalyzer.assess_graph`, `NodeRiskAssessment` |
| Relationship risk estimation | `RelationshipRiskAssessment` |
| Visualization contract | `GraphVisualization`, `build_graph_visualization` |
| Model training | `GraphTrainer` with `GraphNodeClassifier` (GCN/GAT/GraphSAGE) |
| Inference | `GraphModelPredictor`, `predict_training_result` |
| Model versioning | `save_graph_artifact`, `verify_graph_artifact`, `load_graph_artifact`, `GraphModelRegistry` |
| Explainable risk | gradient-times-input attributions, neighbor occlusion, relationship factor breakdown |

## Graph schema

Seven node types and seven relationship types. Each node type has required,
label-free attributes; unit-interval attributes are range-checked and
booleans/closed vocabularies are type-checked at construction.

| Node type | Required attributes |
|---|---|
| `ai_agent` | `trust_tier`, `privilege_level`, `external_identity`, `observed_activity` |
| `tool` | `sensitivity`, `approved`, `scope` |
| `service` | `criticality`, `external_exposure`, `availability` |
| `session` | `authentication_strength`, `duration_minutes`, `unusual_hours` |
| `resource` | `classification`, `contains_pii`, `sensitivity` |
| `security_event` | `severity`, `category` |
| `policy` | `coverage`, `enforcement` |

| Relationship | Allowed endpoints | Required attributes |
|---|---|---|
| `agent_tool` | agent → tool | `frequency` |
| `agent_service` | agent → service | `frequency` |
| `session_ownership` | agent → session | `frequency` |
| `resource_access` | session → resource | `authorized`, `frequency` |
| `service_dependency` | service → service | `dependency_weight` |
| `security_event_association` | event → agent/session/tool/service/resource | `association_strength` |
| `policy_reference` | policy → agent/tool/service/resource | `enforcement_weight` |

`validate_graph` produces stable codes: `non_synthetic_graph`,
`authorization_effect`, `organization_mismatch`, `future_node`,
`dangling_source`, `dangling_target`, `self_loop`, `invalid_endpoint_types`,
`future_edge`.

## Synthetic generator

- 30 organizations (18 train, 6 validation, 6 test), 3 snapshots each, 30 days.
- Per organization: 2–4 policies, 8–12 approved tools, 5–8 services, 10–14
  resources, 8–12 AI agents, 1–2 sessions per agent, resource accesses,
  security events.
- Splits are organization-disjoint; no node or edge identifier crosses a split.
- 1,783 nodes and about 3,900 edges across the 30 final snapshots.

### Latent compromise process

Each organization has one to three latent compromise seeds (agent, tool,
service or resource) with an onset between 25% and 80% of the observation
window. Seeds and onsets are never stored in the graph. After onset:

- denied resource access for sessions owned by a seeded agent gains +0.40
  probability (capped at 0.92);
- a security event becomes 0.70 likely instead of 0.28, and severity gains
  +0.25.

Ground truth is computed from three synthetic terms plus bounded noise:

```
raw_risk = 0.42 * intrinsic_mean + 0.23 * observed_behaviour
         + 0.35 * propagation + uniform(0, 0.08)
propagation = max over active seeds within 2 hops of 0.95 * 0.62 ** distance
behaviour   = min(1, 0.55 * unauthorized_access_share
                    + 0.30 * event_association + 0.15 * event_severity)
```

Labels are per-snapshot relative tiers at the 55th and 85th percentiles
(BENIGN / SUSPICIOUS / HIGH_RISK). This keeps classes balanced enough to train
but makes the task "rank nodes within this snapshot", not "estimate an absolute
probability of compromise". The propagation term is partly invisible in
features, so every model has a bounded ceiling; this is a property of the
generator, not of any candidate.

## Features

- Node features (50): 7 type indicators, 20 intrinsic attributes (trust,
  privilege, tool approval/scope, service exposure, session authentication and
  duration, resource classification, event severity/category, policy coverage),
  and 23 structural features (degree and log degrees, degree/betweenness/
  closeness centrality, clustering, k-core, isolation, neighbour type ratios,
  relation counts).
- Edge features (15): 7 relation indicators, authorization flag, log frequency,
  dependency weight, association strength, enforcement weight, source/target
  log degree, reverse-edge flag.
- Standardization is fit only on the training snapshots and clipped to ±8.
- `intrinsic` mode drops structural and degree features so the non-graph MLP
  cannot see topology.

## Models

| Candidate | Family | What it sees |
|---|---|---|
| `gcn-v1` | GNN | Node features + 2-layer GCN message passing |
| `gat-v1` | GNN | Node features + 2-layer GAT (4 heads) with edge features |
| `graphsage-v1` | GNN | Node features + 2-layer GraphSAGE (PyG `SAGEConv`, no edge channels) |
| `non_graph_mlp` | non-graph | Intrinsic node features only, no edges |
| `graph_statistical` | graph-statistical | Full structural features + pure-NumPy multinomial logistic regression |
| `degree_heuristic` | graph-statistical | Non-learned 0.6·normalized degree + 0.4·clustering score |

Training: AdamW, balanced class weights, early stopping on validation macro-F1
(160 epochs maximum, patience 30), then temperature scaling fit on validation
logits. Selection uses validation macro-F1, then balanced accuracy, then
candidate id. Test metrics are computed for description only.

## Leakage controls

`audit_graph_dataset` fails the run unless all of the following hold:

- organizations are disjoint across train/validation/test;
- node and edge identifiers are disjoint;
- snapshot cutoffs strictly increase per organization;
- no node or edge post-dates its snapshot cutoff;
- no label-like attribute is present in any graph;
- the feature schema records exactly the training split's graph, node and edge
  counts (train-only scaler fit).

All nine boolean audit checks passed for the recorded run. `GraphLeakageAudit`
also validates that `valid` equals the conjunction of those checks and the
absence of `issues`, so a record cannot claim success while reporting a
failure.

## Risk analysis and explanations

- Anomaly score: per-feature robust z-score against training median/MAD,
  clipped at 6; node score is `0.6 * mean + 0.4 * max` of normalized z-scores.
- Node risk: `(1 - 0.15) * model_risk + 0.15 * anomaly_score`, where
  `model_risk = 0.5 * P(SUSPICIOUS) + P(HIGH_RISK)`.
- Labels below `min_confidence` become `UNKNOWN` rather than a confident guess.
- Node explanations combine gradient-times-input attributions, robust-z anomaly
  contributors and occlusion deltas for up to three neighbours.
- Relationship risk: `0.55 * max(endpoint risk) + 0.20 * mean(endpoint risk) +
  0.25 * relationship factor`, where the factor is the unauthorized-access
  flag, event association strength, dependency weight, enforcement weight or a
  baseline association prior.
- Explanations are local, correlational summaries; every sentence says the score
  is not proof of malicious intent.

## Model versioning and inference

An artifact directory contains `model.pt`, `manifest.json`, `model_card.md` and
`checksums.json`. The manifest binds weights hash, artifact hash, feature
schema, calibration, validation metrics, environment, limitations and the
advisory flags. `verify_graph_artifact` recomputes hashes and rejects tampered
weights; weights load with `torch.load(..., weights_only=True)`.
`GraphModelRegistry` refuses a second artifact hash for an existing
(model_id, model_version) pair.

## Measured results (run `graph-v1-20261202T033020Z-eabdba7e`)

Validation: 6 organizations, 361 nodes, final snapshots. Test: 6 held-out
organizations, 367 nodes, final snapshots. Wall clock 137 s on CPU.

### Validation (selection split)

| Rank | Candidate | Family | Macro-F1 | Accuracy | Balanced acc. | Selective acc. | UNKNOWN | Edge AUROC |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `gcn-v1` | gnn | 0.4788 | 0.5208 | 0.5024 | 0.5816 | 0.4571 | 0.9197 |
| 2 | `graphsage-v1` | gnn | 0.4698 | 0.5319 | 0.4772 | 0.6048 | 0.3130 | 0.8845 |
| 3 | `gat-v1` | gnn | 0.4585 | 0.4958 | 0.4982 | 0.5586 | 0.5983 | 0.9469 |
| 4 | `graph_statistical` | graph-statistical | 0.4276 | 0.4626 | 0.4630 | 0.4958 | 0.3463 | 0.9356 |
| 5 | `non_graph_mlp` | non-graph | 0.4167 | 0.4792 | 0.4484 | 0.4793 | 0.5319 | 0.9248 |
| 6 | `degree_heuristic` | graph-statistical | 0.3416 | 0.4958 | 0.3766 | 0.4958 | 0.0000 | 0.8175 |

### Test (descriptive, never used for selection)

| Rank | Candidate | Macro-F1 | Accuracy | Selective acc. | UNKNOWN | Edge AUROC |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `graphsage-v1` | 0.4453 | 0.5014 | 0.5376 | 0.2752 | 0.8491 |
| 2 | `graph_statistical` | 0.4451 | 0.4823 | 0.5294 | 0.3052 | 0.9097 |
| 3 | `gcn-v1` | 0.4257 | 0.4823 | 0.5636 | 0.4005 | 0.8715 |
| 4 | `non_graph_mlp` | 0.4248 | 0.4850 | 0.5250 | 0.5640 | 0.8960 |
| 5 | `gat-v1` | 0.4158 | 0.4659 | 0.5964 | 0.5477 | 0.9062 |
| 6 | `degree_heuristic` | 0.3013 | 0.4605 | 0.4605 | 0.0000 | 0.7755 |

### Graph versus non-graph

| Comparison | Validation macro-F1 | Test macro-F1 |
|---|---:|---:|
| `gcn-v1` − `non_graph_mlp` | +0.0621 | +0.0009 |
| `graphsage-v1` − `non_graph_mlp` | +0.0531 | +0.0205 |
| `gat-v1` − `non_graph_mlp` | +0.0418 | −0.0090 |
| `graph_statistical` − `non_graph_mlp` | +0.0109 | +0.0203 |

### Risk behaviour

| Candidate | HIGH_RISK recall | HIGH_RISK precision | HIGH_RISK nodes called BENIGN | ECE |
|---|---:|---:|---:|---:|
| `gcn-v1` | 0.5424 | 0.3077 | 19 | 0.0465 |
| `gat-v1` | 0.6271 | 0.2868 | 12 | 0.0358 |
| `graphsage-v1` | 0.4237 | 0.3378 | 15 | 0.0332 |
| `graph_statistical` | 0.5763 | 0.2742 | 12 | 0.0638 |
| `non_graph_mlp` | 0.5254 | 0.2719 | 19 | 0.1028 |
| `degree_heuristic` | 0.0000 | 0.0000 | 34 | 0.3042 |

The degree heuristic never crosses the 0.75 HIGH_RISK boundary, so it labels no
node high risk; its macro-F1 comes entirely from the BENIGN/SUSPICIOUS tiers.

### Graph-level anomaly ranking

The unsupervised graph anomaly score separated held-out snapshots with an
active latent seed from those without at AUROC **0.1667** — worse than chance.
With 18 held-out snapshots from 6 organizations and positives sharing an
organization's single onset, that estimate is unstable, but the direction is a
genuine negative result: an unsupervised deviation score does not identify
latent compromise onset in this generator.

## Findings

1. Message passing helps on the selection split: all three GNNs beat the
   feature-only MLP by 4–6 macro-F1 points on validation (0.4585–0.4788 versus
   0.4167), which is the clearest graph effect measured.
2. The advantage mostly does not transfer: on held-out organizations only
   GraphSAGE improves on the MLP (+0.0205), while GCN is flat (+0.0009) and GAT
   is worse (−0.0090). Six test organizations are too few to call this a
   robust difference.
3. A non-message-passing graph-statistical model is competitive: NetworkX
   structural features plus logistic regression reach 0.4276 validation and
   0.4451 test macro-F1, matching or beating every GNN on test. Most learnable
   signal is in node attributes and local structure, not in multi-hop
   propagation.
4. Edge-level discrimination is easier than node-level classification: the best
   GNN reaches 0.9469 validation and 0.9062 test edge AUROC while its node
   macro-F1 stays near 0.42–0.48. GAT has the best edge AUROC but the lowest
   validation macro-F1, so the two tasks rank architectures differently.
5. Validation selection is unstable at this scale: validation picked `gcn-v1`,
   but test macro-F1 was higher for `graphsage-v1` (+0.0196) and
   `graph_statistical` (+0.0194). Selection over six organizations should not be
   treated as a reliable architecture decision.
6. Confidence gating trades coverage for precision: GraphSAGE abstains on 31%
   of validation nodes and reaches 0.6048 selective accuracy, while GAT abstains
   on 60% and reaches 0.5586. Ungated macro-F1 hides this trade-off, so
   selective accuracy is reported alongside it.
7. Calibration is good for the GNNs (ECE 0.033–0.047) and poor for the
   heuristic (ECE 0.304); ECE for the heuristic is not meaningful because its
   probabilities are illustrative one-hot encodings.

## Limitations

- Synthetic data only. These numbers say nothing about detection performance on
  real organizations, and the generator encodes its own assumptions.
- Ground truth is a latent-process score with per-snapshot quantile tiers, so
  classes are relative within a snapshot and roughly fixed at 55/15/30%.
- The 0.35 propagation term is partly unobservable, capping every model; the
  measured macro-F1 near 0.42–0.48 reflects that ceiling as much as model
  quality.
- Six held-out organizations give wide confidence intervals; no significance
  test is claimed, and validation selection disagreed with test ranking.
- Snapshots are modelled statically. No temporal or dynamic GNN is evaluated,
  and snapshot cutoffs are used only for visibility filtering.
- Graph-level anomaly scoring is a single unsupervised robust-z method on a
  small, organization-clustered sample; the measured AUROC of 0.1667 is a
  negative result, not a tuned detector.
- `SAGEConv` in PyTorch Geometric has no edge-attribute channel, so GraphSAGE
  does not consume the 15 edge features that GAT does; comparisons are not
  edge-feature-matched.
- The degree heuristic assigns illustrative one-hot probabilities, so its
  calibration and log-loss are not comparable.
- Thresholds (0.35/0.75 risk tiers, 0.45 confidence) are fixed experimental
  constants, not tuned policy.
- Artifacts are local files with hash checks; there is no signing, no remote
  registry, and no production approval workflow.
- No gateway integration exists, by design: graph risk cannot alter
  authorization, and promotion of any graph model would require a separate
  reviewed change.

## Reproduction

```bash
python -m pip install -r ml_engine/requirements-graph.txt
python -m ml_engine.graph_intelligence.graph_risk_analyzer \
  --config ml_engine/configs/graph_v1.json \
  --output ml_engine/experiments
python -m pytest ml_engine/tests/test_graph_intelligence.py -q
# 25 passed
```

Local runs write to `ml_engine/experiments/` (git-ignored). Two consecutive
runs of the committed configuration produced identical candidate metrics,
config hash `sha256:eabdba7e…`, dataset content hash `sha256:d2a6ba9c…` and
selection hash `sha256:f3bfca2f…`. Timings and run ids are excluded from
comparison. CPU-only: PyTorch 2.15.0+cpu, PyTorch Geometric 2.8.1, NetworkX
3.4.2, NumPy 1.26.4, Python 3.11.9 on Windows 10. `AGENTS.md` targets Python
3.12; the host runs 3.11.9 and no 3.12-only syntax is used.
