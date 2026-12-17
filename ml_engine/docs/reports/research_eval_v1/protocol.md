# Research evaluation protocol (v1)

This protocol was fixed before the full run. It reuses the existing Phase 3 experiment modules under a shared measurement and reporting layer. The harness does not modify detectors, weights, policies or authorization behaviour.

## Data and isolation

- Evaluation is synthetic-only. No approved external public dataset was supplied, so no external claim is made.
- Baseline-family studies use the project's 72-record synthetic template corpus with grouped, leakage-checked train/validation/test splits. The frozen transformer and hybrid studies use seed 42.
- Test isolation: the baseline runner writes a selection lock after validation selection and calibration, then scores the test split. The harness never feeds test metrics back into selection.
- The graph, adaptive, multi-agent, federated and XAI studies generate their own seeded synthetic data and use their module's documented selection or no-selection procedure.

## Seeds

| Experiment | Seeds | Rationale |
|---|---|---|
| Experiment 1 - Rules versus traditional machine learning | 101, 102, 103, 104, 105 | Pre-registered repeated trials. |
| Experiment 2 - Traditional machine learning versus transformers | 42 | Pre-registered repeated trials. |
| Experiment 3 - Individual detectors versus the hybrid ensemble | 42 | Pre-registered repeated trials. |
| Experiment 4 - Behavioral versus non-behavioral classification | 101, 102, 103, 104, 105, 106, 107, 108, 109, 110 | Pre-registered repeated trials. |
| Experiment 5 - Graph versus non-graph classification | 101, 102, 103, 104, 105 | Pre-registered repeated trials. |
| Experiment 6 - Static versus adaptive models under synthetic drift | 101, 102, 103, 104, 105 | Pre-registered repeated trials. |
| Experiment 7 - Single-agent versus multi-agent classification | 101, 102, 103, 104, 105, 106, 107, 108, 109, 110 | Pre-registered repeated trials. |
| Experiment 8 - Centralized versus federated training | 101, 102, 103, 104, 105, 106, 107, 108, 109, 110 | Pre-registered repeated trials. |
| Experiment 9 - Explanation fidelity, stability and overhead | 101, 102, 103, 104, 105, 106, 107, 108, 109, 110 | Pre-registered repeated trials. |
| Experiment 10 - Performance under resource constraints | 101, 102, 103 | Pre-registered repeated trials. |

Repeated-trial counts: five seeds for the expensive baseline, graph and adaptive studies; ten seeds for the cheaper multi-agent, federated and XAI studies; three seeds for the resource study. Frozen studies use the committed artifact's seed and are not presented as repeated training runs.

## Shared metrics

- Classification: accuracy, macro precision, macro recall, macro-F1, weighted-F1, macro FPR, macro FNR, PR-AUC, ROC-AUC, log loss and top-label/classwise ECE where probabilities exist.
- Selective behaviour: UNKNOWN rate, prediction coverage, selective accuracy and selective macro-F1 where the module emits UNKNOWN.
- Cost: measured per-record and batch latency, throughput, `tracemalloc` peak allocation, artifact bytes, wall time and agent calls per case.
- Drift: detector delay in samples, false-alarm episodes, retrain count, pre-drift and post-drift macro-F1 and recovery samples when the module reports a finite value.
- Explanations: fidelity ratio, background and perturbation stability, top-k Jaccard, comprehensiveness, sufficiency, elapsed milliseconds and model evaluations.

## Statistical analysis

- Seed-level: two-sided paired t test and t-based 95% interval on the per-seed metric difference; Wilcoxon signed-rank as a secondary test; Cohen's dz as an effect size.
- Frozen splits: paired record bootstrap (2,000 resamples) for the macro-F1 difference and exact McNemar for paired correctness. These are descriptive, not a substitute for independent seeds.
- Multiplicity: Holm step-down adjustment is applied within each experiment's seed-level comparison family and within each frozen record-level split family. Exact McNemar p-values are also reported but are not multiplicity-adjusted.
- Negative and inconclusive results are reported with the same prominence as positive results.

## Reduced configurations

| Study | Reduced choice | Reason |
|---|---|---|
| Experiment 5 graph | 4 train / 2 validation / 4 test organizations, 1 snapshot, 8 epochs, patience 4, GCN width 32 | Keep five seeds affordable while preserving organization-held-out splits |
| Experiment 6 adaptive | 1,800 samples, 500 reference, 300 bootstrap, batch 100, 300 minimum post-drift, 200 retrain evaluation, 150 epochs | Keep five seeds affordable; module minima respected |
| Experiment 7 multi-agent | signal 0.55, noise 1.1, 200 cases | Avoid the saturated default regime; chosen with one probe seed and therefore exploratory |
| Experiment 9 XAI | 6 features, 16 background, 8 instances, 64 KernelSHAP samples, 8 IG steps | Keep ten seeds affordable; exact Shapley remains enumerable |
| Experiment 10 resource | 8 repeated passes, 2 text models, 3 seeds | Measure the thread-count effect without a long benchmark |

## Frozen artifacts

| Artifact | Role | Policy |
|---|---|---|
| `baseline-v1-20261201T031226Z-27ad1293` | Traditional ML reference for Experiments 1-2 | Committed predictions and metrics; not retrained for the frozen comparison |
| `transformer-v1-20261201T152139Z-aaafd37b` | Transformer comparison for Experiment 2 | Committed predictions and metrics; `transformers` is not installed, so no fresh transformer run is claimed |
| `hybrid-v1-20261201T154500Z-measured` | Individual/hybrid comparison for Experiment 3 | Committed validation and test predictions for all candidates |

## Deviations and researcher degrees of freedom

- Experiment 7's hard regime was selected after one probe seed. The selection is recorded, and the result is labelled exploratory.
- Experiment 4 uses the multi-agent behavior agent because the `ml_engine/behavioral_analysis` implementation files are empty.
- The transformer and hybrid studies cannot be retrained in this environment; their results are frozen evidence.
- The federated study is an in-process simulation; communication byte counters are measured as zero rather than modeled.

## Reproduction

```powershell
$env:PYTHONPATH="D:\SentinelAI-X"
python -m ml_engine.research_evaluation --resume
python -m ml_engine.research_evaluation --experiments 1,7 --quick
python -m ml_engine.research_evaluation --report-only
```

Output directory: `ml_engine\docs\reports\research_eval_v1`.
