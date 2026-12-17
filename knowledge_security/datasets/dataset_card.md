# SentinelAI X Phase 4 dataset card

Governance framework: `governance.py` (`DatasetPipeline`, `DatasetRecord`,
`ProvenanceEntry`, `QualityReport`). Record schema is coordinated with DeepSeek's
Phase 3 pipeline via `ml_engine/training/dataset_schema_v1.json` (labels use the
closed `SecurityCategory` taxonomy: BENIGN, SUSPICIOUS_INPUT, POLICY_VIOLATION,
PRIVACY_RISK, BEHAVIORAL_ANOMALY, UNKNOWN).

## Directory layout

- `public/` — appropriately licensed public datasets (none collected yet).
- `synthetic/` — clearly fictional generated records (`*_synthetic/` fixture
  dirs with their own LICENSE.txt files).
- `processed/` — pipeline outputs: `train.jsonl`, `validation.jsonl`,
  `test.jsonl`, `provenance.json`, `quality_report.json`.
- `validation/` — held-out evaluation splits and quality gates.

## Dataset inventory (honest status)

| Purpose | Status | Source / license | Notes |
|---|---|---|---|
| rag_security | synthetic only | `LicenseRef-SentinelAI-Synthetic-1.0` | `governance.generate_synthetic`; no public corpus ingested |
| document_integrity | synthetic only | authored fixtures | generated DOCX/PDF fixtures in tests |
| source_trust | not collected | — | no dataset yet; do not fabricate |
| retrieval_relevance | not collected | — | needs licensed qrels corpus; pending |
| citation_correctness | synthetic | `citation_synthetic/LICENSE.txt` | 15 QA cases, authored fixtures |
| response_grounding | synthetic | same collection | covered by citation fixtures |
| pii_detection | synthetic | `pii_synthetic/LICENSE.txt` | 43 fictional/reserved-format cases |
| redaction_evaluation | synthetic | `redaction_synthetic/LICENSE.txt` | 22 synthetic records |
| multilingual_privacy | partial | pii fixtures (en/hi/kn probes) | limited coverage, documented |
| multimodal_validation | synthetic | Pillow-generated images/docs | generated in tests, not persisted |
| org_isolation | synthetic | vector-store test fixtures | generated per run |
| privacy_preserving_retrieval | not collected | — | pending |

**No public datasets have been ingested yet.** The `public/` directory is
empty by design: only appropriately licensed sources may enter, each with a
verified license string, provenance entry and dataset card section.

## Methodology

- **Collection**: `DatasetPipeline.prepare(raw, dataset_id, purpose, ...)` —
  ingest → schema validation (bounds, label/purpose/license checks, secret
  pattern screen) → dedup (exact + normalized) → quality report →
  leakage-safe partition → optional JSONL persistence.
- **Labeling**: labels restricted to the closed `SecurityCategory` taxonomy;
  `validate_record` rejects unknown labels. Labeling methodology for public
  corpora must be documented per-source before ingestion (not yet done).
- **Partitioning**: group-aware split — all records sharing `group_id` stay in
  one split (leakage prevention); deterministic under `seed` (default 42).
- **Versioning**: content-derived `v1+<sha256[:12]>` — version changes iff
  content changes; `ProvenanceEntry` records digest, seed, generator, license.
- **Licenses**: `LicenseRef-*` for authored fixtures; SPDX-style identifiers
  (MIT, Apache-2.0, CC0-1.0, CDLA-Permissive-2.0) accepted for public data;
  unrecognized licenses are rejected at validation.

## Intended uses / limitations / biases

- **Intended use**: defensive evaluation of Phase 4 controls only — citation
  verification, PII/redaction, retention, multimodal and retrieval-isolation
  assessments. Records are inputs to measurement, not training claims.
- **Limitations**: all current data is synthetic and small; class coverage is
  template-limited (6 labels × N templates); language coverage is en-centric
  with limited hi/kn probes; no real-world distribution claims.
- **Known biases**: fictional names/domains over-represent `example.*`
  patterns; synthetic "attacks" are benign prompt-injection *descriptions*,
  never operational payloads; detectors tuned on these fixtures may not
  generalize.
- **Prohibited content**: real personal identifiers, credentials, confidential
  records, operational attack payloads — screened by `_FORBIDDEN_TEXT` and
  license rules.

## Coordination with Phase 3

Record fields mirror `dataset_schema_v1.json` (`record_id`, `group_id`,
`label`, `text`, `metadata`, `event_time`); labels are the same closed
taxonomy. DeepSeek's pipeline remains authoritative for model training;
this framework supplies validated, versioned, leakage-safe inputs.
