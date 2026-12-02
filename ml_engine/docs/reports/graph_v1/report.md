# Advisory graph intelligence v1: measured comparison

**Advisory research only.** Every node and relationship risk score is a review signal. No result grants, denies or changes a permission, and no graph model replaces gateway authorization.

## Protocol

- Run: `graph-v1-20261202T033020Z-eabdba7e`
- Experiment: `graph-v1`
- Config hash: `sha256:eabdba7ee31eb6f8e9d346c081a79c7952138eb2e0f6b15fea9be10d59dd15e1`
- Dataset: `sentinelai-synthetic-organizational-graph` v1.0.0
- Dataset content hash: `sha256:d2a6ba9c422bf709be56ca39585af76881fc37a648b31c187a126dd773ec956e`
- Synthetic organizations: 30
- Snapshots: 90
- Split isolation: organizations are disjoint across train, validation and test; no node or edge identifier crosses a split.
- Feature scaler fit: training snapshots only.
- Selection: validation macro-F1, then balanced accuracy, then candidate id. Test metrics are descriptive and were not used to select or tune.
- Minimum confidence for an advisory class: 0.45

## Leakage audit

- Valid: `True`
- Organization disjoint: `True`
- Node id disjoint: `True`
- Edge id disjoint: `True`
- Temporal monotonic: `True`
- No future records: `True`
- Labels outside graph: `True`
- Train-only feature fit: `True`

## Validation leaderboard

| Rank | Candidate | Family | Macro-F1 | Accuracy | Balanced acc. | Selective acc. | UNKNOWN | Edge AUROC |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `gcn-v1` | gnn | 0.4788 | 0.5208 | 0.5024 | 0.5816 | 0.4571 | 0.9197 |
| 2 | `graphsage-v1` | gnn | 0.4698 | 0.5319 | 0.4772 | 0.6048 | 0.3130 | 0.8845 |
| 3 | `gat-v1` | gnn | 0.4585 | 0.4958 | 0.4982 | 0.5586 | 0.5983 | 0.9469 |
| 4 | `graph_statistical` | graph_statistical | 0.4276 | 0.4626 | 0.4630 | 0.4958 | 0.3463 | 0.9356 |
| 5 | `non_graph_mlp` | non_graph_mlp | 0.4167 | 0.4792 | 0.4484 | 0.4793 | 0.5319 | 0.9248 |
| 6 | `degree_heuristic` | degree_heuristic | 0.3416 | 0.4958 | 0.3766 | 0.4958 | 0.0000 | 0.8175 |

## Test leaderboard (descriptive only)

| Rank | Candidate | Family | Macro-F1 | Accuracy | Balanced acc. | Selective acc. | UNKNOWN | Edge AUROC |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `graphsage-v1` | gnn | 0.4453 | 0.5014 | 0.4500 | 0.5376 | 0.2752 | 0.8491 |
| 2 | `graph_statistical` | graph_statistical | 0.4451 | 0.4823 | 0.4789 | 0.5294 | 0.3052 | 0.9097 |
| 3 | `gcn-v1` | gnn | 0.4257 | 0.4823 | 0.4463 | 0.5636 | 0.4005 | 0.8715 |
| 4 | `non_graph_mlp` | non_graph_mlp | 0.4248 | 0.4850 | 0.4556 | 0.5250 | 0.5640 | 0.8960 |
| 5 | `gat-v1` | gnn | 0.4158 | 0.4659 | 0.4617 | 0.5964 | 0.5477 | 0.9062 |
| 6 | `degree_heuristic` | degree_heuristic | 0.3013 | 0.4605 | 0.3315 | 0.4605 | 0.0000 | 0.7755 |

## Graph versus non-graph comparison

- Best validation GNN: `gcn-v1` with macro-F1 0.4788.
- Non-graph MLP validation macro-F1: 0.4167; GNN minus MLP = +0.0621.
- Graph-statistical logistic validation macro-F1: 0.4276; GNN minus statistical = +0.0513.
- Degree/clustering heuristic validation macro-F1: 0.3416; GNN minus heuristic = +0.1372.

## Selection

- Validation-selected candidate: `gcn-v1`.
- Selected validation macro-F1: 0.4788.
- Selected validation UNKNOWN rate: 0.4571.
- Selected test macro-F1 (descriptive): 0.4257.
- Selected test UNKNOWN rate (descriptive): 0.4005.
- Selection lock: `sha256:f3bfca2f95a7861b25b6cc86c8f3063d7e0853c3b92a25981c057147ccdc467b`.
- Selection used validation metrics only. Test metrics are recorded for description and never entered the ranking or any hyperparameter choice.

## Edge and graph anomaly results

- Graph anomaly AUROC (snapshot has an active latent compromise seed): 0.1667.
- That label is invisible in node features for seeds without behavioural effects, and snapshots of one organization share its seeds, so the effective sample size is the number of held-out organizations.
- Best GNN validation edge AUROC: 0.9197.

## Explanation examples

These are local gradient and occlusion summaries for the validation-selected graph candidate. They are explanatory signals, not causal claims.

- `synth-test-01:session:06:0` (HIGH_RISK, score 0.798): Advisory HIGH_RISK for synth-test-01:session:06:0: score 0.798, confidence 0.805. Main factors: session_duration_log, session_auth_strength, node_type_session. Neighbor influence: synth-test-01:agent:06 (-0.018), synth-test-01:resource:01 (+0.003). This is not proof of malicious intent.
- `synth-test-01:event:003` (HIGH_RISK, score 0.751): Advisory HIGH_RISK for synth-test-01:event:003: score 0.751, confidence 0.692. Main factors: event_category_score, event_severity, degree_centrality. Neighbor influence: synth-test-01:agent:06 (-0.081), synth-test-01:session:06:0 (-0.474). This is not proof of malicious intent.
- `synth-test-01:session:00:0` (HIGH_RISK, score 0.708): Advisory HIGH_RISK for synth-test-01:session:00:0: score 0.708, confidence 0.636. Main factors: session_duration_log, betweenness_centrality, relation_count_session_ownership. Neighbor influence: synth-test-01:agent:00 (+0.032), synth-test-01:resource:01 (-0.227). This is not proof of malicious intent.

## Measured findings

- `gcn-v1` validation macro-F1 0.4788, accuracy 0.5208, UNKNOWN 0.4571; test macro-F1 0.4257 (descriptive).
- `graphsage-v1` validation macro-F1 0.4698, accuracy 0.5319, UNKNOWN 0.3130; test macro-F1 0.4453 (descriptive).
- `gat-v1` validation macro-F1 0.4585, accuracy 0.4958, UNKNOWN 0.5983; test macro-F1 0.4158 (descriptive).
- `graph_statistical` validation macro-F1 0.4276, accuracy 0.4626, UNKNOWN 0.3463; test macro-F1 0.4451 (descriptive).
- `non_graph_mlp` validation macro-F1 0.4167, accuracy 0.4792, UNKNOWN 0.5319; test macro-F1 0.4248 (descriptive).
- `degree_heuristic` validation macro-F1 0.3416, accuracy 0.4958, UNKNOWN 0.0000; test macro-F1 0.3013 (descriptive).

## Limitations

- All graph risk estimates are advisory and cannot change permissions.
- The evaluation uses synthetic organizational graphs only; results do not establish real-world detection performance.
- Synthetic ground truth is generated by a latent process and is not a measure of actual compromise.
- The node and edge risk scores are research signals, not proof of malicious intent.

## Reproduction

```powershell
$env:PYTHONPATH = "<repository root>"
python -m ml_engine.graph_intelligence.graph_risk_analyzer `
  --config ml_engine/configs/graph_v1.json `
  --output ml_engine/experiments
```
