# ML engine documentation

This directory documents the Phase 3 dataset ingestion and preprocessing
prototype. It is not a production runbook and does not authorize model
training, promotion or deployment.

| Document | Purpose |
|---|---|
| [preprocessing.md](preprocessing.md) | Pipeline stages, policies, splitting, leakage, features, quality and versioning. |
| [dataset_schema.md](dataset_schema.md) | Canonical record contract and the versioned JSON Schema artifact. |
| [dataset_statistics.md](dataset_statistics.md) | Measured statistics for the bundled synthetic dataset and reference splits. |
| [reproducibility.md](reproducibility.md) | Environment, commands, determinism rules and known limitations. |
| [public_datasets.md](public_datasets.md) | Actual availability, licence declarations and approval status of registered public benchmarks. |
| [qwen_schema_handoff.md](qwen_schema_handoff.md) | Minimized `DatasetReference` coordination with Qwen's future dataset preparation. |

Related ownership documents:

- [DeepSeek ML handoff](../../docs/agent_handoffs/phase_03_deepseek.md)
- [Qwen knowledge-security handoff](../../docs/agent_handoffs/phase_04_qwen.md)
- [Dependency and readiness matrix](../../docs/agent_handoffs/matrices_v1.md)
