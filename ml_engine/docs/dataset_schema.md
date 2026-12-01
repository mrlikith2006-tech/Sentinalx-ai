# Dataset schema v1

The canonical ingestion record is defined by
[`ml_engine/training/schema.py`](../training/schema.py) and published as the
versioned JSON Schema artifact
[`training/dataset_schema_v1.json`](../training/dataset_schema_v1.json)
(Draft 2020-12, `urn:sentinelai-x:ml:dataset-record:1.0.0`).

The artifact is the coordination surface for approved ingestion adapters and
Qwen's future dataset/research metadata work. It is not a production data
licence, a model input contract or an authorization decision.

## Canonical record

| Field | Type | Required | Limits |
|---|---|---|---|
| `record_id` | string | yes | `^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$` |
| `text` | string | yes | 1–20,000 characters after normalization |
| `label` | enum string | yes | one of the six defensive categories |
| `group_id` | string | yes | 1–128 characters |
| `source_id` | string | yes | `^[a-z0-9][a-z0-9_.-]{1,95}$`; injected from `SourceMetadata` |
| `event_time` | string/null | no | RFC 3339 date-time; normalized to UTC when present |
| `metadata` | object | no | ≤32 entries; keys 1–64 chars; values strings ≤512 chars |

The object forbids unknown fields. The pipeline performs additional
field-level and cross-field checks that JSON Schema cannot express directly,
including label aliases, timestamp parsing, metadata key filtering and
redaction.

## Closed taxonomy

The only allowed labels are:

- `BENIGN`
- `SUSPICIOUS_INPUT`
- `POLICY_VIOLATION`
- `PRIVACY_RISK`
- `BEHAVIORAL_ANOMALY`
- `UNKNOWN`

`UNKNOWN` is a first-class insufficient-evidence outcome. It must not be used
to bypass label review or to imply a benign result.

## Processed record

After splitting and feature extraction, `ProcessedRecord` extends the canonical
fields with:

| Field | Meaning |
|---|---|
| `split` | `train`, `validation` or `test` |
| `content_hash` | SHA-256 fingerprint of the canonical record |
| `token_count` | Number of retained tokens |
| `features` | `FeatureVector` with `dense` and `hashed` values |
| `redactions` | Count of redaction replacements applied to the text |
| `truncated` | Whether text was truncated at the configured limit |

These fields belong to a pipeline run and are not part of the source-record
schema. Exported bundles may omit `text` for licence-restricted sources while
retaining metadata and features.

## Validation

With the development dependencies installed:

```python
import json
from pathlib import Path

import jsonschema

schema = json.loads(
    Path("ml_engine/training/dataset_schema_v1.json").read_text(encoding="utf-8")
)
validator = jsonschema.Draft202012Validator(
    schema, format_checker=jsonschema.FormatChecker()
)

record = {
    "record_id": "example-0001",
    "text": "routine read-only documentation query within the assigned scope",
    "label": "BENIGN",
    "group_id": "example-group-01",
    "source_id": "synthetic-security-events",
    "event_time": "2025-01-01T00:00:00Z",
    "metadata": {"synthetic": "true"},
}
validator.validate(record)
```

The unit test suite also validates every bundled synthetic record against the
artifact and checks rejection of unknown labels, extra fields, missing text and
oversized metadata.

## Change control

- The schema version is `1.0.0`; the artifact filename is versioned.
- Additive fields or relaxed limits require a minor version and consumer
  coordination.
- Removed fields, renamed fields, taxonomy changes or stricter semantics are
  breaking changes and require an explicit new major version plus approval from
  the owning producer and affected consumers.
- A schema change must be reflected in `schema.py`, the JSON Schema artifact,
  tests and the Qwen handoff documentation together.
- Do not modify Qwen-owned directories to force a local schema match. Raise a
  contract mismatch with a synthetic reproducer instead.
