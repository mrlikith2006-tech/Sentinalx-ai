# Transformer v1 measured evidence

This directory is a compact snapshot of the measured transformer experiment. It is evidence for [`../../transformer_models.md`](../../transformer_models.md), not a production validation package.

- Run: `transformer-v1-20261201T152139Z-aaafd37b`
- Config hash: `sha256:aaafd37bd9f4578985c6780e8ca5bd2cfa03997f175bf11715d4e773793b0418`
- Dataset: `synthetic-security-events` v1.0.0
- Dataset content hash: `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Validation-selected model: `modernbert-base`
- Selected validation macro-F1: 0.9111
- Selected held-out test macro-F1: 0.2444
- Selected artifact hash: `sha256:92b34d06f549cae12c503aef0031289c8587fb51a308d5b40b26c40e0c5c1908`
- Environment: Python 3.11.9, torch 2.15.0+cpu, transformers 5.24.1
- Source commit at run time: `5af657e49d694ae289efc9eb6d007a2a2a65cf96` (dirty: true)

| File | Contents |
|---|---|
| `experiment_report.md` | Protocol, data boundary, validation leaderboard, calibration, compute and limitations. |
| `leaderboard.md` | Validation-only ranking used for selection. |
| `test_report.md` | Descriptive held-out test comparison. |
| `selection.json` | Frozen validation ranking and selected model. |
| `selection.lock` | SHA-256 checksum of `selection.json`, written before test evaluation. |
| `run.json` | Machine-readable run metadata, per-model metrics and compute cost. |

The full checkpoints, HTTP cache and local registry are generated outputs and are not committed. Artifact hashes include creation timestamps, so a rerun is expected to produce different hashes even when measured metrics reproduce. `selection.json` is marked `-text` so Git preserves the exact bytes covered by the lock.

The test split contains 12 synthetic records, two per class. These results do not establish real-world detection performance. Transformer outputs are advisory only and never authorize a protected action.
