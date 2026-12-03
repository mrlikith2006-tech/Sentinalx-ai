# ML engine documentation

This directory documents the Phase 3 dataset ingestion and preprocessing
pipeline and the experimental baseline models trained on the approved synthetic
dataset. It is not a production runbook and does not authorize model promotion
or deployment.

| Document | Purpose |
|---|---|
| [preprocessing.md](preprocessing.md) | Pipeline stages, policies, splitting, leakage, features, quality and versioning. |
| [dataset_schema.md](dataset_schema.md) | Canonical record contract and the versioned JSON Schema artifact. |
| [dataset_statistics.md](dataset_statistics.md) | Measured statistics for the bundled synthetic dataset and reference splits. |
| [baseline_models.md](baseline_models.md) | Baseline protocol, measured validation and test results, calibration, latency, artifacts and limitations. |
| [reports/baseline_v1/README.md](reports/baseline_v1/README.md) | Committed snapshot of the measured reference baseline run and its selection lock. |
| [transformer_models.md](transformer_models.md) | Five-model transformer experiment: protocol, validation selection, descriptive test results and limitations. |
| [reports/transformer_v1/README.md](reports/transformer_v1/README.md) | Committed snapshot of the measured transformer experiment and its selection lock. |
| [hybrid_detector.md](hybrid_detector.md) | Advisory hybrid contracts, coverage/uncertainty aggregation, availability, measured comparison and selection outcome. |
| [adaptive_learning.md](adaptive_learning.md) | Drift techniques, statistical-vs-concept distinction, guarded thresholds, controlled update/approval/rollback lifecycle and measured synthetic study. |
| [reports/adaptive_v1/README.md](reports/adaptive_v1/README.md) | Committed snapshot of the measured adaptive-learning study, its reproducibility digest and limitations. |
| [graph_intelligence.md](graph_intelligence.md) | Synthetic organizational graph schema, leakage-safe features, GCN/GAT/GraphSAGE training, artifact versioning, advisory risk explanations and measured comparison with non-graph baselines. |
| [reports/graph_v1/README.md](reports/graph_v1/README.md) | Committed snapshot of the measured graph comparison, its selection lock and limitations. |
| [explainable_ai.md](explainable_ai.md) | Advisory global/local, detector, behavioural and graph explanations; SHAP/Integrated Gradients, confidence, caching, timeouts, versioning, frontend contract and measured study. |
| [reports/explainable_ai_v1/README.md](reports/explainable_ai_v1/README.md) | Committed snapshot of the measured explanation-quality study, its reproducibility digest and limitations. |
| [federated_learning.md](federated_learning.md) | Optional experimental federated-learning simulation: feasibility, IID vs non-IID, client counts, failure handling, communication and privacy limitations. |
| [reports/federated_v1/README.md](reports/federated_v1/README.md) | Committed snapshot of the simulated federated-learning study and its reproducibility digest. |
| [reports/hybrid_v1/README.md](reports/hybrid_v1/README.md) | Committed snapshot of the measured hybrid evaluation and its selection lock. |
| [inference_service.md](inference_service.md) | Approved-model registry, artifact verification, typed advisory inference, safety limits, health/metrics/events, FastAPI routes and the Claude Code port. |
| [training_pipeline.md](training_pipeline.md) | Profiles, reproducible orchestration, tracking fallbacks, tuning, early stopping, checkpoints/resume, metadata and automated evaluation. |
| [reproducibility.md](reproducibility.md) | Environment, commands, determinism rules and known limitations. |
| [public_datasets.md](public_datasets.md) | Actual availability, licence declarations and approval status of registered public benchmarks. |
| [qwen_schema_handoff.md](qwen_schema_handoff.md) | Minimized `DatasetReference` coordination with Qwen's future dataset preparation. |

The canonical baseline configuration is
[`../models/baseline/configs/baseline_v1.json`](../models/baseline/configs/baseline_v1.json).

Related ownership documents:

- [DeepSeek ML handoff](../../docs/agent_handoffs/phase_03_deepseek.md)
- [Qwen knowledge-security handoff](../../docs/agent_handoffs/phase_04_qwen.md)
- [Dependency and readiness matrix](../../docs/agent_handoffs/matrices_v1.md)
