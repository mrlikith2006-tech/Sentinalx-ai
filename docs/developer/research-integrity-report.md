# Research reproducibility & academic integrity report

Generated: 2026-12-13T15:13:47+00:00

Framework: `tests/research_integrity/` — static inspection of
DeepSeek (ml_engine experiments + research_evaluation), Qwen
(knowledge_security/research) and Cline (digital_twin
research_eval) artifacts. **Discrepancies are flagged for human
academic review — incomplete metadata is not a fraud finding.**

## Summary

| Status | Count |
|---|---|
| pass | 237 |
| warn | 61 |
| fail | 0 |
| manual_review | 2 |
| not_run | 1 |

## Validation-area checklist

| # | Area | Best observed status | Note |
|---|---|---|---|
| 1 | Dataset provenance | **warn** | dataset_id missing/unverified |
| 2 | Dataset licensing metadata | **warn** | license_id missing/unverified |
| 3 | Dataset version references | **warn** | version missing/unverified |
| 4 | Dataset checksums | **pass** | content_hash=sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702e |
| 5 | Dataset partition documentation | **warn** | no split/partition documentation in report |
| 6 | Random seed configuration | **warn** | seed not found in report |
| 7 | Model version references | **pass** | model_version documented |
| 8 | Training configurations | **pass** | config documented |
| 9 | Hyperparameter records | **warn** | hyperparameters not found in report |
| 10 | Hardware specifications | **warn** | requires human review |
| 11 | Software dependency versions | **pass** | dependencies documented |
| 12 | Experiment identifiers | **warn** | experiment dir lacks experiment_report.md |
| 13 | Evaluation metric calculations | **pass** | scanned 0 table metrics + results JSONs; 0 out-of-range |
| 14 | Baseline comparison consistency | **warn** | requires human review |
| 15 | Ablation study configurations | **pass** | ablation study doc present |
| 16 | Statistical analysis inputs | **pass** | 3 statistical analysis scripts present |
| 17 | Confidence interval calculations | **pass** | confidence-interval fields present in result data |
| 18 | Research result tables | **warn** | requires human review |
| 19 | Research visualization source data | **manual_review** | no matching results/*.json or .pdf.txt source data |
| 20 | Benchmark metadata | **pass** | 2 result artifacts: ['RESULTS.md', 'phase5_research_results.json'] |
| 21 | Model artifact references | **pass** | 15 entries; 0 missing artifact_hash; 0 artifact paths not present on disk |
| 22 | Citation metadata | **warn** | \cite key has no bibliography entry |
| 23 | Bibliography consistency | **pass** | 31 bibliography entries |
| 24 | LaTeX compilation | **not_run** | no pdflatex/latexmk on PATH — compilation not verified |
| 25 | Reproducibility instructions | **pass** | reproduction documented |
| 26 | AI assistance disclosure | **pass** | requires human review |
| 27 | Author contribution documentation | **manual_review** | requires human review |

## Findings (warn/fail/manual_review/not_run)

| Check | Area | Subject | Status | Detail |
|---|---|---|---|---|
| `EXP-META` | 12 | `ml_engine\experiments\graph-v1-20261202T032517Z-eabdba7e` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 12 | `ml_engine\experiments\graph-v1-20261202T033020Z-eabdba7e` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 10 | `exp01-rules-vs-ml-seed-101-20261203T155349Z-dd780e` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp01-rules-vs-ml-seed-102-20261203T155455Z-5aa225` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp01-rules-vs-ml-seed-103-20261203T155600Z-4e4857` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp01-rules-vs-ml-seed-104-20261203T155705Z-c15625` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp01-rules-vs-ml-seed-105-20261203T155812Z-929812` | **warn** | hardware not found in report |
| `EXP-META` | 12 | `ml_engine\experiments\research_eval_work\exp05-graph-vs-nongraph\seed-101\graph-research-seed-101-20261203T160029Z-b900b3` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 12 | `ml_engine\experiments\research_eval_work\exp05-graph-vs-nongraph\seed-102\graph-research-seed-102-20261203T160100Z-26439d` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 12 | `ml_engine\experiments\research_eval_work\exp05-graph-vs-nongraph\seed-103\graph-research-seed-103-20261203T160129Z-344f03` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 12 | `ml_engine\experiments\research_eval_work\exp05-graph-vs-nongraph\seed-104\graph-research-seed-104-20261203T160159Z-b2662c` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 12 | `ml_engine\experiments\research_eval_work\exp05-graph-vs-nongraph\seed-105\graph-research-seed-105-20261203T160227Z-0421b2` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 10 | `exp10-resource-constraints-seed-101-20261203T160501Z-d2d791` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp10-resource-constraints-seed-102-20261203T160506Z-c4ce61` | **warn** | hardware not found in report |
| `EXP-META` | 10 | `exp10-resource-constraints-seed-103-20261203T160510Z-da4164` | **warn** | hardware not found in report |
| `EXP-META` | 6 | `transformer-smoke` | **warn** | seed not found in report |
| `EXP-META` | 9 | `transformer-smoke` | **warn** | hyperparameters not found in report |
| `EXP-META` | 6 | `transformer-v1-20261201T132414Z-aaafd37b` | **warn** | seed not found in report |
| `EXP-META` | 9 | `transformer-v1-20261201T132414Z-aaafd37b` | **warn** | hyperparameters not found in report |
| `EXP-META` | 6 | `transformer-v1-20261201T151846Z-aaafd37b` | **warn** | seed not found in report |
| `EXP-META` | 9 | `transformer-v1-20261201T151846Z-aaafd37b` | **warn** | hyperparameters not found in report |
| `EXP-META` | 6 | `transformer-v1-20261201T152139Z-aaafd37b` | **warn** | seed not found in report |
| `EXP-META` | 9 | `transformer-v1-20261201T152139Z-aaafd37b` | **warn** | hyperparameters not found in report |
| `EXP-META` | 12 | `ml_engine\docs\reports\graph_v1` | **warn** | experiment dir lacks experiment_report.md |
| `EXP-META` | 6 | `transformer_v1` | **warn** | seed not found in report |
| `EXP-META` | 9 | `transformer_v1` | **warn** | hyperparameters not found in report |
| `DATASET` | 1 | `graph-v1-20261202T032517Z-eabdba7e:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-v1-20261202T032517Z-eabdba7e:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-v1-20261202T032517Z-eabdba7e:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-v1-20261202T033020Z-eabdba7e:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-v1-20261202T033020Z-eabdba7e:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-v1-20261202T033020Z-eabdba7e:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-research-seed-101-20261203T160029Z-b900b3:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-research-seed-101-20261203T160029Z-b900b3:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-research-seed-101-20261203T160029Z-b900b3:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-research-seed-102-20261203T160100Z-26439d:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-research-seed-102-20261203T160100Z-26439d:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-research-seed-102-20261203T160100Z-26439d:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-research-seed-103-20261203T160129Z-344f03:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-research-seed-103-20261203T160129Z-344f03:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-research-seed-103-20261203T160129Z-344f03:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-research-seed-104-20261203T160159Z-b2662c:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-research-seed-104-20261203T160159Z-b2662c:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-research-seed-104-20261203T160159Z-b2662c:version` | **warn** | version missing/unverified |
| `DATASET` | 1 | `graph-research-seed-105-20261203T160227Z-0421b2:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph-research-seed-105-20261203T160227Z-0421b2:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph-research-seed-105-20261203T160227Z-0421b2:version` | **warn** | version missing/unverified |
| `DATASET` | 5 | `transformer-smoke` | **warn** | no split/partition documentation in report |
| `DATASET` | 5 | `transformer-v1-20261201T132414Z-aaafd37b` | **warn** | no split/partition documentation in report |
| `DATASET` | 5 | `transformer-v1-20261201T151846Z-aaafd37b` | **warn** | no split/partition documentation in report |
| `DATASET` | 5 | `transformer-v1-20261201T152139Z-aaafd37b` | **warn** | no split/partition documentation in report |
| `DATASET` | 1 | `graph_v1:dataset_id` | **warn** | dataset_id missing/unverified |
| `DATASET` | 2 | `graph_v1:license_id` | **warn** | license_id missing/unverified |
| `DATASET` | 3 | `graph_v1:version` | **warn** | version missing/unverified |
| `EXP-ID` | 12 | `baseline-cvfold-v2-20261206` | **warn** | report id 'baseline-v1' != dir name |
| `EXP-ID` | 12 | `baseline-cvfold-v2b-20261206` | **warn** | report id 'baseline-v1' != dir name |
| `EXP-ID` | 12 | `baseline_cvfold_v2` | **warn** | report id 'baseline-v1' != dir name |
| `EXP-ID` | 12 | `baseline_v1` | **warn** | report id 'baseline-v1' != dir name |
| `FIGURES` | 19 | `access_completion.svg` | **manual_review** | no matching results/*.json or .pdf.txt source data |
| `CITATIONS` | 22 | `cite:andriushchenko2025agenticharm` | **warn** | \cite key has no bibliography entry |
| `LATEX` | 24 | `paper/` | **not_run** | no pdflatex/latexmk on PATH — compilation not verified |
| `TABLES` | 18 | `results.tex` | **warn** | 0 tabular environments, 13 numeric literals (manual review: claims vs recorded results) |
| `BASELINE-CMP` | 14 | `exp05-graph-vs-nongraph` | **warn** | 0/5 seed runs have experiment reports (multi-seed comparison) |
| `PHASE8` | 27 | `integrated experiments` | **manual_review** | Phase 8: full-system experiments (ACC-01..18 acceptance workflows, live-service benchmarks, production-data evaluations) are pending Claude Code integration — none are claimed complete |

## Limitations

- Static metadata inspection only — no experiment was re-executed;
  reproducibility is assessed from recorded artifacts, not reruns.
- Metric-range checks cover parseable tables/JSON; prose claims in
  manuscripts require human cross-check against result files.
- LaTeX compilation, GPU benchmarks and Phase-8 integrated-system
  experiments are explicitly NOT_RUN / pending integration.
- Peer review, publication status and research novelty are NOT
  claimed anywhere in this report.
- This is an integrity *checklist*, not a certification.
