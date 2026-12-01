# Transformer validation leaderboard

Selection uses validation macro-F1 only. Test metrics are not included in this ranking.

| Rank | Model | Params (M) | Val accuracy | Val macro-F1 | Val log loss | Val ECE | Temperature | Train s |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | `modernbert-base` | 149.6552 | 0.9167 | 0.9111 | 0.0961 | 0.0658 | 0.1413 | 20.1 |
| 2 | `roberta-base` | 124.6979 | 0.9167 | 0.9111 | 0.2708 | 0.1191 | 0.7947 | 16.6 |
| 3 | `distilbert-base-uncased` | 66.9855 | 0.7500 | 0.7556 | 0.4929 | 0.2183 | 0.7165 | 7.9 |
| 4 | `bert-base-uncased` | 110.1064 | 0.7500 | 0.7444 | 1.0510 | 0.2405 | 0.7081 | 16.2 |
| 5 | `deberta-v3-base` | 184.0000 | 0.6667 | 0.5619 | 0.8296 | 0.3124 | 0.3166 | 36.7 |

A candidate that failed to load or train is recorded in the experiment report and is not ranked.
