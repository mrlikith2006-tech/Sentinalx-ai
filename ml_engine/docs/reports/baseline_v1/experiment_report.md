# Baseline experiment report — baseline-v1

- Config hash: `sha256:27ad12936a5275bc891872e651efdade29cc70cc3651ed4a0b170a8d78468e97`
- Dataset: `synthetic-security-events` v1.0.0
- Dataset content hash: `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Split strategy: `group_stratified`
- Seed: 42
- Generated: 2026-12-01T03:15:08.779435+00:00
- Python: 3.11.9
- scikit-learn: 1.9.1
- Git commit: `3dd99f689074da2fee420b757f02d4b23935f046` (uncommitted working-tree changes were present)

## Protocol

1. Fit TF-IDF vocabularies and numeric scalers on the training split only.
2. Select hyperparameters with group-aware CV on the training split only.
3. Fit temperature calibration on the validation split.
4. Rank models by validation macro-F1 and write a selection lock.
5. Evaluate the frozen models on the held-out test split once.

## Data boundary

| Split | Records | Groups | Label counts |
|---|---:|---:|---|
| train | 48 | 24 | {"BEHAVIORAL_ANOMALY": 8, "BENIGN": 8, "POLICY_VIOLATION": 8, "PRIVACY_RISK": 8, "SUSPICIOUS_INPUT": 8, "UNKNOWN": 8} |
| validation | 12 | 6 | {"BEHAVIORAL_ANOMALY": 2, "BENIGN": 2, "POLICY_VIOLATION": 2, "PRIVACY_RISK": 2, "SUSPICIOUS_INPUT": 2, "UNKNOWN": 2} |
| test | 12 | 6 | {"BEHAVIORAL_ANOMALY": 2, "BENIGN": 2, "POLICY_VIOLATION": 2, "PRIVACY_RISK": 2, "SUSPICIOUS_INPUT": 2, "UNKNOWN": 2} |

## Validation selection

Selected model: `svm-tfidf`.
Criterion: Highest validation macro-F1; tie-break lowest validation log loss; then lexicographic model_id. Test metrics are excluded.

| Rank | Model | Family | Features | Val macro-F1 | Val log loss | Val ECE |
|---:|---|---|---|---:|---:|---:|
| 1 | `svm-tfidf` | svm | tfidf | 0.5667 | 0.8605 | 0.1184 |
| 2 | `nb-combined` | naive_bayes | combined | 0.5667 | 1.0902 | 0.4479 |
| 3 | `nb-tfidf` | naive_bayes | tfidf | 0.5667 | 1.1149 | 0.2892 |
| 4 | `logreg-tfidf` | logistic_regression | tfidf | 0.5667 | 1.1231 | 0.2520 |
| 5 | `rf-combined` | random_forest | combined | 0.4865 | 1.5605 | 0.2205 |
| 6 | `rule-keyword-tfidf` | rule_based | tfidf | 0.4111 | 1.7516 | 0.2822 |
| 7 | `logreg-combined` | logistic_regression | combined | 0.4000 | 1.3757 | 0.1639 |
| 8 | `gb-metadata` | gradient_boosting | metadata | 0.3444 | 1.7509 | 0.2152 |
| 9 | `logreg-metadata` | logistic_regression | metadata | 0.2889 | 1.6095 | 0.2198 |
| 10 | `rf-tfidf` | random_forest | tfidf | 0.2685 | 1.4566 | 0.2008 |
| 11 | `rf-metadata` | random_forest | metadata | 0.2611 | 1.7208 | 0.0884 |
| 12 | `gb-combined` | gradient_boosting | combined | 0.1667 | 1.7434 | 0.0461 |
| 13 | `svm-combined` | svm | combined | 0.1222 | 1.7783 | 0.0429 |
| 14 | `nb-metadata` | naive_bayes | metadata | 0.1143 | 1.7518 | 0.1165 |
| 15 | `svm-metadata` | svm | metadata | 0.0476 | 1.7863 | 0.1087 |

## Held-out test metrics

| Model | Accuracy | Macro-F1 | FPR macro | FNR macro | PR-AUC | ROC-AUC | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| `rule-keyword-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5536 | 0.7542 | 0.2486 |
| `logreg-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5579 | 0.7667 | 0.4648 |
| `logreg-metadata` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4176 | 0.5500 | 0.2514 |
| `logreg-combined` | 0.3333 | 0.3000 | 0.1333 | 0.6667 | 0.4599 | 0.6167 | 0.3370 |
| `nb-tfidf` | 0.5000 | 0.4444 | 0.1000 | 0.5000 | 0.5507 | 0.7583 | 0.5568 |
| `nb-metadata` | 0.1667 | 0.1389 | 0.1667 | 0.8333 | 0.4441 | 0.5500 | 0.0805 |
| `nb-combined` | 0.4167 | 0.3444 | 0.1167 | 0.5833 | 0.5507 | 0.7583 | 0.3773 |
| `rf-tfidf` | 0.2500 | 0.2083 | 0.1500 | 0.7500 | 0.4712 | 0.7167 | 0.3648 |
| `rf-metadata` | 0.0833 | 0.1111 | 0.1833 | 0.9167 | 0.3197 | 0.5583 | 0.1889 |
| `rf-combined` | 0.2500 | 0.2593 | 0.1500 | 0.7500 | 0.4150 | 0.6000 | 0.1732 |
| `svm-tfidf` | 0.4167 | 0.3730 | 0.1167 | 0.5833 | 0.5583 | 0.7917 | 0.3206 |
| `svm-metadata` | 0.2500 | 0.2611 | 0.1500 | 0.7500 | 0.3651 | 0.5667 | 0.0561 |
| `svm-combined` | 0.3333 | 0.3111 | 0.1333 | 0.6667 | 0.4163 | 0.5917 | 0.1235 |
| `gb-metadata` | 0.2500 | 0.2056 | 0.1500 | 0.7500 | 0.4007 | 0.5917 | 0.0561 |
| `gb-combined` | 0.0833 | 0.0333 | 0.1833 | 0.9167 | 0.2781 | 0.5417 | 0.1888 |

## Calibration and inference measurements

| Model | Temperature | Status | Val log loss before | Val log loss after | Fit peak MB | Inference peak MB | Artifact KB | Mean latency ms |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `rule-keyword-tfidf` | 1.1801 | fitted | 1.7528 | 1.7516 | 0.00 | 0.01 | 530.9 | 0.0902 |
| `logreg-tfidf` | 0.1030 | fitted | 1.6456 | 1.1231 | 1.50 | 0.01 | 569.7 | 0.3976 |
| `logreg-metadata` | 1.8538 | fitted | 1.6897 | 1.6095 | 0.11 | 0.01 | 32.8 | 0.2272 |
| `logreg-combined` | 1.1451 | fitted | 1.3803 | 1.3757 | 1.50 | 0.02 | 575.5 | 0.7847 |
| `nb-tfidf` | 0.1094 | fitted | 1.6339 | 1.1149 | 0.24 | 0.04 | 599.9 | 0.4430 |
| `nb-metadata` | 0.0500 | fitted | 1.7895 | 1.7518 | 0.06 | 0.01 | 24.1 | 0.1591 |
| `nb-combined` | 0.1061 | fitted | 1.6323 | 1.0902 | 0.24 | 0.05 | 601.1 | 0.7233 |
| `rf-tfidf` | 0.2699 | fitted | 1.6289 | 1.4566 | 0.52 | 0.03 | 4005.9 | 8.4836 |
| `rf-metadata` | 2.0910 | fitted | 1.7979 | 1.7208 | 0.58 | 0.03 | 3824.0 | 8.2047 |
| `rf-combined` | 0.7073 | fitted | 1.5774 | 1.5605 | 0.53 | 0.03 | 4797.4 | 8.9772 |
| `svm-tfidf` | 0.8474 | fitted | 0.8724 | 0.8605 | 0.13 | 0.02 | 550.3 | 0.6747 |
| `svm-metadata` | 16.6946 | fitted | 2.8090 | 1.7863 | 0.09 | 0.01 | 47.8 | 0.4226 |
| `svm-combined` | 11.2874 | fitted | 2.8401 | 1.7783 | 0.14 | 0.02 | 558.0 | 1.0853 |
| `gb-metadata` | 4.8582 | fitted | 2.3396 | 1.7509 | 0.28 | 0.01 | 4433.5 | 0.5553 |
| `gb-combined` | 7.6315 | fitted | 3.3828 | 1.7434 | 0.33 | 0.02 | 9293.7 | 1.2229 |

## Per-model validation details

### `rule-keyword-tfidf`

- Family: rule_based
- Features: tfidf
- Best parameters: `{}`
- CV macro-F1: n/a (+/- n/a)
- Validation macro-F1: 0.4111
- Validation accuracy: 0.4167
- Validation PR-AUC: 0.4754
- Validation ROC-AUC: 0.6000
- Validation ECE: 0.2822
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\rule-keyword-tfidf`

### `logreg-tfidf`

- Family: logistic_regression
- Features: tfidf
- Best parameters: `{"C": 1.0}`
- CV macro-F1: 0.3821 (+/- 0.0612)
- Validation macro-F1: 0.5667
- Validation accuracy: 0.5833
- Validation PR-AUC: 0.7546
- Validation ROC-AUC: 0.8750
- Validation ECE: 0.2520
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\logreg-tfidf`

### `logreg-metadata`

- Family: logistic_regression
- Features: metadata
- Best parameters: `{"C": 10.0}`
- CV macro-F1: 0.2335 (+/- 0.0572)
- Validation macro-F1: 0.2889
- Validation accuracy: 0.2500
- Validation PR-AUC: 0.4911
- Validation ROC-AUC: 0.6833
- Validation ECE: 0.2198
- Validation OOV rate: n/a
- Test OOV rate: n/a
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\logreg-metadata`

### `logreg-combined`

- Family: logistic_regression
- Features: combined
- Best parameters: `{"C": 10.0}`
- CV macro-F1: 0.2266 (+/- 0.0532)
- Validation macro-F1: 0.4000
- Validation accuracy: 0.4167
- Validation PR-AUC: 0.5599
- Validation ROC-AUC: 0.7833
- Validation ECE: 0.1639
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\logreg-combined`

### `nb-tfidf`

- Family: naive_bayes
- Features: tfidf
- Best parameters: `{"alpha": 1.0}`
- CV macro-F1: 0.3643 (+/- 0.1190)
- Validation macro-F1: 0.5667
- Validation accuracy: 0.5833
- Validation PR-AUC: 0.7546
- Validation ROC-AUC: 0.8750
- Validation ECE: 0.2892
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\nb-tfidf`

### `nb-metadata`

- Family: naive_bayes
- Features: metadata
- Best parameters: `{"alpha": 0.1}`
- CV macro-F1: 0.1751 (+/- 0.0819)
- Validation macro-F1: 0.1143
- Validation accuracy: 0.1667
- Validation PR-AUC: 0.4539
- Validation ROC-AUC: 0.6250
- Validation ECE: 0.1165
- Validation OOV rate: n/a
- Test OOV rate: n/a
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\nb-metadata`

### `nb-combined`

- Family: naive_bayes
- Features: combined
- Best parameters: `{"alpha": 1.0}`
- CV macro-F1: 0.3626 (+/- 0.1212)
- Validation macro-F1: 0.5667
- Validation accuracy: 0.5833
- Validation PR-AUC: 0.7546
- Validation ROC-AUC: 0.8750
- Validation ECE: 0.4479
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\nb-combined`

### `rf-tfidf`

- Family: random_forest
- Features: tfidf
- Best parameters: `{"max_depth": null, "min_samples_leaf": 2, "n_estimators": 200}`
- CV macro-F1: 0.4010 (+/- 0.1168)
- Validation macro-F1: 0.2685
- Validation accuracy: 0.3333
- Validation PR-AUC: 0.6583
- Validation ROC-AUC: 0.8500
- Validation ECE: 0.2008
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\rf-tfidf`

### `rf-metadata`

- Family: random_forest
- Features: metadata
- Best parameters: `{"max_depth": null, "min_samples_leaf": 2, "n_estimators": 200}`
- CV macro-F1: 0.3127 (+/- 0.1075)
- Validation macro-F1: 0.2611
- Validation accuracy: 0.2500
- Validation PR-AUC: 0.4518
- Validation ROC-AUC: 0.7000
- Validation ECE: 0.0884
- Validation OOV rate: n/a
- Test OOV rate: n/a
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\rf-metadata`

### `rf-combined`

- Family: random_forest
- Features: combined
- Best parameters: `{"max_depth": null, "min_samples_leaf": 1, "n_estimators": 200}`
- CV macro-F1: 0.5125 (+/- 0.0841)
- Validation macro-F1: 0.4865
- Validation accuracy: 0.5000
- Validation PR-AUC: 0.6007
- Validation ROC-AUC: 0.7583
- Validation ECE: 0.2205
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\rf-combined`

### `svm-tfidf`

- Family: svm
- Features: tfidf
- Best parameters: `{"C": 0.1, "kernel": "linear"}`
- CV macro-F1: 0.3829 (+/- 0.0711)
- Validation macro-F1: 0.5667
- Validation accuracy: 0.5833
- Validation PR-AUC: 0.7694
- Validation ROC-AUC: 0.9250
- Validation ECE: 0.1184
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\svm-tfidf`

### `svm-metadata`

- Family: svm
- Features: metadata
- Best parameters: `{"C": 0.1, "gamma": "scale", "kernel": "rbf"}`
- CV macro-F1: 0.2757 (+/- 0.1378)
- Validation macro-F1: 0.0476
- Validation accuracy: 0.0833
- Validation PR-AUC: 0.3434
- Validation ROC-AUC: 0.5750
- Validation ECE: 0.1087
- Validation OOV rate: n/a
- Test OOV rate: n/a
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\svm-metadata`

### `svm-combined`

- Family: svm
- Features: combined
- Best parameters: `{"C": 1.0, "gamma": "scale", "kernel": "rbf"}`
- CV macro-F1: 0.2757 (+/- 0.1240)
- Validation macro-F1: 0.1222
- Validation accuracy: 0.1667
- Validation PR-AUC: 0.3368
- Validation ROC-AUC: 0.5750
- Validation ECE: 0.0429
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\svm-combined`

### `gb-metadata`

- Family: gradient_boosting
- Features: metadata
- Best parameters: `{"learning_rate": 0.1, "max_depth": 2, "n_estimators": 30}`
- CV macro-F1: 0.2014 (+/- 0.0583)
- Validation macro-F1: 0.3444
- Validation accuracy: 0.3333
- Validation PR-AUC: 0.3894
- Validation ROC-AUC: 0.6083
- Validation ECE: 0.2152
- Validation OOV rate: n/a
- Test OOV rate: n/a
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\gb-metadata`

### `gb-combined`

- Family: gradient_boosting
- Features: combined
- Best parameters: `{"learning_rate": 0.1, "max_depth": 2, "n_estimators": 60}`
- CV macro-F1: 0.3321 (+/- 0.0627)
- Validation macro-F1: 0.1667
- Validation accuracy: 0.2500
- Validation PR-AUC: 0.4943
- Validation ROC-AUC: 0.6000
- Validation ECE: 0.0461
- Validation OOV rate: 0.5901
- Test OOV rate: 0.6554
- Artifact: `ml_engine\experiments\baseline-v1-20261201T031226Z-27ad1293\models\gb-combined`

## Failures and warnings

- No model failed.

## Limitations

- The approved dataset is 72 synthetic template records; results do not establish real-world detection performance.
- Template overlap can make text classifiers look stronger than they will be on independently authored traffic.
- The bundled metadata contains label-derived event_family and severity fields; those fields are excluded from numeric features.
- Event timestamps are synthetic and category-correlated; they are excluded from features rather than treated as real temporal signal.
- The test split is evaluated only after validation-based selection and calibration are frozen.
- Calibration is fit on 12 validation records; temperature estimates are correspondingly uncertain.
- Inference latency and memory are measured in-process on this host with tracemalloc; they are not production service benchmarks.
- Models are experimental baselines, not approved production detectors, and must not grant permissions or replace gateway authorization.

## Reproduction

```powershell
python -m ml_engine.training.train --config ml_engine\models\baseline\configs\baseline_v1.json --output ml_engine/experiments
```
