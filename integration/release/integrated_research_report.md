# Integrated research experiments (Phase 8, Prompt 26)

**Agent:** Claude Code
**Date:** 2026-12-17 (UTC)
**Result:** **No integrated experiment was executed.** The protocol requires these experiments to run on the integrated
SentinelAI X platform, and no integrated platform exists (see `full_system_acceptance_report.md`). I ran no training,
reran no component experiment, changed no hypothesis, and did not edit the manuscript.

**Primary research question:** *Does context-aware adaptive risk assessment combined with independent Zero Trust
authorization improve defensive security outcomes while preserving legitimate task completion and acceptable
computational overhead?* **This question remains unanswered at the integrated level.** That is an inconclusive finding,
reported here as such.

## 1. Existing component-level evidence (produced by owners, not re-executed by Claude Code)

The table only points to the owners' own artifacts. It quotes no result values: those belong to the owners' bundles,
with the seeds, dataset versions, uncertainty and limitations recorded there.

| # | Comparison (Prompt 26) | Hypothesis (Qwen register) | Component artifact | Integrated run |
|---|---|---|---|---|
| 1 | Rule-based vs classical ML | — | `ml_engine/docs/reports/research_eval_v1` Exp 1 (5/5 trials) | NOT_RUN |
| 2 | Classical ML vs transformer | RQ4 [X] | Exp 2 (1/1, frozen transformer). Also `transformer_v1/` | NOT_RUN |
| 3 | Individual vs hybrid | — | Exp 3 (1/1). Also `hybrid_v1/` | NOT_RUN |
| 4 | Static vs adaptive | RQ1 [P] | Exp 6 (5/5, synthetic drift). Also `adaptive_v1/` | NOT_RUN |
| 5 | Single vs multi-agent | RQ2 [X] | Exp 7 (10/10) | NOT_RUN |
| 6 | Behavioral vs none | RQ5 [P] | Exp 4 (10/10). **Note:** `ml_engine/behavioral_analysis` is unimplemented (D-ML-1). Owners must state which features Exp 4 used | NOT_RUN |
| 7 | Graph vs non-graph | RQ6 [P] | Exp 5 (5/5). Also `graph_v1/` | NOT_RUN |
| 8 | Standard vs enhanced RAG | RQ7 [C pilot / X] | `knowledge_security/research/results/retrieval_synthetic_v1.json`, `citation_synthetic_v1.json`, `source_trust_synthetic_v1.json` | NOT_RUN |
| 9 | Rule-based vs contextual privacy | RQ8 [C pilot / X] | `pii_synthetic_v1.json`, `redaction_synthetic_v1.json` | NOT_RUN |
| 10 | Text-only vs multimodal | RQ9 [P] | `text_validation_synthetic_v1.json` (text only). No multimodal comparison artifact found | NOT_RUN |
| 11 | Independent authorization vs assessment-only | RQ3 [X] | `digital_twin/research_eval/results/phase5_research_results.json` (twin policy simulation, synthetic) | **BLOCKED**: needs the integrated authorization path |
| 12 | Component vs integrated overhead | RQ10 [C partial / X] | Exp 10 (component latency). No integrated measurement exists (see `integrated_performance_report.md`) | **BLOCKED** |
| 13 | Legitimate task completion | — | None at the integrated level | **BLOCKED** |
| 14 | Federated vs centralized | — | Exp 8 (10/10). Federated learning stays OPTIONAL | NOT_RUN |

The held-out evaluation data was not touched.

## 2. Hardware available here (for a future run)

24 logical CPUs, 15.7 GB RAM (3.2 GB free at measurement), no CUDA GPU, Python 3.11.9 (the protocol targets 3.12),
torch 2.15.0+cpu. The integrated platform needs Docker, which is absent.

## 3. Handoff to Qwen

There are **no new integrated artifacts** to give to Qwen for the manuscript. The manuscript must not describe
integrated-platform results. Any statement about RQ3, RQ10 or task completion at the integrated level has no evidence
behind it.

## 4. Reproduction (component level, owners' commands)

- ML: `python -m ml_engine.research_evaluation --report-only` (see `research_eval_v1/README.md`)
- Twin: `python -m digital_twin.research_eval.evaluate`
- Knowledge security: `knowledge_security/research/*_evaluation.py`
