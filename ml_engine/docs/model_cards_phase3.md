# Phase 3 review model cards

All cards are experimental, synthetic-only and advisory. No model grants permissions or is approved by this document.

## Baseline model specifications

15-model matrix includes keyword rules, logistic regression, Naive Bayes, SVM, random forest and gradient boosting over TF-IDF, metadata and combined features. Training-only group CV and temperature calibration. Exact configurations: ml_engine/models/baseline/configs/baseline_v1.json; specifications: ml_engine/docs/baseline_models.md.

## Transformer model specifications

DistilBERT, BERT, RoBERTa, DeBERTa-v3 and ModernBERT experimental encoders. Recorded protocol: float32, partial freezing, up to 8 epochs, batch 8, learning rate 5e-5, patience 3; validation calibration and OOD thresholds. Exact config: ml_engine/models/transformer/configs/transformer_v1.json. Research comparison reused frozen artifacts; fresh transformer execution is not established by that comparison.

## Hybrid detection architecture

Typed rule, statistical anomaly, traditional ML, transformer and verified-context evidence feeds advisory fusion. Missing evidence/UNKNOWN must remain visible. Component-removal comparisons exist in research_eval_v1. See hybrid_detector.md and configs/hybrid_v1.json.

## Behavioral fingerprinting methodology

INCOMPLETE. The three standalone behavioral modules are zero-byte placeholders. Experiment 4 uses a synthetic multi-agent behavioral proxy and does not validate persistent fingerprints, tenant histories or a standalone anomaly detector.

## Graph intelligence methodology

Synthetic organization-held-out graphs; GCN versus feature-only MLP, graph-statistical and degree baselines. Repeated research protocol uses 4/2/4 organizations, one snapshot, width 32 and 8 epochs. See graph_intelligence.md and graph_v1 leakage_audit.json. No real compromise detection claim.

## Explainable AI methodology

Local exact Shapley, KernelSHAP, integrated gradients, occlusion and coefficients where applicable; global permutation and mean absolute attribution. Deletion fidelity, background/perturbation stability, top-k overlap and computational overhead. Six-feature synthetic experiment; no human usefulness or causal-faithfulness claim. See explainable_ai.md.

## Federated learning feasibility and results

OPTIONAL / EXPERIMENTAL. In-process FedAvg-style scenarios include IID, non-IID, participation and failure conditions. Centralized mean macro-F1 0.712797; four-client IID 0.713340; four-client non-IID 0.713331. Paired comparisons are inconclusive. No distributed authentication, privacy guarantee or real communication benchmark.

## Multi-agent intelligence architecture

Threat, behavior and graph advisory agents feed confidence/coverage aggregation. Unknown/stale/failed evidence is represented explicitly. Four tests fail in timeout reason, capability schema, aggregation expectation and UNKNOWN metric accounting. See verification output; do not relax fail-closed behavior simply to satisfy a test.

```mermaid
flowchart LR
 T[Threat evidence] --> A[Advisory aggregator]
 B[Behavior proxy] --> A
 G[Graph evidence] --> A
 A --> U[Risk confidence coverage uncertainty]
 U --> X[External gateway]
```

## Known model limitations

Synthetic 72-record text corpus; 12-record frozen test split; large validation/test gaps; no real-world generalization guarantee. Behavioral proxy, reduced graph budget, exploratory multi-agent regime, six-feature XAI and local federation. UNKNOWN/selective metrics must not be presented as full-coverage quality.

Per-artifact cards and hashes remain authoritative for exact training runs. Review status: blocked by failing tests and insufficient coverage.
