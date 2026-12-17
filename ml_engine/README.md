# SentinelAI X ML engine

This package owns defensive ML inference, behaviour and graph intelligence,
adaptive detection, explanations, and the training data boundary. It contains
the Phase 3 dataset ingestion and preprocessing pipeline under
`ml_engine/training/` and an experimental baseline-model package under
`ml_engine/models/baseline/`. The baseline work trains, calibrates and evaluates
models on the approved synthetic dataset only. It does **not** promote,
authorize, serve, or claim production readiness for any model. Additional Phase 3 modules are implemented as described in docs/phase3_architecture.md; standalone behavioral analysis remains incomplete.

## Status

Implemented:

- canonical record, taxonomy, provenance, licence and manifest schemas;
- local JSONL/CSV and in-memory ingestion adapters;
- licence and purpose validation before records are read;
- deterministic normalization, redaction, deduplication and missing-value
  policies;
- lexical tokenization and fixed-salt feature hashing without corpus fitting;
- stratified, group-aware, temporal and group-temporal splits with leakage
  checks;
- class-imbalance and dataset-quality reporting;
- content-addressed manifests, per-file checksums and bundle verification;
- a versioned JSON Schema artifact and a minimized `DatasetReference` for
  Qwen's future research-metadata handoff;
- a pre-registered 15-model baseline matrix covering rule-based, logistic
  regression, Naive Bayes, random forest, SVM and gradient-boosting families
  over TF-IDF, numeric metadata and combined features;
- training-only group-aware cross-validation, balanced class weighting and
  temperature calibration;
- measured accuracy, precision, recall, F1, false positive/negative rates,
  PR-AUC, ROC-AUC, calibration error, inference latency and memory;
- skops-based, hash-verified artifacts with model cards, a local version
  registry and a pre-test selection lock;
- a measured reference report snapshot under
  [`docs/reports/baseline_v1/`](docs/reports/baseline_v1/README.md);
- unit tests and reproducibility documentation.

Not implemented or claimed:

- production deployment or authorization; the local inference foundation is implemented, while baseline models remain experimental;
- downloading, bundling or approving any external benchmark dataset;
- durable dataset storage, catalog service or backend integration;
- legal clearance of any public benchmark licence;
- production authorization or a Phase 3 completion gate.

The measured reference run is summarized in
[`docs/baseline_models.md`](docs/baseline_models.md). Its validation-selected
model scored a held-out test macro-F1 of `0.3730`; this is a measured result on
12 synthetic test records, not a production performance claim.

## Quick start

From the repository root with a Python 3.12 environment (the current
development run used Python 3.11.9):

```powershell
python -m pip install -r ml_engine/requirements-dev.txt
python -m pytest ml_engine/tests -q
python -m ruff check ml_engine
python -m ml_engine.training.preprocessing --source synthetic --output ml_engine/artifacts/synthetic-v1 --include-text
```

The preprocessing CLI writes `manifest.json`, `quality_report.json`,
`quality_report.md`, `train.jsonl`, `validation.jsonl`, `test.jsonl` and
`checksums.json` under the output directory.

To reproduce the experimental baseline from the approved synthetic source:

```powershell
python -m ml_engine.training.train `
  --config ml_engine/models/baseline/configs/baseline_v1.json `
  --output ml_engine/experiments `
  --registry ml_engine/models/registry.json
```

This writes a timestamped run with all 15 models, the validation selection and
lock, and one held-out test evaluation. Generated `ml_engine/experiments/` data
and the local `ml_engine/models/registry.json` are gitignored. Add `--no-test`
to stop after selection and calibration.

## Data boundary

Only the project-authored synthetic dataset is approved for use. Public
benchmarks are registered as **metadata only**; no external files are present
or downloaded by this repository. The pipeline must not ingest private
conversations, credentials, confidential organizational information, or
actionable attack examples. See [public datasets](docs/public_datasets.md) for
the actual availability and licence caveats.

## Documentation

- [Baseline models and measured results](docs/baseline_models.md)
- [Inference service and approved-model registry](docs/inference_service.md)
- [Preprocessing design](docs/preprocessing.md)
- [Dataset schema](docs/dataset_schema.md)
- [Dataset statistics](docs/dataset_statistics.md)
- [Reproducibility](docs/reproducibility.md)
- [Public dataset availability and licensing](docs/public_datasets.md)
- [Qwen schema handoff](docs/qwen_schema_handoff.md)
- [Documentation index](docs/README.md)

The versioned schema artifact is
[`training/dataset_schema_v1.json`](training/dataset_schema_v1.json). The
canonical experiment configuration is
[`models/baseline/configs/baseline_v1.json`](models/baseline/configs/baseline_v1.json).

## Tests and environment notes

The repository-root `pytest.ini` currently lists only `backend/tests` and
`security/tests`, so ML tests must be invoked with the explicit path above.
This package targets Python 3.12; the current environment is Python 3.11.9.
The baseline tests are part of `ml_engine/tests`. No pyright or mypy
verification, Docker image build, or shared CI integration has been performed
for this phase.


## Final review

Proposed v0.3.0 is blocked. See ../docs/agent_handoffs/PHASE_3_COMPLETION_REPORT.md.
