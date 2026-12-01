# Baseline validation leaderboard

Selection is based on validation macro-F1 only. Test metrics are not included in this ranking.

| Rank | Model | Family | Features | CV macro-F1 | Val accuracy | Val macro-F1 | Val log loss | Val ECE |
|---:|---|---|---|---:|---:|---:|---:|---:|
| 1 | `svm-tfidf` | svm | tfidf | 0.3829 | 0.5833 | 0.5667 | 0.8605 | 0.1184 |
| 2 | `nb-combined` | naive_bayes | combined | 0.3626 | 0.5833 | 0.5667 | 1.0902 | 0.4479 |
| 3 | `nb-tfidf` | naive_bayes | tfidf | 0.3643 | 0.5833 | 0.5667 | 1.1149 | 0.2892 |
| 4 | `logreg-tfidf` | logistic_regression | tfidf | 0.3821 | 0.5833 | 0.5667 | 1.1231 | 0.2520 |
| 5 | `rf-combined` | random_forest | combined | 0.5125 | 0.5000 | 0.4865 | 1.5605 | 0.2205 |
| 6 | `rule-keyword-tfidf` | rule_based | tfidf | n/a | 0.4167 | 0.4111 | 1.7516 | 0.2822 |
| 7 | `logreg-combined` | logistic_regression | combined | 0.2266 | 0.4167 | 0.4000 | 1.3757 | 0.1639 |
| 8 | `gb-metadata` | gradient_boosting | metadata | 0.2014 | 0.3333 | 0.3444 | 1.7509 | 0.2152 |
| 9 | `logreg-metadata` | logistic_regression | metadata | 0.2335 | 0.2500 | 0.2889 | 1.6095 | 0.2198 |
| 10 | `rf-tfidf` | random_forest | tfidf | 0.4010 | 0.3333 | 0.2685 | 1.4566 | 0.2008 |
| 11 | `rf-metadata` | random_forest | metadata | 0.3127 | 0.2500 | 0.2611 | 1.7208 | 0.0884 |
| 12 | `gb-combined` | gradient_boosting | combined | 0.3321 | 0.2500 | 0.1667 | 1.7434 | 0.0461 |
| 13 | `svm-combined` | svm | combined | 0.2757 | 0.1667 | 0.1222 | 1.7783 | 0.0429 |
| 14 | `nb-metadata` | naive_bayes | metadata | 0.1751 | 0.1667 | 0.1143 | 1.7518 | 0.1165 |
| 15 | `svm-metadata` | svm | metadata | 0.2757 | 0.0833 | 0.0476 | 1.7863 | 0.1087 |

Selected model: `svm-tfidf`.
Locked at: 2026-12-01T03:14:59.052936+00:00.
