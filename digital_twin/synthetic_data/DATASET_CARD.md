# Synthetic enterprise dataset card

Generator: `data_generator.py` (`SyntheticDataGenerator`, `GenConfig`,
`GeneratedDataset`). License: `LicenseRef-SentinelAI-Synthetic-1.0` — all
content is generated fiction.

## Methodology

- **Config-driven**: `GenConfig` controls seed, version, and per-entity counts
  (orgs, departments, employees, agents, docs, records, approvals, experiments)
  with bounded ranges.
- **Deterministic**: `random.Random(seed)` + UUID5-derived IDs; identical
  config+seed ⇒ identical `content_sha256` provenance digest.
- **Schema validation**: pydantic `Entity`/`DatasetProvenance` models; every
  generated dataset passes `GeneratedDataset.validate()` — checks duplicate
  IDs, required kinds, referential integrity on all FK fields, and the
  `fictional` flag on every entity.
- **Fictional identifiers**: hand-authored name vocabularies; `example.com`
  reserved domain; `fx-`/`doc-`/`exp-`/`pol-` prefixes; UUID5 IDs.
  No real people, orgs, conversations, or credentials.

## Entity coverage

organizations, departments, employees, virtual agents (with roles,
capabilities, approved mock tools), resources (services + department stores
with ownership + classification), fictional knowledge documents (SHA-256 of
placeholder text), business records, policy references, approval requests,
research experiment metadata (labels aligned with
`ml_engine/training/dataset_schema_v1.json` `SecurityCategory`).

## Export / import

`export(fmt, path)` supports **JSON** (provenance + entities), **JSONL**
(provenance header + one entity/line), **CSV** (id/kind/attributes), and
**Parquet** (only when `pyarrow` is provisioned — currently unavailable,
raises `parquet_unavailable`). `import_jsonl` round-trips provenance +
entities.

## Schema coordination

Experiment metadata uses the closed `SecurityCategory` label set shared with
DeepSeek's `dataset_schema_v1.json`; record conventions align with Qwen's
`knowledge_security/datasets/governance.py` (seed, version, content digest,
fractional-only flag).

## Quality assessment

`quality_report()` returns entity counts by kind, duplicate-ID count,
provenance digest, and explicit limitations. `statistics()` reports totals,
per-org averages, and classification distribution.

## Intended uses

Digital-twin scenario fixtures for Phase 5 (Cline): agent-behavior simulation,
authorization-policy testing, retrieval-isolation scenarios, privacy-validation
workflows, and research benchmarking. NOT for training production models or
representing real organizational data.

## Limitations / biases

- Randomly sampled relationships — no organizational realism or temporal
  dynamics (event streams are `event_generator.py`'s scope).
- Hand-authored vocabularies → limited name/entity diversity.
- Classifications and labels are uniform-random, not modeled distributions.
- Faker/pyarrow not installed in this environment; built-in deterministic
  generators used instead (documented choice for reproducibility).
- `parquet` export unimplemented until `pyarrow` is provisioned.
