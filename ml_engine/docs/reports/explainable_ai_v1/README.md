# Explainable AI v1 measured evidence

This directory is a compact snapshot of the synthetic explanation-quality
study. It is evidence for [`../../explainable_ai.md`](../../explainable_ai.md),
not a production validation package. Every explanation is advisory and has
`authorization_effect="none"`; no explanation grants, denies or changes a
permission.

- Run: `explainable-ai-v1-20261202T161241Z`
- Reproducibility digest:
  `sha256:503d9cfcbc5bcec78232422374b89f13ed0bfef70b0dbbb575231618a3e96d3b`
- Seed 7, 32 instances, 32 background rows, 6 features, top-k 3
- Three synthetic model families: linear additive, piecewise-constant stump
  ensemble, and a small tanh network
- Environment: Python 3.11.9, NumPy 2.4.6, Windows 10
- Wall-clock duration: 4.89 s
- Two consecutive runs of the same configuration produced this digest; timing
  fields vary and are excluded from it.

| File | Contents |
|---|---|
| `report.md` | Protocol, per-method local and global tables, decision-surface results, method guidance, findings and limitations. |
| `run.json` | Full recorded run: configuration, model specifications, per-method measurements, decision-surface summaries and limitations. |
| `config.json` | The experiment configuration extracted from the run. |

## Headline measurements

### Local explanations

| Method | Mean background stability (Spearman) | Mean perturbation stability | Mean top-k vs exact | Mean fidelity ratio | Mean cost (ms) |
|---|---:|---:|---:|---:|---:|
| Exact Shapley | 0.939 | 0.977 | 1.000 | 1.616 | 1.93 |
| Closed-form linear Shapley | 0.932 | 0.970 | 1.000 | 1.381 | 0.06 |
| KernelSHAP | 0.932 | 0.979 | 0.958 | 1.593 | 2.95 |
| Integrated Gradients | 0.927 | 0.973 | 0.930 | 1.508 | 0.11 |
| Occlusion | 0.939 | 0.969 | 0.932 | 1.622 | 0.33 |

- Exact Shapley, closed-form linear Shapley, KernelSHAP and Integrated
  Gradients had additivity residuals at or below `0.00063`. Occlusion is
  non-additive by construction and is reported as `n/a`, not as zero.
- KernelSHAP reached 0.958 mean top-k agreement with exact Shapley at about
  2.95 ms per explanation on these six-feature models. Integrated Gradients
  reached 0.930 at about 0.11 ms.
- Fidelity ratios are above 1 for every local method, meaning deleting the
  top-k attributed features changed the score more than random k-subsets on
  this sample. These are model-behaviour measurements, not usefulness claims.

### Global explanations

| Method | Mean stability (Spearman) | Mean held-out top-k vs exact | Mean held-out fidelity ratio |
|---|---:|---:|---:|
| Permutation importance | 0.401 | 0.300 | 0.794 |
| Mean absolute SHAP | 0.922 | 0.833 | 1.292 |
| Linear coefficients | 1.000 | 0.500 | 1.717 |

- Global importances were fit on 70% of instances and scored against exact
  mean-|SHAP| on the held-out 30%, so the comparison is not circular.
- Mean-|SHAP| stability is an instance-bootstrap measure (0.922 mean
  Spearman). It describes ranking stability to the explained sample, not to
  model retraining or a different security population.
- Permutation importance using a mean-score drop was unstable on this sample
  (0.401 stability, 0.300 held-out top-k agreement). On additive models this
  statistic can cancel because shuffling preserves the feature mean; the
  result is a genuine limitation of that estimator, not a coding failure.
- Closed-form coefficient ranking was perfectly stable across resamples but
  only 0.500 top-k agreement with held-out mean-|SHAP|. Coefficient magnitude
  is not the same quantity as average absolute attribution on a finite sample.

### Decision surfaces

| Surface | Stability (Spearman) | Fidelity (Spearman) | Summary top-factor match | Confidentiality check |
|---|---:|---:|---:|---|
| Detector contributions | 1.000 | 1.000 | 1.000 | pass |
| Behavioural anomaly | 0.889 | 1.000 | 1.000 | pass |
| Graph node risk | 1.000 | 1.000 | 1.000 | pass |

Ten synthetic trials per surface. Fidelity is definitional for these surfaces
because they rank the supplied contributions; it confirms that the composed
explanation preserves the input ordering, not that the underlying risk score
is correct. Confidentiality checks confirmed that no raw values, prompts,
tokens or credentials appeared in the frontend payloads.

## Findings

- Exact enumeration is affordable at six features and gives the reference
  attribution for every local comparison.
- KernelSHAP is a credible black-box substitute at this width: 0.958 top-k
  agreement with exact Shapley, with a small latency penalty.
- Integrated Gradients is the cheapest accurate method for differentiable
  models here, but its completeness residual was nonzero on the tanh network
  (`0.00063`), so the residual is reported rather than hidden.
- Occlusion is fast and stable but not additive; it is retained as a timeout
  fallback and diagnostic, not as a substitute for Shapley values.
- Detector, behavioural and graph explanation surfaces preserved their input
  rankings and summary top factors across synthetic trials.

## Limitations

- All models and inputs are synthetic. These results describe explanation
  mechanics on these models, not production security data.
- Exact Shapley is affordable only because the models have six features. At
  production width, KernelSHAP or Integrated Gradients would be the practical
  methods and their sampling error would matter.
- Stability and fidelity are model-behaviour measurements. They do not show
  that a human reviewer found an explanation useful, and they do not identify
  a causal driver.
- The detector, behavioural and graph surfaces rank structured synthetic
  evidence. Their contribution rankings are definitional, not independent
  evidence that the underlying risk score is correct.
- Timing is single-process wall-clock on the experiment host and varies with
  machine load; it is excluded from the reproducibility digest.
- No result here grants, denies or changes a permission. Every explanation is
  advisory and has `authorization_effect="none"`.

## Reproduction

```bash
python -m ml_engine.explainable_ai.experiment \
  --config ml_engine/configs/explainable_ai_v1.json
```

Local runs write to `ml_engine/experiments/` (git-ignored). The committed
snapshot above is the measured output of this command.
