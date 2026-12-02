# Adaptive learning v1 measured evidence

This directory is a compact snapshot of the synthetic adaptation study. It is
evidence for [`../../adaptive_learning.md`](../../adaptive_learning.md), not a
production validation package. Every result is advisory and has
`authorization_effect="none"`.

- Run: `adaptive-learning-v1-20261201T165740Z`
- Reproducibility digest:
  `sha256:8cd22d2dcb5f4e1424957751d7788c18244bd0379aa6a4bcaa98b137b884e9b0`
- Seed 7, 3600 samples, 8 features (4 informative), 3 classes, onset at sample 2160
- Reference window 1200, batches of 100, confirmation over 2 windows
- Environment: Python 3.11.9, NumPy 1.26.4, Windows 10
- Wall-clock duration: 17.6 s
- Two consecutive runs of the same configuration produced this digest; timing
  fields vary and are excluded from it.

| File | Contents |
|---|---|
| `report.md` | Protocol, per-technique delay and false alarms, static-vs-adaptive comparison, monitor conclusions, findings and limitations. |
| `run.json` | Full recorded run: configuration, detector results, batch-level metrics, lifecycle history and limitations. |
| `config.json` | The experiment configuration extracted from the run. |

## Headline measurements

- Stable stream: 0 false-alarm episodes for all five techniques.
- Abrupt covariate shift: KS/PSI/JS alarmed at 40 samples, ADWIN at 58,
  Page-Hinkley at 120.
- Gradual covariate shift: PSI 140, KS 240, JS 340, Page-Hinkley 444 samples;
  ADWIN did not detect it at this configuration.
- Concept drift (labels swapped, inputs unchanged): no feature-space technique
  alarmed; the labelled conditional gate confirmed it at sample 2400.
- Covariate shift produced 0 confirmed-concept windows out of 24 evaluations;
  no candidate was trained or promoted.
- Concept drift produced 1 promotion at sample 2900. Post-promotion accuracy
  was 0.7200 against 0.6300 for the static model (29.6% gap closure), with no
  full recovery to within 2 points of the 0.9344 pre-drift baseline.
- Label-prior shift was classified as statistical drift only (14 windows), with
  no promotion.

## Reproduction

```bash
python -m ml_engine.adaptive_learning.experiment
```

Local runs write to `ml_engine/experiments/` (git-ignored). The expected digest
for the default configuration is the one above.

## Limitations

See the Limitations section of [`../../adaptive_learning.md`](../../adaptive_learning.md)
and of `report.md`. Synthetic class-conditional data, labels assumed to arrive
with the window, an in-memory study approver, and a fixed-epoch linear reference
learner; no production authorization behaviour is exercised or changed.
