# Hybrid v1 candidate leaderboard

Validation ranks candidates; test columns are descriptive only. All results are advisory.

## Validation

| Rank | Candidate | Macro-F1 | Accuracy | UNKNOWN | Selective acc. | False BENIGN on HIGH_RISK |
|---|---|---|---|---|---|---|
| 1 | single:transformer | 0.9143 | 0.9167 | 0.2500 | 1.0000 | 0 |
| 2 | single:traditional_ml | 0.7818 | 0.7500 | 0.1667 | 0.7000 | 0 |
| 3 | individual:transformer | 0.7000 | 0.8333 | 0.0000 | 0.8333 | 0 |
| 4 | individual:traditional_ml | 0.5032 | 0.5833 | 0.0000 | 0.5833 | 0 |
| 5 | ablation:without_verified_context | 0.1769 | 0.2500 | 0.9167 | 1.0000 | 0 |
| 6 | hybrid:full | 0.1769 | 0.2500 | 0.9167 | 1.0000 | 0 |
| 7 | individual:rule_keyword | 0.1250 | 0.3333 | 0.0000 | 0.3333 | 0 |
| 8 | individual:statistical_anomaly | 0.0714 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 9 | single:statistical_anomaly | 0.0714 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 10 | ablation:without_rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 11 | ablation:without_statistical_anomaly | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 12 | ablation:without_traditional_ml | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 13 | ablation:without_transformer | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 14 | individual:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 15 | single:rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 16 | single:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |

## Test

| Rank | Candidate | Macro-F1 | Accuracy | UNKNOWN | Selective acc. | False BENIGN on HIGH_RISK |
|---|---|---|---|---|---|---|
| 1 | single:traditional_ml | 0.5278 | 0.5000 | 0.0833 | 0.4545 | 0 |
| 2 | individual:traditional_ml | 0.3500 | 0.4167 | 0.0000 | 0.4167 | 0 |
| 3 | individual:transformer | 0.3197 | 0.4167 | 0.0000 | 0.4167 | 0 |
| 4 | single:transformer | 0.2614 | 0.3333 | 0.2500 | 0.4444 | 0 |
| 5 | individual:rule_keyword | 0.1250 | 0.3333 | 0.0000 | 0.3333 | 0 |
| 6 | individual:statistical_anomaly | 0.1250 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 7 | single:statistical_anomaly | 0.1250 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 8 | ablation:without_rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 9 | ablation:without_statistical_anomaly | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 10 | ablation:without_traditional_ml | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 11 | ablation:without_transformer | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 12 | ablation:without_verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 13 | hybrid:full | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 14 | individual:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 15 | single:rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 16 | single:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |

