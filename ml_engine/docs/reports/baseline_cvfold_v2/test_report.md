# Held-out test report

The selection lock was written before any test prediction. Test metrics are descriptive and did not influence model choice or calibration.

Selected model (validation): `svm-tfidf`.

| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE | Mean latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `rule-keyword-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5536 | 0.7542 | 0.2486 | 0.1866 |
| `logreg-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5849 | 0.8167 | 0.4030 | 0.9185 |
| `logreg-metadata` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4176 | 0.5500 | 0.2514 | 0.6053 |
| `logreg-combined` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4599 | 0.6167 | 0.3370 | 1.6859 |
| `nb-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5507 | 0.7583 | 0.5568 | 0.9931 |
| `nb-metadata` | 0.1667 | 0.1389 | 0.1667 | 0.8333 | 0.4441 | 0.5500 | 0.0805 | 0.4353 |
| `nb-combined` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5491 | 0.7500 | 0.4511 | 1.0018 |
| `rf-tfidf` | 0.3333 | 0.2976 | 0.1333 | 0.6667 | 0.4571 | 0.7167 | 0.2968 | 9.2029 |
| `rf-metadata` | 0.0833 | 0.1111 | 0.1833 | 0.9167 | 0.3197 | 0.5583 | 0.1889 | 16.2136 |
| `rf-combined` | 0.2500 | 0.1852 | 0.1500 | 0.7500 | 0.3963 | 0.6167 | 0.1922 | 9.2698 |
| `svm-tfidf` | 0.4167 | 0.3730 | 0.1167 | 0.5833 | 0.5583 | 0.7917 | 0.3206 | 1.2137 |
| `svm-metadata` | 0.2500 | 0.2611 | 0.1500 | 0.7500 | 0.3651 | 0.5667 | 0.0561 | 1.0436 |
| `svm-combined` | 0.2500 | 0.2444 | 0.1500 | 0.7500 | 0.4595 | 0.6833 | 0.0442 | 2.0202 |
| `gb-metadata` | 0.1667 | 0.1500 | 0.1667 | 0.8333 | 0.3592 | 0.5083 | 0.1194 | 1.0684 |
| `gb-combined` | 0.0833 | 0.0333 | 0.1833 | 0.9167 | 0.3409 | 0.5833 | 0.1897 | 2.2160 |

Test split: 12 records, 6 classes, 2 records per class. With this sample size a single error changes accuracy by ~0.083.
