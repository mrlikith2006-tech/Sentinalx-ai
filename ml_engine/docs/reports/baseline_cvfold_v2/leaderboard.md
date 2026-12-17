# Baseline validation leaderboard

Selection is based on validation macro-F1 only. Test metrics are not included in this ranking.

| Rank | Model | Family | Features | CV macro-F1 | Val accuracy | Val macro-F1 | Val log loss | Val ECE |
|---:|---|---|---|---:|---:|---:|---:|---:|
| 1 | `svm-tfidf` | svm | tfidf | 0.3454 | 0.5833 | 0.5667 | 0.8605 | 0.1184 |
| 2 | `nb-combined` | naive_bayes | combined | 0.3337 | 0.5833 | 0.5667 | 1.0852 | 0.3658 |
| 3 | `nb-tfidf` | naive_bayes | tfidf | 0.3010 | 0.5833 | 0.5667 | 1.1149 | 0.2892 |
| 4 | `logreg-tfidf` | logistic_regression | tfidf | 0.3465 | 0.5833 | 0.5667 | 1.4668 | 0.3213 |
| 5 | `rf-combined` | random_forest | combined | 0.4268 | 0.5000 | 0.4865 | 1.5403 | 0.2293 |
| 6 | `rule-keyword-tfidf` | rule_based | tfidf | n/a | 0.4167 | 0.4111 | 1.7516 | 0.2822 |
| 7 | `logreg-combined` | logistic_regression | combined | 0.2613 | 0.4167 | 0.4000 | 1.3757 | 0.1639 |
| 8 | `logreg-metadata` | logistic_regression | metadata | 0.2363 | 0.2500 | 0.2889 | 1.6095 | 0.2198 |
| 9 | `rf-metadata` | random_forest | metadata | 0.3044 | 0.2500 | 0.2611 | 1.7208 | 0.0884 |
| 10 | `gb-metadata` | gradient_boosting | metadata | 0.1938 | 0.2500 | 0.2611 | 1.7205 | 0.0729 |
| 11 | `rf-tfidf` | random_forest | tfidf | 0.3542 | 0.3333 | 0.2241 | 1.3950 | 0.2394 |
| 12 | `svm-combined` | svm | combined | 0.2845 | 0.2500 | 0.2056 | 1.7806 | 0.0441 |
| 13 | `gb-combined` | gradient_boosting | combined | 0.3377 | 0.2500 | 0.1667 | 1.7432 | 0.0331 |
| 14 | `nb-metadata` | naive_bayes | metadata | 0.1751 | 0.1667 | 0.1143 | 1.7518 | 0.1165 |
| 15 | `svm-metadata` | svm | metadata | 0.2798 | 0.0833 | 0.0476 | 1.7863 | 0.1087 |

Selected model: `svm-tfidf`.
Locked at: 2026-12-06T16:11:54.578380+00:00.
