# Reproducibility instructions

The pipeline is deterministic for a fixed source, configuration and seed. This
document records the commands and assumptions used for the Phase 3 prototype;
it is not a production deployment procedure.

## Environment

- Project target: Python 3.12.
- Current development runtime: Python 3.11.9.
- Runtime dependency: Pydantic 2.7+ (`pydantic 2.12.5` was used for the
  reference run).
- Test/development dependencies: pytest, ruff and jsonschema.
- No pandas, NumPy, scikit-learn, GPU, database or external service is used by
  the preprocessing pipeline.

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
`ml_engine/tests` path above.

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
- No model training, calibration, evaluation or promotion was performed.
- No git remote is configured in this workspace, so no push or merge was
  performed.
