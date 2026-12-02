# Adaptive security intelligence: measured adaptation study

All results below were produced by `ml_engine.adaptive_learning.experiment` on synthetic data. They measure the framework; they do not establish production detection quality.

## Protocol

- Seed `7`, 3600 samples, 8 features (4 informative), 3 classes.
- Reference window 1200 samples; batches of 100; ground-truth onset at sample 2160.
- Every alarm rule aggregates the same eight univariate feature tests and fires when at least 3 features drift (one shared rule across techniques).
- Static and adaptive models start from the same lifecycle-approved champion and are scored on identical batches. The adaptive model may retrain only after the monitor confirms concept drift, and each promotion requires a simulated independent approval.

Reproducibility digest: `sha256:8cd22d2dcb5f4e1424957751d7788c18244bd0379aa6a4bcaa98b137b884e9b0`
Wall-clock duration: 17.6s

## Drift detection delay and false alarms

### `stable`

| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |
|---|---:|---:|---:|---:|
| `adwin` | n/a | n/a | 0 | 114.39 |
| `page_hinkley` | n/a | n/a | 0 | 15.56 |
| `kolmogorov_smirnov` | n/a | n/a | 0 | 390.05 |
| `population_stability_index` | n/a | n/a | 0 | 730.22 |
| `jensen_shannon` | n/a | n/a | 0 | 523.11 |

### `covariate_abrupt`

| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |
|---|---:|---:|---:|---:|
| `adwin` | 2218 | 58 | 0 | 36.26 |
| `page_hinkley` | 2280 | 120 | 0 | 4.43 |
| `kolmogorov_smirnov` | 2200 | 40 | 0 | 197.55 |
| `population_stability_index` | 2200 | 40 | 0 | 270.13 |
| `jensen_shannon` | 2200 | 40 | 0 | 272.61 |

### `covariate_gradual`

| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |
|---|---:|---:|---:|---:|
| `adwin` | n/a | n/a | 0 | 37.26 |
| `page_hinkley` | 2604 | 444 | 0 | 4.89 |
| `kolmogorov_smirnov` | 2400 | 240 | 0 | 182.85 |
| `population_stability_index` | 2300 | 140 | 0 | 276.68 |
| `jensen_shannon` | 2500 | 340 | 0 | 302.93 |

### `concept_abrupt`

| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |
|---|---:|---:|---:|---:|
| `adwin` | n/a | n/a | 0 | 36.60 |
| `page_hinkley` | n/a | n/a | 0 | 4.47 |
| `kolmogorov_smirnov` | n/a | n/a | 0 | 197.02 |
| `population_stability_index` | n/a | n/a | 0 | 266.10 |
| `jensen_shannon` | n/a | n/a | 0 | 267.33 |

### `label_shift`

| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |
|---|---:|---:|---:|---:|
| `adwin` | n/a | n/a | 0 | 99.86 |
| `page_hinkley` | n/a | n/a | 0 | 14.72 |
| `kolmogorov_smirnov` | 2300 | 140 | 0 | 405.08 |
| `population_stability_index` | 2300 | 140 | 0 | 627.19 |
| `jensen_shannon` | 2900 | 740 | 0 | 664.35 |

## Static versus adaptive

| Scenario | Policy | Pre-drift acc. | Post-drift acc. | Post-drift macro-F1 | Post-promotion acc. | Recovery after onset (samples) | Promotions |
|---|---|---:|---:|---:|---:|---:|---:|
| `stable` | static | 0.9279 | n/a | n/a | n/a | n/a | 0 |
| `stable` | adaptive | 0.9279 | n/a | n/a | n/a | n/a | 0 |
| `covariate_abrupt` | static | 0.9344 | 0.8920 | 0.8900 | n/a | n/a | 0 |
| `covariate_abrupt` | adaptive | 0.9344 | 0.8920 | 0.8900 | n/a | n/a | 0 |
| `concept_abrupt` | static | 0.9344 | 0.6300 | 0.5353 | n/a | n/a | 0 |
| `concept_abrupt` | adaptive | 0.9344 | 0.6787 | 0.5499 | 0.7200 | n/a | 1 |
| `label_shift` | static | 0.9344 | 0.9547 | 0.9025 | n/a | n/a | 0 |
| `label_shift` | adaptive | 0.9344 | 0.9547 | 0.9025 | n/a | n/a | 0 |

## Monitor conclusions (adaptive runs)

- `stable`: stable=24; first confirmed-concept window at sample n/a.
- `covariate_abrupt`: stable=9, statistical_data_drift=9, unconfirmed_model_degradation=6; first confirmed-concept window at sample n/a.
- `concept_abrupt`: confirmed_concept_drift=6, stable=17, unconfirmed_model_degradation=1; first confirmed-concept window at sample 2400.
- `label_shift`: stable=10, statistical_data_drift=14; first confirmed-concept window at sample n/a.

## Findings

- On the 3600-sample stable stream, 5 of 5 techniques produced no false-alarm episode.
- `covariate_abrupt`: fastest detection was kolmogorov_smirnov at 40 samples after onset; detected by 5/5 techniques.
- `covariate_gradual`: fastest detection was population_stability_index at 140 samples after onset; detected by 4/5 techniques.
- `concept_abrupt`: 0/5 feature-space techniques raised an alarm, which is the expected result: the labels swap while the inputs do not move. Only labelled performance plus the conditional true-label-probability gate can confirm this drift.
- `label_shift`: 3/5 feature-space techniques alarmed because changing the class prior moves the feature mixture. That is marginal drift, not concept drift, and the monitor must not promote on it.
- `stable`: static and adaptive metrics are identical and both recorded 0 promotion(s), so monitoring did not cause unnecessary retraining.
- `covariate_abrupt`: static post-drift accuracy 0.8920, adaptive post-promotion accuracy n/a (gap closure n/a); adaptive full-recovery delay n/a samples, static n/a.
- `covariate_abrupt`: 0 confirmed-concept window(s) after the conditional gate. The monitor reported statistical data drift and unconfirmed degradation, so no candidate was trained or promoted.
- `concept_abrupt`: static post-drift accuracy 0.6300, adaptive post-promotion accuracy 0.7200 (gap closure 0.2956); adaptive full-recovery delay n/a samples, static n/a.
- `concept_abrupt`: 1 lifecycle promotion(s), each preceded by an independent evaluation and a separate approver identity.
- `label_shift`: static post-drift accuracy 0.9547, adaptive post-promotion accuracy n/a (gap closure n/a); adaptive full-recovery delay n/a samples, static n/a.

## Limitations

- The streams are synthetic class-conditional Gaussians. They test the mechanics of monitoring, confirmation, lifecycle and rollback; they do not represent attacker behaviour or real traffic.
- Labels are assumed to arrive in the same window as predictions. In production labels may lag by hours or days, which lengthens confirmation delay and weakens performance monitoring.
- The study approver is an in-memory reference adapter. It demonstrates binding and separation-of-duty checks, not a real human approval process.
- Detection delay for KS, PSI and JS is quantised by the 100-sample batch cadence; these techniques cannot alarm inside a batch.
- ADWIN here keeps an exact bounded window rather than the published exponential histogram, so its overhead is O(window) per update and is not representative of the O(log n) reference algorithm at high stream rates.
- Timing measurements are single-process wall clock on the experiment host and vary with machine load; they are excluded from the reproducibility digest.
- The concept-drift scenario swaps two class labels, a large and unambiguous change. Small, slow concept drift would take longer to confirm and may be missed at this sample size.
- The reference trainer is a fixed-epoch linear logistic model with no hyperparameter search. Recovery numbers reflect this learner, not the best achievable model.
- No adaptive threshold was promoted in this study; threshold recommendations were exercised only in unit tests, so no production threshold behaviour is claimed.
- The experiment uses 3600 samples per scenario; results are descriptive and no confidence intervals or significance claims about detector rankings are made.
- All outputs are advisory. Nothing in the study grants, denies or changes a permission, and adaptive thresholds cannot override authorization requirements.
