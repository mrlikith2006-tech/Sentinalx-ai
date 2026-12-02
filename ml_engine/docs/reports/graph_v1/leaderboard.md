# Graph v1 leaderboard

Advisory research only. Test values are descriptive and were not used for selection.

| Candidate | Family | Validation macro-F1 | Validation selective acc. | Validation UNKNOWN | Test macro-F1 | Test UNKNOWN | Edge AUROC (val/test) |
|---|---|---:|---:|---:|---:|---:|---:|
| `gcn-v1` | gnn | 0.4788 | 0.5816 | 0.4571 | 0.4257 | 0.4005 | 0.9197 / 0.8715 |
| `graphsage-v1` | gnn | 0.4698 | 0.6048 | 0.3130 | 0.4453 | 0.2752 | 0.8845 / 0.8491 |
| `gat-v1` | gnn | 0.4585 | 0.5586 | 0.5983 | 0.4158 | 0.5477 | 0.9469 / 0.9062 |
| `graph_statistical` | graph_statistical | 0.4276 | 0.4958 | 0.3463 | 0.4451 | 0.3052 | 0.9356 / 0.9097 |
| `non_graph_mlp` | non_graph_mlp | 0.4167 | 0.4793 | 0.5319 | 0.4248 | 0.5640 | 0.9248 / 0.8960 |
| `degree_heuristic` | degree_heuristic | 0.3416 | 0.4958 | 0.0000 | 0.3013 | 0.0000 | 0.8175 / 0.7755 |
