# Explainable AI v1 measured evidence

This is a measured synthetic explanation study, not a production
validation. Every explanation is advisory and has
`authorization_effect="none"`.

- Run: `explainable-ai-v1-20261202T161241Z`
- Reproducibility digest: `sha256:503d9cfcbc5bcec78232422374b89f13ed0bfef70b0dbbb575231618a3e96d3b`
- Seed 7, 32 instances, 32 background rows, 6 features
- Environment: 3.11.9, NumPy 2.4.6, Windows-10-10.0.26300-SP0
- Wall-clock duration: 4.89 s

## Protocol

Three synthetic tabular families are explained with exact Shapley,
KernelSHAP, occlusion, and where applicable closed-form linear Shapley
or integrated gradients. Stability is measured by resampling the
background and perturbing the instance. Fidelity is measured by
deleting top-k attributed features against random k-subsets. Cost is
wall-clock time and model evaluations. Usefulness is proxied by top-k
agreement with exact Shapley on these small models. Global importances
are fit on 70% of instances and scored against exact mean-|SHAP| on the
held-out 30%, so the comparison is not circular.

## Local explanation results

| Model | Method | Background rho | Perturb rho | Top-k Jaccard | Fidelity ratio | Sufficiency | Additivity ratio | Top-k vs exact | ms | Evals |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic-linear | exact_shapley | 0.945 | 0.979 | 0.958 | 1.510 | 0.520 | 0.000 | 1.000 | 1.89 | 2112.0 |
| synthetic-linear | linear_additive | 0.932 | 0.970 | 0.938 | 1.381 | 0.520 | 0.000 | 1.000 | 0.06 | 1.0 |
| synthetic-linear | kernel_shap | 0.924 | 0.973 | 0.953 | 1.485 | 0.520 | 0.000 | 1.000 | 2.58 | 3264.0 |
| synthetic-linear | integrated_gradients | 0.931 | 0.971 | 0.917 | 1.465 | 0.520 | 0.000 | 1.000 | 0.10 | 34.0 |
| synthetic-linear | occlusion | 0.940 | 0.963 | 0.943 | 1.470 | 0.520 | n/a | 1.000 | 0.26 | 288.0 |
| synthetic-tree | exact_shapley | 0.941 | 0.982 | 0.990 | 1.630 | 0.989 | 0.000 | 1.000 | 1.63 | 2112.0 |
| synthetic-tree | kernel_shap | 0.946 | 0.983 | 0.984 | 1.637 | 0.989 | 0.000 | 1.000 | 2.75 | 3264.0 |
| synthetic-tree | occlusion | 0.936 | 0.983 | 0.984 | 1.640 | 0.989 | n/a | 1.000 | 0.34 | 288.0 |
| synthetic-neural | exact_shapley | 0.932 | 0.971 | 0.917 | 1.708 | 0.571 | 0.000 | 1.000 | 2.27 | 2112.0 |
| synthetic-neural | kernel_shap | 0.926 | 0.980 | 0.948 | 1.657 | 0.537 | 0.000 | 0.875 | 3.54 | 3264.0 |
| synthetic-neural | integrated_gradients | 0.923 | 0.974 | 0.969 | 1.551 | 0.638 | 0.001 | 0.859 | 0.11 | 34.0 |
| synthetic-neural | occlusion | 0.942 | 0.962 | 0.943 | 1.757 | 0.491 | n/a | 0.797 | 0.38 | 288.0 |

## Global importance results

| Model | Method | Stability rho | Top-k Jaccard | Fidelity ratio | Comprehensiveness | Sufficiency | Top-k vs exact | rho vs exact | ms | Evals |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic-linear | permutation | 0.306 | 0.460 | 0.603 | 0.399 | -0.004 | 0.200 | n/a | 3.05 | 1012 |
| synthetic-linear | mean_abs_shap | 0.943 | 0.800 | 1.627 | 1.142 | 0.649 | 0.500 | 0.943 | 0.00 | 1 |
| synthetic-linear | linear_coefficient | 1.000 | 1.000 | 1.717 | 1.142 | 0.649 | 0.500 | 0.771 | 0.00 | 1 |
| synthetic-tree | permutation | 0.532 | 0.430 | 1.061 | 0.066 | 0.360 | 0.500 | 0.543 | 2.93 | 1012 |
| synthetic-tree | mean_abs_shap | 0.966 | 1.000 | 1.204 | 0.090 | 0.907 | 1.000 | 1.000 | 0.00 | 1 |
| synthetic-neural | permutation | 0.366 | 0.460 | 0.716 | 0.687 | 0.382 | 0.200 | 0.034 | 2.97 | 1012 |
| synthetic-neural | mean_abs_shap | 0.857 | 1.000 | 1.045 | 0.810 | 0.733 | 1.000 | 0.943 | 0.00 | 1 |

## Decision-surface results

| Surface | Runs | Stability rho | Stability top-k | Fidelity rho | Summary match | Confidence mean | ms | Confidentiality |
|---|---|---|---|---|---|---|---|---|
| detector_contributions | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 0.707 | 0.25 | yes |
| behavioral_anomaly | 10 | 0.889 | 1.000 | 1.000 | 1.000 | 0.611 | 0.27 | yes |
| graph_node_risk | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 0.720 | 0.39 | yes |

## Method guidance

| Model family | Pre-registered method | Reason |
|---|---|---|
| linear_additive | exact_shapley | 6 features fit within exact enumeration (2**6 coalitions), so the no-sampling-error method is used instead of linear_additive. |
| tree_ensemble | exact_shapley | 6 features fit within exact enumeration (2**6 coalitions), so the no-sampling-error method is used instead of kernel_shap. |
| neural_network | exact_shapley | 6 features fit within exact enumeration (2**6 coalitions), so the no-sampling-error method is used instead of integrated_gradients. |
| sequence_transformer | exact_shapley | 6 features fit within exact enumeration (2**6 coalitions), so the no-sampling-error method is used instead of integrated_gradients. |
| graph_neural_network | occlusion | Graph attributions must be expressed over nodes and edges. Occluding a neighbour is the unit of evidence a reviewer can act on. |
| detector_ensemble | occlusion | Ensemble members are already the explanation unit; detector contributions are reported directly rather than re-attributed. |

## Findings

- Exact Shapley and closed-form methods produced zero additivity error; their mean additivity ratio is 0.000.
- KernelSHAP mean top-k agreement with exact Shapley is 0.958, at a mean cost of 2.95 ms.
- Occlusion is non-additive by construction, so its additivity ratio is reported as n/a rather than as a misleading zero. It remains a cheap diagnostic fallback, not an additive attribution.
- Integrated gradients mean additivity ratio is 0.000, with mean top-k agreement 0.930.
- Detector, behavioural and graph surfaces preserved summary top-factor agreement at 1.000 across their synthetic trials.
- All confidentiality checks passed: no raw values, prompts, tokens or credentials appeared in the frontend payloads.
- Global ranking fidelity is measured on held-out instances with absolute score changes, so the linear-model cancellation that affects a mean signed drop does not erase the signal. Ratios below 1 mean the ranking is no better than random deletion on that sample.
- The module-level signed deletion ratio is retained in run.json as module_fidelity_ratio. It is not used for the headline table because a mean signed drop cancels to zero on additive models.
- Mean-|SHAP| stability is an instance-bootstrap measure. It describes ranking stability to the explained sample, not to model retraining or to a different security population.

## Limitations

- All models and inputs are synthetic. The results describe explanation mechanics on these models, not production security data.
- Exact Shapley is affordable only because the synthetic models have six features. At production width, KernelSHAP or integrated gradients would be the practical methods and their sampling error would matter.
- Stability and fidelity are model-behaviour measurements. They do not establish that an explanation is useful to a human reviewer or that it identifies a causal driver.
- Detector, behavioural and graph surfaces are evaluated on structured synthetic evidence. Their contribution rankings are definitional, not independent evidence that the underlying risk score is correct.
- No result here grants, denies or changes a permission. Every explanation is advisory and has authorization_effect='none'.

## Reproduction

```bash
python -m ml_engine.explainable_ai.experiment
```

Local runs write to `ml_engine/experiments/` (git-ignored). Timing
fields vary and are excluded from the reproducibility digest.
