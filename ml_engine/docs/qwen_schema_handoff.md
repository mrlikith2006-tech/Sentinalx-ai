# Qwen dataset schema handoff

Status: documentation and interface coordination only. No file under
`knowledge_security/` was modified. No runtime call, database migration, API
contract change or Qwen test was added.

## Why a separate reference exists

Qwen's future dataset-preparation and research-metadata work needs to identify
approved datasets and experiments without receiving raw records, prompts,
documents or tenant payloads. The ML pipeline therefore exposes two layers:

| Layer | Model | Audience | Contains raw text? |
|---|---|---|---|
| Canonical ingestion record | `DatasetRecord` | Approved ingestion and preprocessing adapters | Yes, normalized/redacted text |
| Minimized research reference | `DatasetReference` | Qwen research metadata and backend ingestion coordination | No |

The canonical record is versioned by
[`training/dataset_schema_v1.json`](../training/dataset_schema_v1.json). The
research reference is produced from `DatasetManifest.research_reference` and
serialized by `ml_engine.training.versioning.reference_json`.

## `DatasetReference` fields

| Field | Meaning |
|---|---|
| `dataset_id` | Stable dataset slug. |
| `version` | Semantic dataset version. |
| `content_hash` | SHA-256 over schema/taxonomy, seed, config hash and normalized record fingerprints. |
| `label_taxonomy` | Fixed value `security-category-v1`. |
| `record_count` | Number of records in the prepared dataset. |
| `license_id` | SPDX-style identifier or local `LicenseRef-*`. |
| `generated_at` | Manifest generation time in UTC. |

The model forbids extra fields (`extra="forbid"`). It contains no record IDs,
text, prompts, source documents, tenant identifiers or credentials.

Illustrative reference from the default synthetic run:

```json
{
  "dataset_id": "synthetic-security-events",
  "version": "1.0.0",
  "content_hash": "sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f",
  "label_taxonomy": "security-category-v1",
  "record_count": 72,
  "license_id": "LicenseRef-SentinelAI-Synthetic-1.0",
  "generated_at": "2026-12-01T00:00:00Z"
}
```

Read the actual values from a manifest; the hash above is tied to the reference
configuration and will change when the source, seed, configuration or export
policy changes.

## Coordination rules

- Qwen may use the reference to identify a prepared dataset or associate an
  experiment with a dataset version. It must not reconstruct text from the
  reference or treat the hash as a privacy control.
- Raw datasets and canonical records stay with the owning ingestion/training
  process. Qwen's research-metadata collection must not return them.
- Dataset approval is separate from schema compatibility. An approved schema
  does not approve a dataset; use the registry and licence gates described in
  [public_datasets.md](public_datasets.md).
- The six-category taxonomy and `security-category-v1` identifier are fixed for
  schema 1.0.0. A taxonomy change requires a new schema/taxonomy version and an
  explicit producer/consumer decision.
- Any organization or tenant association must be enforced by the backend/Qwen
  boundary using verified identity context. `DatasetReference` itself is not a
  tenant-scoped authorization object.
- Qwen-owned directories are out of scope for this phase. A mismatch should be
  reported with a synthetic reproducer rather than patched locally.
- No external dataset reference may be published as approved while its licence
  review status is `declared_unverified` or `not_reviewed`.

## Suggested mapping for future Qwen work

1. Register an approved dataset's minimized metadata through the coordinated
   backend ingestion path described in
   [`docs/agent_handoffs/phase_04_qwen.md`](../../docs/agent_handoffs/phase_04_qwen.md).
2. Store the `DatasetReference` fields without raw records or source text.
3. Link experiments to `dataset_id`, `version` and `content_hash` so a result
   can be reproduced against the exact prepared content.
4. Reject or mark unavailable any dataset reference whose licence approval,
   content review or tenant scope cannot be verified.
5. Preserve the taxonomy identifier and schema version in experiment
   metadata; do not silently map categories.

## Open questions for joint review

- Which service owns durable dataset-reference persistence: backend, Qwen
  research metadata, or a shared catalog?
- What retention and deletion rules apply to references and experiment links?
- How should licence evidence and review status be surfaced through the
  research-metadata API without exposing source documents?
- Which organization scoping rules apply when a dataset is shared across
  experiments?
- How will schema-version negotiation work when a future dataset schema adds
  optional fields?

These are coordination questions, not implemented capabilities. No Phase 3
production authorization is implied.
