# Transformer held-out test report

Selection, calibration and OOD thresholds were frozen before this evaluation. The test split was evaluated once per artifact and was not used to tune anything.

| Model | Accuracy | Macro-F1 | Weighted-F1 | PR-AUC | ROC-AUC | Log loss | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| `distilbert-base-uncased` | 0.5833 | 0.5278 | 0.5278 | 0.7750 | 0.9167 | 1.2812 | 0.4367 |
| `bert-base-uncased` | 0.5000 | 0.4352 | 0.4352 | 0.6999 | 0.8333 | 1.5311 | 0.2795 |
| `roberta-base` | 0.5833 | 0.5389 | 0.5389 | 0.6852 | 0.8583 | 1.4630 | 0.2576 |
| `deberta-v3-base` | 0.3333 | 0.2698 | 0.2698 | 0.7198 | 0.8417 | 1.3752 | 0.3508 |
| `modernbert-base` | 0.3333 | 0.2444 | 0.2444 | 0.5169 | 0.8083 | 9.4922 | 0.6135 |
| `svm-tfidf` (baseline reference) | 0.4167 | 0.3730 | 0.3730 | 0.5583 | 0.7917 | 1.5628 | 0.3206 |

The baseline reference row is the validation-selected `svm-tfidf` from `baseline_v1`. The highest baseline test macro-F1 was 0.4444 from `rule-keyword-tfidf`; that observation is post-hoc and was not used for selection.

The test split has 12 records, two per class. One error changes accuracy by about 0.083, so differences between adjacent rows are not statistically meaningful.
