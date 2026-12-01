# Baseline v1 measured evidence

This directory is a compact snapshot of the measured reference run for the
experimental baseline models. It is evidence for the report in
[`../../baseline_models.md`](../../baseline_models.md), not a production
validation package.

- Run: `baseline-v1-20261201T031226Z-27ad1293`
- Config hash:
  `sha256:27ad12936a5275bc891872e651efdade29cc70cc3651ed4a0b170a8d78468e97`
- Dataset: `synthetic-security-events` v1.0.0
- Dataset content hash:
  `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Selection lock:
  `sha256:aa18d92b688efa18cfc1fde906a4b5b7163b48a12064d98be68c6135e07abee7`
- Validation-selected model: `svm-tfidf`
- Selected validation macro-F1: `0.5667`
- Selected held-out test macro-F1: `0.3730`
- Selected artifact hash:
  `sha256:3becda1fa3a207b9857a5a954c22ad351d9f12cc8caf71509775d2f5bf040410`
- Environment: Python 3.11.9, NumPy 1.26.4, SciPy 1.15.3, scikit-learn 1.9.1,
  skops 0.12.0, Pydantic 2.12.5
- Source commit at run time:
  `3dd99f689074da2fee420b757f02d4b23935f046` with uncommitted baseline
  changes; the final source commit is later.

| File | Contents |
|---|---|
| `experiment_report.md` | Protocol, data boundary, validation leaderboard, calibration details and limitations. |
| `leaderboard.md` | Validation-only ranking used for selection. |
| `test_report.md` | Descriptive held-out test comparison for all 15 frozen models. |
| `selection.json` | Frozen validation ranking, tie-break rule and selected model. |
| `selection.lock` | SHA-256 checksum of `selection.json`, written before test evaluation. |
| `run.json` | Machine-readable run metadata, per-model metrics, latency and memory. |

The full model artifacts and the local registry are generated outputs and are
not committed. Artifact hashes include creation timestamps, so a later rerun is
expected to produce different artifact hashes even when the measured metrics
reproduce. The snapshot marks `selection.json` as `-text` so Git preserves the
exact bytes covered by `selection.lock`.

The test split contains 12 synthetic records, two per class. These results do
not establish real-world detection performance, and no test result was used to
select, tune or calibrate a model.
