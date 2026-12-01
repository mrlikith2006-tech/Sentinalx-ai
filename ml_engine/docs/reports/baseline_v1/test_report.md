# Held-out test report

The selection lock was written before any test prediction. Test metrics are descriptive and did not influence model choice or calibration.

Selected model (validation): `svm-tfidf`.

| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE | Mean latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `rule-keyword-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5536 | 0.7542 | 0.2486 | 0.0902 |
| `logreg-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5579 | 0.7667 | 0.4648 | 0.3976 |
| `logreg-metadata` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4176 | 0.5500 | 0.2514 | 0.2272 |
| `logreg-combined` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4599 | 0.6167 | 0.3370 | 0.7847 |
| `nb-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5507 | 0.7583 | 0.5568 | 0.4430 |
| `nb-metadata` | 0.1667 | 0.1389 | 0.1667 | 0.8333 | 0.4441 | 0.5500 | 0.0805 | 0.1591 |
| `nb-combined` | 0.4167 | 0.3444 | 0.1167 | 0.5833 | 0.5507 | 0.7583 | 0.3773 | 0.7233 |
| `rf-tfidf` | 0.2500 | 0.2083 | 0.1500 | 0.7500 | 0.4712 | 0.7167 | 0.3648 | 8.4836 |
| `rf-metadata` | 0.0833 | 0.1111 | 0.1833 | 0.9167 | 0.3197 | 0.5583 | 0.1889 | 8.2047 |
| `rf-combined` | 0.2500 | 0.2593 | 0.1500 | 0.7500 | 0.4150 | 0.6000 | 0.1732 | 8.9772 |
| `svm-tfidf` | 0.4167 | 0.3730 | 0.1167 | 0.5833 | 0.5583 | 0.7917 | 0.3206 | 0.6747 |
| `svm-metadata` | 0.2500 | 0.2611 | 0.1500 | 0.7500 | 0.3651 | 0.5667 | 0.0561 | 0.4226 |
| `svm-combined` | 0.3333 | 0.3111 | 0.1333 | 0.6667 | 0.4163 | 0.5917 | 0.1235 | 1.0853 |
| `gb-metadata` | 0.2500 | 0.2056 | 0.1500 | 0.7500 | 0.4007 | 0.5917 | 0.0561 | 0.5553 |
| `gb-combined` | 0.0833 | 0.0333 | 0.1833 | 0.9167 | 0.2781 | 0.5417 | 0.1888 | 1.2229 |

Test split: 12 records, 6 classes, 2 records per class. With this sample size a single error changes accuracy by ~0.083.
