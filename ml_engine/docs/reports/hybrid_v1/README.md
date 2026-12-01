# Hybrid v1 measured evidence

This directory is a compact snapshot of the measured comparative evaluation of
the advisory hybrid detector. It is evidence for
[`../../hybrid_detector.md`](../../hybrid_detector.md), not a production
validation package. Every result is advisory and has
`authorization_effect="none"`.

- Run: `hybrid-v1-20261201T154500Z-measured`
- Config fingerprint:
  `sha256:9c395acbc05044680d3c16ce2bb46f53dc1cebce86f8f97560c53888a4e21f99`
- Dataset: `synthetic-security-events` v1.0.0
- Dataset content hash:
  `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Selection lock:
  `sha256:6a454bb89d2061611efe236477f5a10d28fcadc8c95b0a979e3e1a13d886f370`
- Validation-selected candidate: `single:transformer`
- Selected validation macro-F1: `0.9143` with UNKNOWN rate `0.2500`
- Selected held-out test macro-F1 (descriptive): `0.2614`
- Full hybrid validation macro-F1: `0.1769` with UNKNOWN rate `0.9167`
- Full hybrid test macro-F1 (descriptive): `0.0714` with UNKNOWN rate `1.0000`
- Transformer artifact: `modernbert-base` v0.1.1,
  `sha256:92b34d06f549cae12c503aef0031289c8587fb51a308d5b40b26c40e0c5c1908`
- Environment: Python 3.11.9, NumPy 2.4.6, Windows 10
- Source commit at run time: `5af657e49d694ae289efc9eb6d007a2a2a65cf96`
  (dirty: true)

| File | Contents |
|---|---|
| `report.md` | Protocol, measured comparison, leave-one-out ablations, findings and limitations. |
| `leaderboard.md` | Validation and descriptive test tables for every candidate. |
| `run.json` | Machine-readable metrics, comparisons, detector status and configuration. |
| `selection.json` | Frozen validation ranking and selected candidate. |
| `selection.lock` | SHA-256 checksum of `selection.json`. |
| `predictions.jsonl` | Per-record candidate predictions for both evaluated splits. |
| `config.json` | Exact ensemble configuration snapshot used by the run. |

The full hybrid abstained on almost every validation record because
confidence-weighted evidence coverage stayed below the pre-registered
`min_coverage` of `0.65`. This is a measured design limitation, not a tuned
result. The validation-selected candidate was the selective transformer
candidate, not the full hybrid. Test metrics are descriptive only and were not
used to select, tune or calibrate anything.

The traditional-ML signals are replayed from the frozen `svm-tfidf` baseline
experiment because live scikit-learn artifact loading is blocked on this host.
The verified-context detector was unavailable for every record because no
signed contextual metadata source exists for the synthetic corpus.

The test split contains 12 synthetic records. These results do not establish
real-world detection performance.
