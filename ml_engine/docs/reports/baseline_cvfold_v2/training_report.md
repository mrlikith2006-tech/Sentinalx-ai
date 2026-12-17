# Training report — `baseline-cvfold-v2b-20261206`

- Profile: `gpu_standard`
- Experiment: `baseline-v1`
- Config hash: `sha256:27ad12936a5275bc891872e651efdade29cc70cc3651ed4a0b170a8d78468e97`
- Profile hash: `sha256:0cfb6f46ead25e4b131da16caf3ba5222b55dd5cdce674fa291d103d7aec90f1`
- Started: 2026-12-06T16:08:12.450531+00:00
- Completed: 2026-12-06T16:12:10.107662+00:00
- Duration: 237.5366 s
- Resumed: False
- Incomplete: **False**

## Dataset version

- Dataset: `synthetic-security-events` v1.0.0
- Content hash: `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Manifest digest: `sha256:8c5b45b52b9ee2e90658e534e8635d0c6725f0aa19781a4eb0a14b80e81c2d7a`
- Seed: 42
- Split strategy: `group_stratified`
- Records: 72
- Splits: {"test": 12, "train": 48, "validation": 12}

## Selection

- Selected model (validation): `svm-tfidf`
- Selection criterion: Highest validation macro-F1; tie-break lowest validation log loss; then lexicographic model_id. Test metrics are excluded.
- Selection uses test metrics: False
- Selection lock valid: True

## Validation leaderboard

| Rank | Model | Val macro-F1 | Val log loss | Val accuracy |
|---:|---|---:|---:|---:|
| 1 | `svm-tfidf` | 0.5667 | 0.8605 | 0.5833 |
| 2 | `nb-combined` | 0.5667 | 1.0852 | 0.5833 |
| 3 | `nb-tfidf` | 0.5667 | 1.1149 | 0.5833 |
| 4 | `logreg-tfidf` | 0.5667 | 1.4668 | 0.5833 |
| 5 | `rf-combined` | 0.4865 | 1.5403 | 0.5000 |
| 6 | `rule-keyword-tfidf` | 0.4111 | 1.7516 | 0.4167 |
| 7 | `logreg-combined` | 0.4000 | 1.3757 | 0.4167 |
| 8 | `logreg-metadata` | 0.2889 | 1.6095 | 0.2500 |
| 9 | `rf-metadata` | 0.2611 | 1.7208 | 0.2500 |
| 10 | `gb-metadata` | 0.2611 | 1.7205 | 0.2500 |
| 11 | `rf-tfidf` | 0.2241 | 1.3950 | 0.3333 |
| 12 | `svm-combined` | 0.2056 | 1.7806 | 0.2500 |
| 13 | `gb-combined` | 0.1667 | 1.7432 | 0.2500 |
| 14 | `nb-metadata` | 0.1143 | 1.7518 | 0.1667 |
| 15 | `svm-metadata` | 0.0476 | 1.7863 | 0.0833 |

## Model results

| Model | Family | Features | CV macro-F1 | Val macro-F1 | Test macro-F1 | Artifact hash |
|---|---|---|---:|---:|---:|---|
| `rule-keyword-tfidf` | rule_based | tfidf | n/a | 0.4111 | 0.4444 | `sha256:62e4468005fde3e6dc7d2de6727b64e21697a06c29af33a902f05ed6918b4b7f` |
| `logreg-tfidf` | logistic_regression | tfidf | 0.3465 | 0.5667 | 0.4444 | `sha256:b6a66ec14bc09311929fb4e54a7fa1cf5e252c0c733ced3e14d96fa089d6b3df` |
| `logreg-metadata` | logistic_regression | metadata | 0.2363 | 0.2889 | 0.3000 | `sha256:95424fda6ce3c6eb7bb85925f52028d4cf29d348f85ac0a936384328649f882e` |
| `logreg-combined` | logistic_regression | combined | 0.2613 | 0.4000 | 0.3000 | `sha256:e77c6507219b4ae640dfb960772af622cc4b4c84d4c6dba9df49216574a7b448` |
| `nb-tfidf` | naive_bayes | tfidf | 0.3010 | 0.5667 | 0.4444 | `sha256:57fd48309af4aa4c4acf3808cd0b341c7edaf90fa841c1eec2ccbabe99f00d81` |
| `nb-metadata` | naive_bayes | metadata | 0.1751 | 0.1143 | 0.1389 | `sha256:9a685e8f2e01b4468f5ae4216d63140c7817ff483a80b997a476eae9ad3ec3e4` |
| `nb-combined` | naive_bayes | combined | 0.3337 | 0.5667 | 0.4444 | `sha256:c3a813d4f56fd15213d81fd50da2c3ae6ac43447281fd54b5cdc1ed34ebe8c58` |
| `rf-tfidf` | random_forest | tfidf | 0.3542 | 0.2241 | 0.2976 | `sha256:0e05a891a8ec12210e6f1ae1576bd9502a6bae454a57db6f82b464fb5a4ce590` |
| `rf-metadata` | random_forest | metadata | 0.3044 | 0.2611 | 0.1111 | `sha256:ac62b391e028863a0da6f1c64a5c7bc086f5f008ece196c56ba3e74134f0b906` |
| `rf-combined` | random_forest | combined | 0.4268 | 0.4865 | 0.1852 | `sha256:8fb3405e6d5e7e35cfe73b821336db5704ac64c9717dc4bd7a643484724fa82a` |
| `svm-tfidf` | svm | tfidf | 0.3454 | 0.5667 | 0.3730 | `sha256:1ce91e16105e99f586de0e10d1503d678935acf8ae3dba91959403d893704bad` |
| `svm-metadata` | svm | metadata | 0.2798 | 0.0476 | 0.2611 | `sha256:991c1efbe3dcafc2ba41197192b8b02a6784a544846743a929d86b848aa455dd` |
| `svm-combined` | svm | combined | 0.2845 | 0.2056 | 0.2444 | `sha256:530c0692127aef721b8e99721768e590a256f74c00363bcf068073d74508efe5` |
| `gb-metadata` | gradient_boosting | metadata | 0.1938 | 0.2611 | 0.1500 | `sha256:35028d1c92b7e3c70d54b78e7b9ad83dde553b3c8dd3dd8fbd97767e1782d5e7` |
| `gb-combined` | gradient_boosting | combined | 0.3377 | 0.1667 | 0.0333 | `sha256:5074209d9356e8abd20be12348778efbbec1a676bac7b346fa9c2bd37f32a684` |

## Hyperparameters and optimisation

### `rule-keyword-tfidf`

- Strategy: `none`
- Backend: `rule_based`
- Candidates: 1
- Early stopped: False
- Fallback: none

```json
{}
```

### `logreg-tfidf`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "C": 0.1
}
```

### `logreg-metadata`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "C": 10.0
}
```

### `logreg-combined`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "C": 10.0
}
```

### `nb-tfidf`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "alpha": 1.0
}
```

### `nb-metadata`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "alpha": 0.1
}
```

### `nb-combined`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "alpha": 0.5
}
```

### `rf-tfidf`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 8
- Early stopped: False
- Fallback: none

```json
{
  "max_depth": null,
  "min_samples_leaf": 2,
  "n_estimators": 100
}
```

### `rf-metadata`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 8
- Early stopped: False
- Fallback: none

```json
{
  "max_depth": null,
  "min_samples_leaf": 2,
  "n_estimators": 200
}
```

### `rf-combined`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 8
- Early stopped: False
- Fallback: none

```json
{
  "max_depth": null,
  "min_samples_leaf": 1,
  "n_estimators": 100
}
```

### `svm-tfidf`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 3
- Early stopped: False
- Fallback: none

```json
{
  "C": 0.1,
  "kernel": "linear"
}
```

### `svm-metadata`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 6
- Early stopped: False
- Fallback: none

```json
{
  "C": 0.1,
  "gamma": "scale",
  "kernel": "rbf"
}
```

### `svm-combined`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 6
- Early stopped: False
- Fallback: none

```json
{
  "C": 10.0,
  "gamma": "scale",
  "kernel": "rbf"
}
```

### `gb-metadata`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 4
- Early stopped: False
- Fallback: none

```json
{
  "learning_rate": 0.1,
  "max_depth": 3,
  "n_estimators": 30
}
```

### `gb-combined`

- Strategy: `grid`
- Backend: `sklearn_grid_search`
- Candidates: 4
- Early stopped: False
- Fallback: none

```json
{
  "learning_rate": 0.1,
  "max_depth": 2,
  "n_estimators": 30
}
```

## Environment and hardware

- Python: 3.11.9
- Platform: Windows-10-10.0.26300-SP0
- Git commit: `2da1fcfe7558cbdbc57d318012724e70bd17a775`
- Git dirty: true
- Requested device: `cuda`
- Device used: `cpu`
- CUDA visible: False
- CPU count: 24
- Total memory (MB): 16107.87

## Resource usage

- Wall time: 237.5366 s
- Peak RSS: 320.3090 MB
- CPU seconds: 228.2031
- Peak GPU allocated: n/a MB

## Artifacts

| Model | Version | Path | Size (bytes) |
|---|---|---|---:|
| `rule-keyword-tfidf` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/rule-keyword-tfidf` | 543594 |
| `logreg-tfidf` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/logreg-tfidf` | 583287 |
| `logreg-metadata` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/logreg-metadata` | 33629 |
| `logreg-combined` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/logreg-combined` | 589305 |
| `nb-tfidf` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/nb-tfidf` | 614319 |
| `nb-metadata` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/nb-metadata` | 24628 |
| `nb-combined` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/nb-combined` | 615497 |
| `rf-tfidf` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/rf-tfidf` | 2334039 |
| `rf-metadata` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/rf-metadata` | 3915826 |
| `rf-combined` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/rf-combined` | 2740518 |
| `svm-tfidf` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/svm-tfidf` | 563508 |
| `svm-metadata` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/svm-metadata` | 48970 |
| `svm-combined` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/svm-combined` | 572260 |
| `gb-metadata` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/gb-metadata` | 4624296 |
| `gb-combined` | 0.1.0 | `ml_engine/experiments/baseline-cvfold-v2b-20261206/models/gb-combined` | 5052881 |

## Tracking

- Backend: `local`
- Run ID: `baseline-cvfold-v2b-20261206`
- MLflow run ID: `None`
- Fallback reason: mlflow is not installed; using deterministic local tracking

## Test isolation

- Features are fit on the training split.
- Hyperparameters are selected with group-aware CV on the training split.
- Temperature calibration is fit on the validation split.
- The selection lock is written before any test prediction.
- Test metrics are descriptive and are not used for model selection.

## Known limitations

- The approved dataset is 72 synthetic template records; results do not establish real-world detection performance.
- Template overlap can make text classifiers look stronger than they will be on independently authored traffic.
- The bundled metadata contains label-derived event_family and severity fields; those fields are excluded from numeric features.
- Event timestamps are synthetic and category-correlated; they are excluded from features rather than treated as real temporal signal.
- The test split is evaluated only after validation-based selection and calibration are frozen.
- Calibration is fit on 12 validation records; temperature estimates are correspondingly uncertain.
- Inference latency and memory are measured in-process on this host with tracemalloc; they are not production service benchmarks.
- Models are experimental baselines, not approved production detectors, and must not grant permissions or replace gateway authorization.
- In-process pipeline with in-memory records; no durable storage is provided.
- Feature hashing and lexical tokenization are not a calibrated detector.
- This pipeline does not train, promote or authorize a model.
- External benchmark data is metadata-only unless separately approved and imported.
- Bundled records are abstract synthetic descriptions, not real prompts.
- Custom licence terms require owner review before external distribution.
- The GPU standard profile records GPU availability but the bundled scikit-learn estimators execute on CPU.
- The bundled dataset is synthetic; results do not establish real-world detection performance.
- MLflow and Optuna are optional. The recorded tracking backend and optimization backend state which implementation actually ran.

## Reproduction

```powershell
python -m ml_engine.training.train --profile gpu_standard --run-id baseline-cvfold-v2b-20261206
```

The run metadata is in `training_run.json`; the baseline run evidence is in `run.json`, `selection.json`, `selection.lock` and `experiment_report.md`.
