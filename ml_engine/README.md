# SentinelAI X ML engine

This package owns defensive ML inference, behaviour and graph intelligence,
adaptive detection, explanations, and the training data boundary. Phase 3
implements the dataset ingestion and preprocessing pipeline under
`ml_engine/training/`; it does **not** train, promote, authorize, or serve a
model. The other `ml_engine/` directories remain scaffolds for later phases.

## Phase 3 status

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
- unit tests and reproducibility documentation.

Not implemented or claimed:

- model training, calibration, evaluation, promotion or production inference;
  `training/train.py`, `training/evaluate.py` and
  `training/hyperparameter_tuning.py` remain empty scaffolds;
- downloading, bundling or approving any external benchmark dataset;
- durable dataset storage, catalog service or backend integration;
- legal clearance of any public benchmark licence;
- production authorization or a Phase 3 completion gate.

## Quick start

From the repository root with a Python 3.12 environment (the current
development run used Python 3.11.9):

```powershell
python -m pip install -r ml_engine/requirements-dev.txt
python -m pytest ml_engine/tests -q
python -m ruff check ml_engine
python -m ml_engine.training.preprocessing --source synthetic --output ml_engine/artifacts/synthetic-v1 --include-text
```

The CLI writes `manifest.json`, `quality_report.json`, `quality_report.md`,
`train.jsonl`, `validation.jsonl`, `test.jsonl` and `checksums.json` under the
output directory.

## Data boundary

Only the project-authored synthetic dataset is approved for use. Public
benchmarks are registered as **metadata only**; no external files are present
or downloaded by this repository. The pipeline must not ingest private
conversations, credentials, confidential organizational information, or
actionable attack examples. See [public datasets](docs/public_datasets.md) for
the actual availability and licence caveats.

## Documentation

- [Preprocessing design](docs/preprocessing.md)
- [Dataset schema](docs/dataset_schema.md)
- [Dataset statistics](docs/dataset_statistics.md)
- [Reproducibility](docs/reproducibility.md)
- [Public dataset availability and licensing](docs/public_datasets.md)
- [Qwen schema handoff](docs/qwen_schema_handoff.md)
- [Documentation index](docs/README.md)

The versioned schema artifact is
[`training/dataset_schema_v1.json`](training/dataset_schema_v1.json).

## Tests and environment notes

The repository-root `pytest.ini` currently lists only `backend/tests` and
`security/tests`, so ML tests must be invoked with the explicit path above.
This package targets Python 3.12; the current environment is Python 3.11.9.
No pyright or mypy verification, Docker image build, or shared CI integration
has been performed for this phase.
