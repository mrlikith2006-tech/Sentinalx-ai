# Reproducibility instructions

The preprocessing pipeline and baseline experiment are deterministic for a
fixed source, configuration and seed. This document records the commands and
assumptions used for the Phase 3 prototype and the experimental baseline; it is
not a production deployment procedure.

## Environment

- Project target: Python 3.12.
- Current development runtime: Python 3.11.9.
- Preprocessing runtime dependency: Pydantic 2.7+ (`pydantic 2.12.5` was used
  for the reference run).
- Baseline runtime dependencies: NumPy `1.26.4`, SciPy `1.15.3`,
  scikit-learn `1.9.1` and skops `0.12.0` were used for the reference run.
  Project ranges are declared in `ml_engine/requirements.txt`.
- Test/development dependencies: pytest, ruff and jsonschema.
- The preprocessing pipeline uses Pydantic and the Python standard library.
  Baseline training, calibration and evaluation additionally use NumPy, SciPy,
  scikit-learn and skops. No GPU, database or external service is used.

From the repository root:

```powershell
python -m pip install -r ml_engine/requirements-dev.txt
```

## Run the tests and checks

```powershell
python -m pytest ml_engine/tests -q
python -m ruff check ml_engine
python -m compileall -q ml_engine
```

The repository-root `pytest.ini` currently lists only `backend/tests` and
`security/tests`. Running plain `pytest` from the root will not discover the ML
tests until the shared configuration is changed by its owner. Use the explicit
`ml_engine/tests` path above. The baseline reference verification executed 108
tests in this suite.

## Run the default synthetic pipeline

```powershell
python -m ml_engine.training.preprocessing `
  --source synthetic `
  --output ml_engine/artifacts/synthetic-v1 `
  --include-text
```

The CLI prints a JSON summary with the output directory, content hash, record
count, split counts, leakage status, duplicate count, redaction count and the
quality-report path. The output contains:

- `manifest.json`
- `quality_report.json`
- `quality_report.md`
- `train.jsonl`, `validation.jsonl`, `test.jsonl`
- `checksums.json`

Omit `--include-text` to export metadata and features without raw normalized
text. For the synthetic licence, text export is permitted; for a
licence-restricted source, the bundle writer refuses text export unless the
licence permits redistribution.

## Verify a bundle

```powershell
python -c "from ml_engine.training.versioning import verify_bundle; r = verify_bundle('ml_engine/artifacts/synthetic-v1'); print(r['ok'], r['split_counts'])"
```

Expected default result:

```text
True {'train': 48, 'validation': 12, 'test': 12}
```

`verify_bundle` checks every file listed in `checksums.json` and compares split
line counts with the manifest. It does not re-run the pipeline, validate model
quality or prove that the source was lawful to use.

## Run the experimental baseline

The baseline experiment uses the approved synthetic dataset only. It fits
TF-IDF vocabularies and numeric scalers on the training split, selects
hyperparameters with group-aware cross-validation on the training split, fits
temperature scaling on the validation split, writes a selection lock, then
evaluates the frozen artifacts on the held-out test split once.

Full run:

```powershell
python -m ml_engine.training.train `
  --config ml_engine/models/baseline/configs/baseline_v1.json `
  --output ml_engine/experiments `
  --registry ml_engine/models/registry.json
```

To write validation results and the selection lock without evaluating test
data:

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

Generated `ml_engine/experiments/` outputs and the local
`ml_engine/models/registry.json` are gitignored. The committed measured
snapshot is under
[`docs/reports/baseline_v1/`](reports/baseline_v1/README.md).

## Determinism rules

- `stable_seed(seed, operation, ...)` derives operation-specific seeds with
  BLAKE2b; the pipeline never relies on global `random` state.
- Class and group shuffles use the configured seed plus a fixed operation
  label, so the same input/config/seed produces the same membership.
- Records are sorted by stable identifiers before output and fingerprinting.
- Feature hashing uses a fixed project salt and no corpus fit, so no split can
  influence another split's feature space.
- `content_hash` covers schema/taxonomy versions, seed, config hash and every
  normalized record fingerprint, including event time and metadata.
- `manifest_digest` excludes wall-clock creation fields so two runs with the
  same data and configuration compare equal.
- `generated_at`/`created_at` are evidence timestamps, not part of the stable
  data identity.
- Baseline features are fit on the training split only; validation labels are
  used only for temperature calibration, and test labels are read only after
  `selection.json` and `selection.lock` are written.
- Baseline group-aware CV folds and candidate ordering are deterministic for
  the fixed seed and configuration.
- Model selection uses validation macro-F1, then validation log loss, then
  model identifier. That order is part of the frozen protocol.
- Measured classification metrics should reproduce in the same environment.
  Latency and memory values are host-dependent and descriptive.
- Artifact hashes cover the manifest payload and file checksums, including
  creation timestamps. A rerun normally produces different artifact hashes even
  when the metrics reproduce; the hash proves local integrity, not cross-run
  identity or publisher authenticity.

Changing any of the following changes the split membership and/or hashes:

- source records or their order-independent content;
- seed;
- split ratios or strategy;
- missing-value, deduplication, redaction, truncation or feature settings;
- schema or taxonomy version;
- text-export/redistribution policy (because it is part of the config hash).

## Reference statistics

See [dataset_statistics.md](dataset_statistics.md) for the measured default and
group-temporal results, including content hashes. Quick checks for the default
run:

```python
result.manifest.record_count == 72
result.manifest.split_counts == {"train": 48, "validation": 12, "test": 12}
result.leakage.clean is True
result.quality.label_distribution == {
    "BENIGN": 12,
    "SUSPICIOUS_INPUT": 12,
    "POLICY_VIOLATION": 12,
    "PRIVACY_RISK": 12,
    "BEHAVIORAL_ANOMALY": 12,
    "UNKNOWN": 12,
}
```

`group_temporal` is also reproducible, but it is not class-stratified. On the
default synthetic source it produces 50/12/10 and omits `BENIGN` from the test
split; the quality report records a warning.

## Local JSONL ingestion

A caller supplies a local file and explicit provenance/licence values:

```powershell
python -m ml_engine.training.preprocessing `
  --source jsonl `
  --input C:\approved\events.jsonl `
  --license-id MIT `
  --license-uri https://opensource.org/license/mit `
  --source-name approved-local-events `
  --source-id approved-local-events `
  --source-type abstract_event_metadata `
  --redistribution-allowed `
  --commercial-use-allowed `
  --output C:\approved\ml-bundle
```

The pipeline does not download the file. The caller is responsible for the
source's provenance, content controls and licence. A public benchmark must also
pass `PublicDatasetRegistry.require_usable`; do not treat `--license-id MIT` as
approval to ingest arbitrary data.

## Phase 3 comparative research evaluation

The comparative evaluation harness is implemented in
`ml_engine/research_evaluation/`. It runs the ten configured studies against
synthetic data and the explicitly identified frozen artifacts, then writes
per-seed records, aggregate tables, statistical comparisons, findings,
limitations, charts and a hash manifest under
`ml_engine/docs/reports/research_eval_v1/`.

From the repository root, set the workspace on `PYTHONPATH` and run:

```powershell
$env:PYTHONPATH="D:\SentinelAI-X"
python -m ml_engine.research_evaluation
```

Use `--resume` to reuse completed per-seed records after an interrupted run,
`--report-only` to regenerate derived reports, `--experiments 1,7` to select
studies, or `--seeds 101,102` for a reduced smoke run. A smoke run is not
comparable to the configured full protocol. See the generated `protocol.md` for
seeds, reduced configurations, metrics and statistical procedures. The frozen
transformer and hybrid comparisons are single-artifact evidence; they are not
repeated training trials. All results are synthetic and advisory.

## Version changes

`bump_version("1.0.0")` returns `1.0.1`; use `part="minor"` or `part="major"`
for larger changes. A content change must not reuse an existing dataset
version. Schema/taxonomy changes require coordination with affected consumers
before publication. See [dataset_schema.md](dataset_schema.md).

## Known limitations of this verification

- No Python 3.12 execution was performed; the current runtime is Python 3.11.9.
- No pyright or mypy type-checking run was performed.
- No Docker image was built; the `ml_engine/Dockerfile` is a training-only
  packaging aid and remains unverified in this environment.
- No shared CI job includes the ML tests; the root test configuration is owned
  elsewhere and was not modified.
- No external benchmark dataset was downloaded or evaluated, and no licence was
  legally reviewed.
- Baseline training, calibration and evaluation were performed only on the
  approved synthetic dataset. No model was promoted, served, authorized or
  reviewed for production use.
- The baseline test split has 12 synthetic records, two per class. Its measured
  metrics are descriptive and do not establish real-world performance.
- Baseline latency and memory were measured in-process with `tracemalloc` on
  this host; they are not production service benchmarks.
- Artifact hashes prove local file integrity, not publisher authenticity. The
  artifacts are not digitally signed.
- No git remote is configured in this workspace, so no push or merge was
  performed.
