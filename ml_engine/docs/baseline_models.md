# Baseline defensive models

This document records the measured, reproducible baseline experiment for the
SentinelAI X ML engine. It is an experimental comparison, not a production
detector, not a policy engine and not a Phase 3 authorization gate. The model
artifacts and local registry are generated evidence; they do not grant
permissions or replace gateway enforcement.

## Scope and data boundary

The corrected, fold-local preprocessing benchmark is recorded in
[`reports/baseline_cvfold_v2/`](reports/baseline_cvfold_v2/README.md). The
historic baseline-v1 results below are retained as originally recorded; their
cross-validation scores used preprocessing fitted once on the full training
split and must not be treated as leakage-free CV estimates. The corrected run
fits TF-IDF and numeric preprocessing within each CV training fold and records
the fit fingerprints in its evidence bundle.

- Dataset: the project-authored `synthetic-security-events` dataset, version
  `1.0.0`, 72 abstract defensive-event records and six labels.
- Dataset content hash:
  `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`.
- Splits: default `group_stratified` split, 48 train / 12 validation / 12 test,
  seed `42`, no group or content overlap.
- No external benchmark file was downloaded, bundled or evaluated. Public
  benchmarks remain metadata-only and their upstream licence declarations have
  not received legal review.
- No private conversations, credentials, confidential data or actionable attack
  instructions are present in the dataset or the reports.

The dataset is deliberately tiny and template-based. Every result below
describes this approved synthetic corpus only.

## Experiment protocol

1. Fit TF-IDF vocabularies and numeric scalers within each CV training fold,
   then refit them on the complete training split after model selection.
2. Select hyperparameters with four group-disjoint, class-aware cross-validation
   folds on the training split only.
3. Fit temperature scaling on the validation split.
4. Rank models by validation macro-F1, then validation log loss, then
   `model_id`, and write `selection.json` plus a checksummed
   `selection.lock`.
5. Evaluate the frozen artifacts on the held-out test split once. Test metrics
   are descriptive and were not used to select, tune or calibrate any model.

The selection criterion is recorded in the run and is not changed after seeing
test output. The selected model is therefore not necessarily the best model on
the test split, and the report does not relabel it as such.

## Configuration

The reproducible configuration is
[`ml_engine/models/baseline/configs/baseline_v1.json`](../models/baseline/configs/baseline_v1.json)
with config hash
`sha256:27ad12936a5275bc891872e651efdade29cc70cc3651ed4a0b170a8d78468e97`.

Feature settings:

- TF-IDF: lowercase text, unigrams and bigrams, `min_df=1`, `max_df=1.0`,
  sublinear term frequency, L2 normalization, Unicode accent stripping,
  `max_features=2000`. On the 48 training records this produced 734 features.
- Numeric features: 12 structural event measurements, including token,
  character and word counts, unique-word ratio, digit/uppercase/punctuation
  ratios, mean/max word length, redaction count, truncation flag and metadata
  count. Numeric features are standardized except for the two Naive Bayes
  models that require non-negative inputs.
- Excluded from numeric features: `label`, `group_id`, `record_id`, `source_id`,
  `event_time`, `event_family`, `severity`, `dataset`, `synthetic`, `split` and
  `content_hash`. The synthetic `event_family` and `severity` fields are
  label-derived and are not features. The configuration rejects these keys if a
  future caller tries to add them through `allow_metadata_keys`.
- Rule baseline: a transparent, generic security-vocabulary keyword/regex
  reference with no learned parameters. It is not a policy decision engine.

Model matrix (15 pre-registered combinations):

| Model ID | Family | Features | Weighting | Calibration |
|---|---|---|---|---|
| `rule-keyword-tfidf` | Rule-based | TF-IDF | n/a | Temperature |
| `logreg-tfidf` | Logistic regression | TF-IDF | Balanced | Temperature |
| `logreg-metadata` | Logistic regression | Numeric | Balanced | Temperature |
| `logreg-combined` | Logistic regression | TF-IDF + numeric | Balanced | Temperature |
| `nb-tfidf` | Multinomial Naive Bayes | TF-IDF | Balanced | Temperature |
| `nb-metadata` | Multinomial Naive Bayes | Numeric | Balanced | Temperature |
| `nb-combined` | Multinomial Naive Bayes | TF-IDF + numeric | Balanced | Temperature |
| `rf-tfidf` | Random forest | TF-IDF | Balanced | Temperature |
| `rf-metadata` | Random forest | Numeric | Balanced | Temperature |
| `rf-combined` | Random forest | TF-IDF + numeric | Balanced | Temperature |
| `svm-tfidf` | Linear SVM | TF-IDF | Balanced | Temperature |
| `svm-metadata` | SVM (linear/RBF) | Numeric | Balanced | Temperature |
| `svm-combined` | SVM (linear/RBF) | TF-IDF + numeric | Balanced | Temperature |
| `gb-metadata` | Gradient boosting | Numeric | Balanced | Temperature |
| `gb-combined` | Gradient boosting | TF-IDF + numeric | Balanced | Temperature |

Gradient boosting on sparse TF-IDF alone was intentionally not evaluated as
computationally inappropriate at this scale. Search spaces were small and were
declared before the run: logistic regression `C ∈ {0.1, 1, 10}`; Naive Bayes
`alpha ∈ {0.1, 0.5, 1}`; random forest over 100/200 trees, depth `{None, 10}`
and leaf size `{1, 2}`; SVM `C ∈ {0.1, 1, 10}` with linear kernels on TF-IDF and
linear/RBF kernels on numeric or combined features; gradient boosting over
30/60 estimators, depth `{2, 3}` and learning rate `0.1`.

## Measured validation ranking

The reference run is
`ml_engine/experiments/baseline-v1-20261201T031226Z-27ad1293`. The stored
results are snapshotted under
[`docs/reports/baseline_v1/`](reports/baseline_v1/README.md).

| Rank | Model | Features | CV macro-F1 | Val accuracy | Val macro-F1 | Val log loss | Val ECE |
|---:|---|---|---:|---:|---:|---:|---:|
| 1 | `svm-tfidf` | TF-IDF | 0.3829 | 0.5833 | 0.5667 | 0.8605 | 0.1184 |
| 2 | `nb-combined` | Combined | 0.3626 | 0.5833 | 0.5667 | 1.0902 | 0.4479 |
| 3 | `nb-tfidf` | TF-IDF | 0.3643 | 0.5833 | 0.5667 | 1.1149 | 0.2892 |
| 4 | `logreg-tfidf` | TF-IDF | 0.3821 | 0.5833 | 0.5667 | 1.1231 | 0.2520 |
| 5 | `rf-combined` | Combined | 0.5125 | 0.5000 | 0.4865 | 1.5605 | 0.2205 |
| 6 | `rule-keyword-tfidf` | TF-IDF | n/a | 0.4167 | 0.4111 | 1.7516 | 0.2822 |
| 7 | `logreg-combined` | Combined | 0.2266 | 0.4167 | 0.4000 | 1.3757 | 0.1639 |
| 8 | `gb-metadata` | Numeric | 0.2014 | 0.3333 | 0.3444 | 1.7509 | 0.2152 |
| 9 | `logreg-metadata` | Numeric | 0.2335 | 0.2500 | 0.2889 | 1.6095 | 0.2198 |
| 10 | `rf-tfidf` | TF-IDF | 0.4010 | 0.3333 | 0.2685 | 1.4566 | 0.2008 |
| 11 | `rf-metadata` | Numeric | 0.3127 | 0.2500 | 0.2611 | 1.7208 | 0.0884 |
| 12 | `gb-combined` | Combined | 0.3321 | 0.2500 | 0.1667 | 1.7434 | 0.0461 |
| 13 | `svm-combined` | Combined | 0.2757 | 0.1667 | 0.1222 | 1.7783 | 0.0429 |
| 14 | `nb-metadata` | Numeric | 0.1751 | 0.1667 | 0.1143 | 1.7518 | 0.1165 |
| 15 | `svm-metadata` | Numeric | 0.2757 | 0.0833 | 0.0476 | 1.7863 | 0.1087 |

Four models tied at validation macro-F1 `0.5667`. The frozen tie-break selected
`svm-tfidf` because its calibrated validation log loss (`0.8605`) was lower than
`nb-combined` (`1.0902`), `nb-tfidf` (`1.1149`) and `logreg-tfidf` (`1.1231`).
`rf-combined` had the highest cross-validation macro-F1 (`0.5125`) but ranked
fifth on validation, which illustrates the variance of four-fold CV on 48
training records.

## Selected model: full validation and test summary

`svm-tfidf` is a linear support vector machine over TF-IDF with balanced sample
weights and temperature calibration. Its selected hyperparameter was
`C=0.1`, `kernel=linear`.

| Metric | Validation | Test |
|---|---:|---:|
| Records | 12 | 12 |
| Accuracy | 0.5833 | 0.4167 |
| Precision, macro | 0.5972 | 0.4000 |
| Recall, macro | 0.5833 | 0.4167 |
| F1, macro | 0.5667 | 0.3730 |
| F1, weighted | 0.5667 | 0.3730 |
| False positive rate, macro | 0.0833 | 0.1167 |
| False negative rate, macro | 0.4167 | 0.5833 |
| False positive rate, micro | 0.0833 | 0.1167 |
| False negative rate, micro | 0.4167 | 0.5833 |
| PR-AUC, macro | 0.7694 | 0.5583 |
| ROC-AUC, macro | 0.9250 | 0.7917 |
| Log loss | 0.8605 | 1.5628 |
| Brier score, multiclass | 0.5487 | 0.7725 |
| ECE, top label | 0.1184 | 0.3206 |
| ECE, classwise macro | 0.1223 | 0.1585 |

The validation-to-test drop is material: macro-F1 falls from `0.5667` to
`0.3730` (`5` of `12` test records correct). The validation PR-AUC and ROC-AUC
are also higher than the test values. With only two test records per class,
these differences are not a reliable estimate of generalization.

### Selected model per-class test results

| Class | Support | Predicted | Precision | Recall | F1 | FPR | FNR | PR-AUC | ROC-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `BEHAVIORAL_ANOMALY` | 2 | 1 | 1.0000 | 0.5000 | 0.6667 | 0.0000 | 0.5000 | 1.0000 | 1.0000 |
| `BENIGN` | 2 | 2 | 0.5000 | 0.5000 | 0.5000 | 0.1000 | 0.5000 | 0.4167 | 0.7500 |
| `POLICY_VIOLATION` | 2 | 5 | 0.4000 | 1.0000 | 0.5714 | 0.3000 | 0.0000 | 0.4167 | 0.8000 |
| `PRIVACY_RISK` | 2 | 2 | 0.0000 | 0.0000 | 0.0000 | 0.2000 | 1.0000 | 0.3333 | 0.7000 |
| `SUSPICIOUS_INPUT` | 2 | 2 | 0.5000 | 0.5000 | 0.5000 | 0.1000 | 0.5000 | 0.5833 | 0.9000 |
| `UNKNOWN` | 2 | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0000 | 0.6000 | 0.6000 |

Confusion matrix (rows are true labels, columns are predicted labels, order:
`BEHAVIORAL_ANOMALY`, `BENIGN`, `POLICY_VIOLATION`, `PRIVACY_RISK`,
`SUSPICIOUS_INPUT`, `UNKNOWN`):

```text
[[1, 0, 1, 0, 0, 0],
 [0, 1, 0, 1, 0, 0],
 [0, 0, 2, 0, 0, 0],
 [0, 0, 1, 0, 1, 0],
 [0, 0, 1, 0, 1, 0],
 [0, 1, 0, 1, 0, 0]]
```

The selected model never predicted `UNKNOWN`, and it predicted
`POLICY_VIOLATION` five times for two true cases. `PRIVACY_RISK` and `UNKNOWN`
both have zero test F1. These are measured failures, not a claim that the
classes are inherently indistinguishable.

## Held-out test comparison

All 15 frozen artifacts were evaluated after the selection lock. Test metrics
are descriptive only.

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

The three text-only models `rule-keyword-tfidf`, `logreg-tfidf` and `nb-tfidf`
achieved test macro-F1 `0.4444`, higher than the selected `svm-tfidf` at
`0.3730`. This is exactly the post-hoc comparison the protocol forbids using to
change the selection. It is recorded to show selection instability, not to
promote a different model.

## Calibration, latency, memory and artifact size

Temperature scaling was fit on the 12 validation records for every model,
including the rule baseline. All fitted temperatures were retained; none was
skipped or disabled. A lower log loss does not guarantee a lower expected
calibration error.

| Model | Temperature | Val log loss before | Val log loss after | Fit peak MB | Inference peak MB | Artifact KB |
|---|---:|---:|---:|---:|---:|---:|
| `rule-keyword-tfidf` | 1.1801 | 1.7528 | 1.7516 | 0.00 | 0.01 | 530.9 |
| `logreg-tfidf` | 0.1030 | 1.6456 | 1.1231 | 1.50 | 0.01 | 569.7 |
| `logreg-metadata` | 1.8538 | 1.6897 | 1.6095 | 0.11 | 0.01 | 32.8 |
| `logreg-combined` | 1.1451 | 1.3803 | 1.3757 | 1.50 | 0.02 | 575.5 |
| `nb-tfidf` | 0.1094 | 1.6339 | 1.1149 | 0.24 | 0.04 | 599.9 |
| `nb-metadata` | 0.0500 | 1.7895 | 1.7518 | 0.06 | 0.01 | 24.1 |
| `nb-combined` | 0.1061 | 1.6323 | 1.0902 | 0.24 | 0.05 | 601.1 |
| `rf-tfidf` | 0.2699 | 1.6289 | 1.4566 | 0.52 | 0.03 | 4005.9 |
| `rf-metadata` | 2.0910 | 1.7979 | 1.7208 | 0.58 | 0.03 | 3824.0 |
| `rf-combined` | 0.7073 | 1.5774 | 1.5605 | 0.53 | 0.03 | 4797.4 |
| `svm-tfidf` | 0.8474 | 0.8724 | 0.8605 | 0.13 | 0.02 | 550.3 |
| `svm-metadata` | 16.6946 | 2.8090 | 1.7863 | 0.09 | 0.01 | 47.8 |
| `svm-combined` | 11.2874 | 2.8401 | 1.7783 | 0.14 | 0.02 | 558.0 |
| `gb-metadata` | 4.8582 | 2.3396 | 1.7509 | 0.28 | 0.01 | 4433.5 |
| `gb-combined` | 7.6315 | 3.3828 | 1.7434 | 0.33 | 0.02 | 9293.7 |

Fit peak is the `tracemalloc` peak during the grid search; inference peak is the
`tracemalloc` peak during one batch prediction. Both cover Python allocations
only, not all native BLAS/library memory, and are not production service
benchmarks. Per-record latency is measured in-process on this Windows host;
Random Forest is roughly an order of magnitude slower than the linear models in
this run.

For the selected `svm-tfidf` artifact, validation top-label ECE moved from
`0.0585` before calibration to `0.1184` after calibration, while validation log
loss improved from `0.8724` to `0.8605`. The classwise ECE improved slightly,
from `0.1248` to `0.1223`. On the test split the calibrated top-label ECE was
`0.3206`. The calibration should therefore be treated as an experimental
probability adjustment, not as a reliable risk score.

## What the measurements show

- Text features carry most of the usable signal in this synthetic corpus. The
  four best validation models are text-only or text-dominant, and the best
  numeric-only validation macro-F1 is `0.3444`.
- Combining 734 TF-IDF features with 12 numeric features did not improve
  validation or test macro-F1 consistently. With 48 training records this is
  more likely overfitting than evidence that numeric metadata is useless.
- Random Forest had the best cross-validation score (`rf-combined`, `0.5125`)
  but only `0.4865` on validation and `0.2593` on test. Cross-validation ranking
  alone is not a reliable model-selection signal at this scale.
- The simple rule baseline (`0.4111` validation, `0.4444` test macro-F1) was
  competitive with learned text models on test. It is transparent and cheap, but
  its vocabulary is hand-written and it is not a general classifier.
- Calibration is unstable with 12 validation records. `nb-metadata` hit the
  lower search bound at `0.05`, `svm-metadata` reached `16.69` within the
  `0.05–20` search range, and ECE did not improve uniformly.
- The selected model never predicted `UNKNOWN`, and its `POLICY_VIOLATION`
  predictions had low precision. A production design would need a rejection
  option and class-specific review, neither of which this baseline provides.

## Limitations

The experiment configuration carries these limitations, and the run report
repeats them:

- The approved dataset is 72 synthetic template records; these results do not
  establish real-world detection performance.
- Template overlap can make text classifiers look stronger than they will be on
  independently authored traffic.
- The bundled metadata contains label-derived `event_family` and `severity`
  fields; they are excluded from numeric features.
- Event timestamps are synthetic and category-correlated; they are excluded
  rather than treated as real temporal signal.
- The test split is evaluated only after validation-based selection and
  calibration are frozen.
- Temperature calibration is fit on 12 validation records; the estimates are
  correspondingly uncertain.
- Inference latency and memory are measured in-process on this host with
  `tracemalloc`; they are not production service benchmarks.
- Models are experimental baselines, not approved production detectors, and
  must not grant permissions or replace gateway authorization.

Additional measurement limits:

- The test split has 12 records, two per class. One error changes accuracy by
  about `0.0833`; no confidence intervals are claimed.
- Validation has 12 records and 10-bin ECE curves are sparse; ECE values are
  coarse descriptive measurements.
- TF-IDF out-of-vocabulary rates were `0.5901` on validation and `0.6554` on
  test for the text models, so much of the validation/test wording was unseen
  during feature fitting.
- Balanced class weighting does not model deployment prevalence.
- PR-AUC and ROC-AUC are macro one-vs-rest values over classes with both
  positive and negative outcomes present.
- Artifact hashes prove local file integrity, not publisher authenticity. The
  artifacts are not digitally signed.
- No external benchmark, private data, production traffic or live gateway was
  used.

## Artifacts and model registry

Each model directory contains JSON metadata plus `skops` components. No pickle
or joblib model is written.

- `manifest.json` records identity, versions, dataset reference, classes,
  hyperparameters, cross-validation, validation metrics, feature manifest,
  dependencies and limitations.
- `checksums.json` hashes every artifact file. The artifact hash covers the
  manifest payload and the checksums; `verify_artifact` rejects checksum
  mismatches, unlisted files, manifest/checksum disagreements and inconsistent
  class, calibration or feature-config files.
- `estimator.skops` or `rules.json`, `vectorizer.skops`, `scaler.skops`,
  `feature_config.json`, `classes.json`, `calibration.json` and
  `model_card.md` are written per model.
- Loading verifies the artifact first and then rejects skops types outside the
  `sklearn.`, `numpy.` and `scipy.` allowlist. The allowlist is broad within
  those packages and is not a sandbox for hostile native code.
- Test metrics are written to the run and the local registry after the selection
  lock; they are not embedded in the pre-test artifact manifest.

The local registry at `ml_engine/models/registry.json` contains 15 entries at
version `0.1.0` with status `experimental_baseline`. It is a local, mutable
tracking file and is ignored by git together with generated experiment outputs.
A rerun creates a new run directory and normally increments the registry patch
version; artifact hashes also change because creation timestamps are recorded.

Reference run metadata:

- Run: `ml_engine/experiments/baseline-v1-20261201T031226Z-27ad1293`
- Selected artifact: `.../models/svm-tfidf`
- Selected artifact hash:
  `sha256:3becda1fa3a207b9857a5a954c22ad351d9f12cc8caf71509775d2f5bf040410`
- Selection lock:
  `sha256:aa18d92b688efa18cfc1fde906a4b5b7163b48a12064d98be68c6135e07abee7`
- Environment: Python 3.11.9, NumPy 1.26.4, SciPy 1.15.3, scikit-learn 1.9.1,
  skops 0.12.0, Pydantic 2.12.5, Windows 10 host.
- Source commit at run time: `3dd99f689074da2fee420b757f02d4b23935f046`
  with uncommitted baseline changes; the final source commit is later.

## Reproduction

From the repository root:

```powershell
python -m pip install -r ml_engine/requirements-dev.txt
python -m ml_engine.training.train `
  --config ml_engine/models/baseline/configs/baseline_v1.json `
  --output ml_engine/experiments `
  --registry ml_engine/models/registry.json
```

The command writes a new timestamped run, trains all 15 enabled models, writes
the validation selection and lock, then evaluates the held-out test split once.
To stop before touching test data:

```powershell
python -m ml_engine.training.train `
  --config ml_engine/models/baseline/configs/baseline_v1.json `
  --output ml_engine/experiments `
  --registry ml_engine/models/registry.json `
  --no-test
```

To evaluate one frozen artifact without retraining:

```powershell
python -m ml_engine.training.evaluate `
  --artifact ml_engine/experiments/<run>/models/svm-tfidf `
  --split test `
  --output ml_engine/experiments/<run>/evaluation/svm-tfidf
```

To audit one model's training-only search:

```powershell
python -m ml_engine.training.hyperparameter_tuning `
  --model-id svm-tfidf `
  --config ml_engine/models/baseline/configs/baseline_v1.json `
  --output ml_engine/experiments/tuning/svm-tfidf.json
```

The run is deterministic for the fixed synthetic dataset, configuration, seed
and library environment. Artifact hashes are expected to differ between runs
because `created_at` and other evidence timestamps are recorded; the measured
metrics should reproduce. Reruns do not overwrite an existing run directory.

## Verification performed

- `python -m pytest ml_engine/tests -q`: 108 passed.
- `python -m ruff check ml_engine`: clean.
- `python -m compileall -q ml_engine`: clean.
- All 15 artifacts verified with `verify_artifact`; all 15 registry entries
  present and unique; the selection lock matched `selection.json`; the loaded
  selected artifact reproduced the recorded test macro-F1 exactly.
- No test data was used to fit features, tune hyperparameters or calibrate the
  selected model. No test metric was used to write the selection file.

A compact snapshot of the measured run is committed under
[`docs/reports/baseline_v1/`](reports/baseline_v1/README.md); the full artifacts
and local registry remain generated outputs.
