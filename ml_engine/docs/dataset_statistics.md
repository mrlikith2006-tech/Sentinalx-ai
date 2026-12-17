# Synthetic dataset statistics

Measured on 2026-12-01 with Python 3.11.9, Pydantic 2.12.5 and the default
synthetic source. These are actual pipeline outputs, not projected numbers.
The only dataset available for ingestion is the project-authored synthetic
dataset; no external benchmark file was downloaded or evaluated.

## Dataset composition

| Metric | Value |
|---|---:|
| Records | 72 |
| Groups | 36 |
| Records per group | 2 |
| Categories | 6 |
| Records per category | 12 |
| Duplicate normalized texts | 0 |
| Records with redactions | 0 |
| Truncated records | 0 |
| Missing values | 0 |

The six categories are `BENIGN`, `SUSPICIOUS_INPUT`, `POLICY_VIOLATION`,
`PRIVACY_RISK`, `BEHAVIORAL_ANOMALY` and `UNKNOWN`. Each has exactly 12
records, so the overall majority/minority ratio is 1.00.

## Text lengths

| Metric | Characters |
|---|---:|
| Minimum | 46 |
| Maximum | 120 |
| Mean | 76.0 |
| Median | 75.5 |
| p95 | 94 |

These are short, abstract event descriptions. They are not representative of
real prompt, document or conversation length distributions.

## Default split: `group_stratified`

Default configuration: seed 42, 70/15/15 ratios, `group_stratified`,
deduplication enabled, redaction enabled, 256 hash dimensions, 256-token limit.

| Split | Records | Groups | Mean text length | Earliest event (UTC) | Latest event (UTC) |
|---|---:|---:|---:|---|---|
| train | 48 | 24 | 76.4 | 2025-01-01T00:00:00Z | 2025-01-26T11:00:00Z |
| validation | 12 | 6 | 76.2 | 2025-01-01T10:00:00Z | 2025-01-26T07:00:00Z |
| test | 12 | 6 | 74.2 | 2025-01-06T00:00:00Z | 2025-01-26T03:00:00Z |

Class distribution is balanced in every split:

| Category | Train | Validation | Test |
|---|---:|---:|---:|
| BENIGN | 8 | 2 | 2 |
| SUSPICIOUS_INPUT | 8 | 2 | 2 |
| POLICY_VIOLATION | 8 | 2 | 2 |
| PRIVACY_RISK | 8 | 2 | 2 |
| BEHAVIORAL_ANOMALY | 8 | 2 | 2 |
| UNKNOWN | 8 | 2 | 2 |

Leakage report: clean. No identifier, content, group or temporal violations.
Quality warnings: none. Preprocessing counters: 72 input, 72 accepted, 0
dropped, 0 duplicates removed, 0 label conflicts.

Reference hashes for the default run **without** text export
(`redistribute=False`):

- config hash: `sha256:c0b94bf9ebe99f302c55db70dd0ec0047aa15a01bb42df9a420519bb4a8bb7b0`
- content hash: `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`

Enabling `--include-text` changes `redistribute` in the configuration and
therefore changes the config and content hashes; record statistics and split
membership remain the same for a fixed seed.

## Alternative split: `group_temporal`

`group_temporal` is intentionally not class-stratified. It demonstrates that
whole groups can be isolated with strict chronological boundaries when group
time windows are disjoint.

| Split | Records | Groups | Mean text length | Earliest event (UTC) | Latest event (UTC) |
|---|---:|---:|---:|---|---|
| train | 50 | 25 | 73.9 | 2025-01-01T00:00:00Z | 2025-01-21T01:00:00Z |
| validation | 12 | 6 | 79.2 | 2025-01-21T02:00:00Z | 2025-01-26T01:00:00Z |
| test | 10 | 5 | 82.7 | 2025-01-26T02:00:00Z | 2025-01-26T11:00:00Z |

| Category | Train | Validation | Test |
|---|---:|---:|---:|
| BENIGN | 10 | 2 | 0 |
| SUSPICIOUS_INPUT | 8 | 2 | 2 |
| POLICY_VIOLATION | 8 | 2 | 2 |
| PRIVACY_RISK | 8 | 2 | 2 |
| BEHAVIORAL_ANOMALY | 8 | 2 | 2 |
| UNKNOWN | 8 | 2 | 2 |

The test split has no `BENIGN` record because time order, not class balance,
controls the allocation. The report records this as a warning:
`test: missing categories: BENIGN`. This split is useful for temporal isolation
tests, not for claiming balanced evaluation coverage.

Reference hashes for the group-temporal run without text export:

- config hash: `sha256:66c3631d859e2ef526fb40608a954382a1dc6b7a9397205efa96e62a815014c2`
- content hash: `sha256:06293f7c4793bd345a666eb2162c38727718ef7e034b4599fbcdb3ea6625f9b5`

## Bundle verification

The default bundle was exported with text and verified with
`verify_bundle()`: `ok=True`, no missing files, no checksum mismatches, and
split line counts matching the manifest. Bundle checksums are generated at
runtime and are therefore not repeated here.

## What these numbers do not show

- Real security-event prevalence or class imbalance.
- Performance of a detector, classifier or risk score.
- Generalization to real prompts, conversations, documents or tenants.
- Legal clearance or availability of any public benchmark.
- Production readiness, model approval or authorization.

Regenerate the statistics with the commands in
[reproducibility.md](reproducibility.md).


## Phase 3 final review disposition

Final review: only the 72-record synthetic corpus supports the text comparison evidence. External datasets remain metadata-only or prohibited. See public_datasets.md. Behavioral and graph research cohorts are separate synthetic generators; do not pool their metrics with text classification.
