# Dataset ingestion and preprocessing

Status: Phase 3 prototype. The pipeline prepares data for the experimental
baseline models and later defensive model work; the pipeline itself does not
train, calibrate, promote, authorize or serve a model.

## Scope

The pipeline turns an approved, bounded source into three isolated datasets
(`train`, `validation`, `test`) with a content-addressed manifest and a quality
report. It is deterministic for a fixed source, configuration and seed.

Data that must not enter this pipeline:

- private or real user conversations, prompts or chat logs;
- credentials, tokens, keys or authentication material;
- confidential organizational records or source documents;
- generated actionable attack instructions or exploit payloads;
- external benchmark files that have not passed licence and content review.

Only the project-authored synthetic dataset is currently approved. Public
benchmarks are metadata-only registrations; see
[public_datasets.md](public_datasets.md).

## Capability map

| Requested capability | Implementation |
|---|---|
| Ingestion interfaces | `training/sources.py` (`DatasetSource`, in-memory, JSONL, CSV) |
| Public dataset metadata registration | `training/catalog.py` |
| Provenance tracking | `schema.py` (`Provenance`, `SourceMetadata`); enforced by the pipeline |
| Licence validation | `catalog.py` (`LicensePolicy`, `PublicDatasetRegistry`) |
| Schema validation | `schema.py` (Pydantic v2) and `training/dataset_schema_v1.json` |
| Missing-value handling | `PreprocessingConfig` policies and `preprocessing.py` |
| Duplicate removal | `preprocessing.py` (normalized-text exact duplicates) |
| Label normalization | `normalization.py` |
| Text normalization | `normalization.py` |
| Feature extraction | `tokenization.py` (`FeatureExtractor`) |
| Tokenization | `tokenization.py` |
| Class-imbalance analysis | `quality.py` (`analyze_class_balance`) |
| Stratified splitting | `splitting.py` (`stratified_split`) |
| Group-aware and temporal splitting | `splitting.py` (`group_stratified_split`, `temporal_split`, `group_temporal_split`) |
| Leakage prevention | `splitting.py` (`check_leakage`, `LeakageReport.assert_clean`) |
| Reproducible random seeds | `schema.py` (`stable_seed`) and seeded splitters |
| Dataset versioning | `versioning.py` (manifest, content hash, split fingerprints, checksums) |
| Dataset quality reporting | `quality.py` (`QualityReport`, JSON and Markdown) |

## Data flow

```text
DatasetSource
  -> source metadata and licence gate
  -> field/missing-value policy
  -> label normalization
  -> sensitive-value redaction
  -> text normalization and truncation
  -> metadata sanitization
  -> DatasetRecord validation
  -> exact duplicate removal
  -> split (stratified / group / temporal)
  -> leakage check
  -> tokenization and feature extraction
  -> quality report
  -> manifest and optional checksummed bundle
```

The pipeline is in-process and keeps records in memory. It does not persist to
PostgreSQL, Redis or object storage; bundle export is the only durable output.

## Ingestion interfaces

`DatasetSource` is a read-only protocol with two members:

- `metadata: SourceMetadata` — source identity, provenance and licence;
- `iter_records() -> Iterator[Mapping[str, Any]]` — JSON-compatible raw rows.

Adapters:

| Adapter | Use |
|---|---|
| `InMemoryDatasetSource` | Tests, fixtures and already-approved rows. |
| `JsonlDatasetSource` | One UTF-8 JSON object per line; blank lines are ignored. |
| `CsvDatasetSource` | Local CSV with an explicit canonical-to-column `field_map`. |
| `SyntheticSecurityEventSource` | Bundled deterministic synthetic dataset. |

No adapter downloads a URL, follows a remote reference, parses an archive or
mutates the source file. A caller that imports an approved external benchmark
must obtain the file through its own controlled process and construct explicit
provenance and licence metadata.

The raw record may omit `source_id`; the pipeline always injects the verified
`SourceMetadata.source_id` and ignores a caller-supplied value. This prevents a
record from spoofing provenance.

## Provenance and licence gate

`SourceMetadata` requires a `Provenance` with:

- `source_type`: `synthetic`, `public_benchmark`, `abstract_event_metadata` or
  `internal_redacted`;
- `source_name` and optional URI/version/creator/collection time;
- a `LicenseInfo` with an SPDX-style identifier (or `LicenseRef-*`), optional
  URI, redistribution/commercial/attribution/share-alike flags and notes;
- optional parent dataset reference and transformation list.

The pipeline calls `LicensePolicy.validate_or_raise` before reading records.
The default policy:

- allows `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `CC0-1.0`,
  `CC-BY-4.0` and the local synthetic `LicenseRef`;
- rejects unlisted licences unless `allow_unlisted=True`;
- rejects commercial purpose when `commercial_use_allowed=False`;
- rejects redistribution when `redistribution_allowed=False`;
- records attribution and share-alike obligations;
- records a missing licence URI as an open obligation.

The pipeline validates the licence supplied in `SourceMetadata`. It does **not**
look up the public catalog automatically. A caller importing a registered
public benchmark must also enforce `PublicDatasetRegistry.require_usable`,
which checks the entry's `approval_status`, allowed purposes and licence
decision. Keeping these gates separate prevents a licence declaration from
being mistaken for dataset approval.

This is a local policy check, not legal advice or legal clearance.

## Canonical record and schema validation

A `DatasetRecord` contains:

| Field | Requirement |
|---|---|
| `record_id` | Stable ID, 1–128 characters, pattern `^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$`. |
| `text` | Normalized event description, 1–20,000 characters. |
| `label` | One of the closed defensive categories. |
| `group_id` | Group/session boundary, 1–128 characters. |
| `source_id` | Verified source slug; injected by the pipeline. |
| `event_time` | Optional UTC ISO-8601 timestamp. |
| `metadata` | Up to 32 scalar string entries; keys ≤64 and values ≤512 characters. |

The closed taxonomy is `BENIGN`, `SUSPICIOUS_INPUT`, `POLICY_VIOLATION`,
`PRIVACY_RISK`, `BEHAVIORAL_ANOMALY` and `UNKNOWN`. `UNKNOWN` is the honest
outcome when evidence is insufficient; it is not a synonym for benign.

Pydantic validates every canonical record. The published artifact
[`training/dataset_schema_v1.json`](../training/dataset_schema_v1.json) is the
versioned interchange schema for the same record. It adds explicit metadata
limits that the Pydantic custom validator also enforces. See
[dataset_schema.md](dataset_schema.md).

After splitting, a `ProcessedRecord` adds `split`, `content_hash`,
`token_count`, `features`, `redactions` and `truncated`. These processing
fields are not part of the canonical ingestion record.

## Missing-value and invalid-field policies

Every policy is explicit; the pipeline never silently imputes text or labels.
Drops are counted under `dropped_by_reason`, and missing fields are counted
under `missing_values`.

| Setting | Values | Default | Behavior |
|---|---|---|---|
| `missing_text` | `drop`, `error` | `drop` | Drop the row or fail the run. |
| `missing_label` | `unknown`, `error`, `drop` | `unknown` | Assign `UNKNOWN`, fail, or drop. |
| `missing_group` | `default`, `error`, `drop` | `default` | Use `default_group`, fail, or drop. |
| `missing_time` | `null`, `error`, `drop` | `null` | Leave empty, fail, or drop. |
| `missing_record_id` | `generate`, `error` | `generate` | Generate a deterministic source-prefixed hash ID or fail. |
| `invalid_label` | `error`, `unknown`, `drop` | `error` | Fail, map to `UNKNOWN`, or drop. |
| `unknown_fields` | `ignore`, `error` | `ignore` | Count and ignore, or fail the row. |
| `long_text` | `truncate`, `error` | `truncate` | Truncate at `max_text_chars` or fail. |

Rows with non-string text, non-mapping metadata, invalid timestamps or other
schema violations are dropped as schema errors and contribute bounded warning
text. The run fails if fewer than `min_records` usable records remain.

## Duplicate removal

Deduplication is exact on the normalized text after redaction:

- the first record encountered is kept;
- later duplicate text records are removed and counted;
- if the duplicate had a different label, the conflict is counted and a
  warning records both labels, with the first label retained.

This is not semantic deduplication. Paraphrases, translated variants and
near-duplicates are not removed and must be addressed by source governance or a
future, separately reviewed component.

## Text normalization and redaction

Normalization applies, in order:

1. Unicode NFKC normalization;
2. control-character removal;
3. CRLF/CR/LF and tab conversion to spaces;
4. whitespace collapse and trimming;
5. case folding for the retained training text;
6. optional truncation at a word boundary, with a `truncated` flag.

Redaction replaces common high-risk patterns before retention:

- JWT-like tokens;
- bearer tokens;
- API-key-like values;
- `api_key`, `access_token`, `client_secret`, `password`-style assignments;
- email addresses;
- IPv4 addresses;
- phone-like numbers.

Replacements use typed markers such as `[REDACTED_EMAIL]`; counts are retained
without the original value. Metadata keys that look like secrets, prompts or
conversations (`password`, `token`, `api_key`, `prompt`, `conversation`, etc.)
are dropped. Sensitive-looking metadata values are redacted.

These are bounded best-effort controls, not a data-protection guarantee. Real
user content remains out of scope even when redaction is enabled.

## Tokenization and feature extraction

`tokenize()` uses a bounded lexical regex over lowercase alphanumerics and
common separators. It is not a provider-specific subword tokenizer. A future
model adapter may replace it without changing the canonical record schema.

`FeatureExtractor` produces:

- `hashed`: a deterministic feature-hash vector over unigrams and bigrams,
  with a fixed project salt, configurable dimensions (default 256), and L2
  normalization;
- `dense`: interpretable counts and ratios including character count, token
  count, unique-token ratio, average token length, alphabetic/digit/
  punctuation ratios, URL count, redaction-marker count, metadata count and
  keyword-group frequencies.

No vocabulary or corpus statistics are fit at extraction time. Every split
therefore sees the same feature space, avoiding train-on-test feature-fitting
leakage. The features are suitable for pipeline tests and future model
experiments, not for calibrated detection claims.

## Splitting

The default configuration is 70% train, 15% validation, 15% test, seed 42 and
`group_stratified`. Integer allocation uses largest remainder; when at least
three units exist, each split receives at least one unit. Two records are
allocated as one train and one test, leaving validation empty.

| Strategy | Behavior | Requirements and caveats |
|---|---|---|
| `stratified` | Shuffle within each label and allocate each class across all splits. | Groups may cross splits; use `allow_group_overlap=True` only when that is intentional. |
| `group_stratified` | Assign whole groups, stratified by each group's majority label. | Class balance is approximate if a group spans labels. Default strategy. |
| `temporal` | Sort records chronologically and cut at strict time boundaries. | Requires `event_time`; equal timestamps move into the earlier split. |
| `group_temporal` | Sort whole groups by earliest event and cut only where the prefix ends before the suffix begins. | Requires `event_time`; never splits a group; not class-stratified; fails if no strict boundary exists. |

For `group_temporal`, a cut is valid only when the maximum event time in the
prefix is strictly earlier than the minimum event time in the suffix. The
splitter chooses valid cuts nearest the ratio targets and records a warning
when a group window forces a boundary away from those targets. If overlapping
group windows leave no valid cut, the run fails with an actionable error
instead of silently producing temporal leakage.

The synthetic dataset's group time windows are disjoint by construction, so
both group-aware strategies are demonstrable. The default `group_stratified`
run produces 48/12/12; `group_temporal` produces 50/12/10 and misses `BENIGN`
in the test split because it is intentionally not class-stratified.
See [dataset_statistics.md](dataset_statistics.md).

## Leakage prevention

`check_leakage` runs before feature extraction and checks:

- the same `record_id` in more than one split;
- the same `record_id` more than once inside one split;
- identical normalized content across splits (SHA-256 text digest);
- the same `group_id` across splits;
- temporal overlap where `max(earlier) >= min(later)`;
- missing timestamps when a temporal strategy is requested.

`enforce_leakage_free=True` is the default and raises `LeakageError` on any
violation. `allow_group_overlap` and `allow_temporal_overlap` are explicit
escape hatches; they suppress the corresponding violation but leave a warning
in the report. They do not make the split suitable for evaluation by default.

## Class-imbalance analysis

For the overall dataset and each split, the quality report records:

- counts and proportions for every taxonomy category;
- majority and minority labels;
- majority/minority ratio;
- inverse-frequency class weights for present classes;
- missing categories;
- warnings when a category has fewer than two records or the ratio exceeds
  5.0.

The bundled synthetic dataset is balanced by construction (imbalance ratio
1.00), which is useful for pipeline testing but not representative of real
security-event prevalence.

## Quality report

`QualityReport` records input/accepted/dropped counts, drop reasons, duplicate
and label-conflict counts, redactions, truncations, ignored unknown fields,
missing-value counts, text-length statistics (minimum, maximum, mean, median,
p95), label distribution, class balance, split statistics, leakage findings,
warnings, config/content hashes and limitations.

Markdown output contains aggregate statistics and warnings but never raw record
text. JSON output includes the same report in machine-readable form. The
bundle writer also emits both reports next to the split files.

## Versioning and bundle export

A `DatasetManifest` records dataset identity, semantic version, schema and
taxonomy versions, creation time, record/split counts, label distribution,
per-split fingerprints, content hash, provenance, pipeline metadata and the
minimized research reference.

- `config_hash` covers the effective `PreprocessingConfig` (excluding
  human-readable limitations).
- `content_hash` covers schema/taxonomy versions, seed, config hash and every
  normalized record fingerprint.
- `split_fingerprint` covers the ordered record fingerprints in one split.
- `manifest_digest` is a stable digest excluding wall-clock creation fields, so
  repeated runs with the same input/config/seed compare equal.
- `checksums.json` covers every exported file except itself.
- `verify_bundle` rechecks checksums and split line counts against the
  manifest.

Bundle layout:

```text
manifest.json
quality_report.json
quality_report.md
train.jsonl
validation.jsonl
test.jsonl
checksums.json
```

Text export requires a licence with `redistribution_allowed=True`; callers
that only need metadata/features can export with `include_text=False`. The
`redistribute` configuration field also participates in the config hash, so
enabling text export changes the manifest hashes even though the record
statistics are unchanged.

Dataset versions are semantic. A content change requires at least a patch
version bump; schema, taxonomy or compatibility changes require an explicit
coordination and versioning decision. `bump_version` is provided for callers;
it does not publish or approve a version.

## Stable error types

| Error | Meaning |
|---|---|
| `DatasetSchemaError` | A raw record cannot be represented by the canonical schema. |
| `IngestionError` | A local source is missing or malformed. |
| `LicenseViolation` | Licence policy or dataset approval blocks the requested use. |
| `LeakageError` | A split violates identifier, content, group or temporal isolation. |
| `ManifestError` | A manifest or bundle is missing or inconsistent. |
| `PreparationError` | A record could not be prepared under the configured policy. |

## Limitations

- The pipeline is in-process and in-memory; there is no durable dataset store,
  catalog service, backend route or authentication integration.
- Only the synthetic dataset is available for actual ingestion. External
  benchmark entries are metadata only and their licence declarations are
  unverified upstream metadata.
- The synthetic templates are short, balanced and abstract. They do not
  represent real prevalence, language diversity, adversarial sophistication or
  production traffic.
- Feature hashing and lexical tokenization are deterministic scaffolding, not a
  trained or calibrated detector.
- Redaction and metadata sanitization are bounded best-effort controls, not a
  privacy compliance mechanism.
- The current development environment is Python 3.11.9, while the project
  targets Python 3.12. No pyright/mypy, Docker build or shared CI run has been
  performed for this phase.
