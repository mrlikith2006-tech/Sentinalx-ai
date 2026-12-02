# Adaptive security intelligence

Advisory drift detection, guarded adaptive thresholds and a controlled model
adaptation lifecycle for SentinelAI X.

Everything on this page is **research evidence**. No component here grants,
denies or changes a permission, replaces the gateway authorization path, or
promotes a model without an independent human approval decision. There is no
automatic path from untrusted runtime input to a production model or security
policy.

| Path | Contents |
|---|---|
| [`adaptive_learning/drift_detector.py`](../adaptive_learning/drift_detector.py) | Distribution monitoring, five drift techniques, drift events, statistical-vs-concept distinction. |
| [`adaptive_learning/adaptive_threshold.py`](../adaptive_learning/adaptive_threshold.py) | Guardrailed threshold recommendations, approval binding, revision history. |
| [`adaptive_learning/model_update.py`](../adaptive_learning/model_update.py) | Candidate training, independent evaluation, champion-challenger comparison, approval port, promotion, hash-chained version history. |
| [`adaptive_learning/rollback_manager.py`](../adaptive_learning/rollback_manager.py) | Fail-safe restore of a previously approved champion, with an approval gate and audit record. |
| [`adaptive_learning/experiment.py`](../adaptive_learning/experiment.py) | Reproducible synthetic distribution-shift study and report generation. |
| [`tests/test_adaptive_learning.py`](../tests/test_adaptive_learning.py) | 24 focused tests for detectors, guardrails, lifecycle, rollback, history integrity and determinism. |

## Controlled lifecycle

```
Monitoring
   -> Drift Detection          (statistical tests; unlabelled evidence only)
   -> Candidate Model Training (only from confirmed concept drift or an attributed request)
   -> Independent Evaluation   (disjoint data, no shared groups, pre-registered guards)
   -> Human Approval           (hash-bound decision, separate approver identity)
   -> Model Promotion          (recorded in an append-only hash-chained history)
   -> Continuous Monitoring    (baseline re-calibrated after promotion)
```

Failure at any stage leaves the champion unchanged. `ModelUpdateController` has
no force, skip or auto-approve method; the default approval gateway
(`DenyAllApprovalGateway`) never approves anything.

## Techniques and their assumptions

| Technique | Scope in this framework | Assumption / known limit |
|---|---|---|
| ADWIN | Streaming per-feature and confidence change detection with a Hoeffding cut. | The Hoeffding bound assumes inputs in `[0, 1]`; `update` rejects anything else. This implementation keeps an exact bounded window (O(window) per update), not the reference exponential histogram. |
| Page-Hinkley | Streaming cumulative-sum test with exponential forgetting, both directions. | Requires a pre-registered `delta`/`threshold`/`alpha`; the statistic is stationary only while `alpha < 1`. |
| Kolmogorov-Smirnov | Two-sample test on reference vs current window, per feature and for predictions/confidence. | Sensitive to sample size; a significant result is a distribution difference, not an effect-size statement. The p-value uses the Kolmogorov limiting series with a small-sample correction. |
| Population Stability Index | Quantile-binned reference support, per feature, prediction labels and performance channels. | Binning and the `epsilon` floor affect the value; PSI is not a significance test and its thresholds are conventions. |
| Jensen-Shannon divergence | Same binned channels as PSI, reported in bits. | Bounded in `[0, 1]` for base-2 divergence; sensitive to bin count. |

Thresholds are configuration (`MonitoringConfig.thresholds`), not constants in
the code: ADWIN `delta`/window, Page-Hinkley `delta`/`threshold`/`alpha`,
KS `alpha`, PSI bins/warning/drift, JS bins/warning/drift and the
performance-monitoring policy are all versioned and fingerprintable.

## Statistical data drift vs confirmed concept drift

This is enforced structurally, not by naming:

1. Unlabelled feature or prediction movement produces
   `STATISTICAL_DATA_DRIFT`. It is never reported as concept drift.
2. Labelled degradation requires a significantly lower accuracy (pooled
   two-proportion z-test at the configured alpha), a macro-F1 or accuracy drop
   beyond its floor, and at least `min_samples` labelled outcomes.
3. **Conditional drift** is required as well: the mean probability assigned to
   the ground-truth label must fall by at least
   `min_true_label_probability_drop`, and a KS test on the per-record true-label
   probability must be significant.
4. Confirmation requires the degradation to persist for
   `confirmation_windows` consecutive evaluations. Until then the conclusion is
   `UNCONFIRMED_MODEL_DEGRADATION`.

Only labelled window contents can confirm concept drift, so the monitor needs
`ground_truth_probability` on observations. Without it, confirmation is not
possible and the monitor fails safe by staying unconfirmed.

Drift reports are converted to a bounded event
(`ml.drift.detected`, schema `1.0`, `producer: "ml"`) that carries identifiers,
counts and the report hash — no raw records, features or prompts. The event
envelope follows the gateway contract fields but does not import backend
transport code.

## Adaptive thresholds

`AdaptiveThresholdController` optimises an operating point on a labelled window
against a pre-registered objective (maximise recall under a false-positive
budget, maximise F1, or minimise alerts at a minimum recall). Guardrails are
literal, not advisory settings:

- value bounds and a maximum single-revision step;
- a minimum labelled sample size;
- a cooldown in monitoring windows between applied changes;
- a minimum meaningful improvement.

`apply` requires an `ApprovalDecision` that targets `THRESHOLD_CHANGE`, binds the
recommendation digest, comes from a different person than the requester, and is
inside the decision TTL. The controller records every revision with its
approver and source (`initial`, `adaptive`, `rollback`). `affects_authorization`
is fixed `False`, and the controller has no field or method that can relax an
authorization requirement.

## Model updates, approval and rollback

- Evaluation is restricted to an `evaluation`-purpose dataset whose fingerprint
  differs from training and whose group identifiers do not overlap it.
- Champion-challenger comparison uses the same evaluation slice and pre-registered
  `EvaluationPolicy`; blocking reasons include insufficient macro-F1 gain, a
  false-positive or false-negative increase beyond policy, and a non-significant
  paired McNemar difference when significance is required.
- The approval request binds `artifact_hash` and `evaluation_hash` in a single
  `content_hash`. Changing the candidate after approval invalidates the decision.
- A new candidate clears the previous cycle's evaluation and approval request,
  and `request_approval` requires the evaluation hash recorded for the open
  cycle. An eligible evaluation of an older revision cannot carry a new
  candidate to review.
- `ModelVersionHistory` (JSON) is append-only and hash-chained; `verify_chain()`
  detects edited events.
- Rollback restores only the most recent retired champion and refuses if the
  source is no longer the champion. Automatic restore is **off by default**;
  without the explicit `allow_automatic_restore` setting an approval decision
  bound to the rollback evidence is required, and `required_approval` reports
  that rule rather than a narrower case. Rollback never promotes a candidate
  and never changes an authorization policy.
- A monitoring outage is recorded as a signal but never makes a restore
  eligible by itself: telemetry loss is not evidence of a worse model, so the
  decision needs an attributed manual rollback.

`InMemoryApprovalQueue` is a deterministic reference adapter for tests and the
study. It is not a production approval system; a deployment must implement the
`ApprovalGateway` port against the security approval service.

## Measured experiment

Command:

```bash
python -m ml_engine.adaptive_learning.experiment --config ml_engine/configs/adaptive_v1.json
```

The committed configuration is
[`configs/adaptive_v1.json`](../configs/adaptive_v1.json); omitting `--config`
uses the same values as code defaults. The run writes `run.json` and `report.md` under `ml_engine/experiments/`
(git-ignored). The committed snapshot is
[`reports/adaptive_v1/README.md`](reports/adaptive_v1/README.md), reproducibility
digest
`sha256:8cd22d2dcb5f4e1424957751d7788c18244bd0379aa6a4bcaa98b137b884e9b0`.
Two consecutive runs of the same configuration produced the same digest; only
timing fields differ and they are excluded from the digest.

Protocol: seed 7, 3600 samples, 8 features (4 informative, 4 noise), 3 classes,
1200-sample reference, 100-sample batches, ground-truth onset at sample 2160.
Every technique shares one alarm rule: at least 3 of 8 features must drift.
ADWIN is fed reference-range-rescaled `[0,1]` features. The adaptive model may
retrain only after confirmation, must wait for 500 post-confirmation samples,
and retrains on data from a 300-sample quarantine buffer before confirmation.
Each promotion required an independent evaluation and a separate simulated
approver.

### Detection delay and false alarms

| Scenario | ADWIN | Page-Hinkley | KS | PSI | JS |
|---|---:|---:|---:|---:|---:|
| stable, false-alarm episodes | 0 | 0 | 0 | 0 | 0 |
| covariate abrupt, delay (samples) | 58 | 120 | 40 | 40 | 40 |
| covariate gradual, delay | not detected | 444 | 240 | 140 | 340 |
| concept abrupt, delay | not detected | not detected | not detected | not detected | not detected |
| label shift, delay | not detected | not detected | 140 | 140 | 740 |

No technique raised a false alarm on the 3600-sample stable stream. On the
abrupt covariate shift, the three batch tests alarmed at the first batch
boundary after onset (40 samples); ADWIN alarmed after 58 and Page-Hinkley after
120. On the gradual shift, PSI was fastest at 140 samples, KS at 240,
JS at 340 and Page-Hinkley at 444; ADWIN missed it at this configuration.

Concept drift (labels 0 and 1 swapped, inputs unchanged) was invisible to all
feature-space techniques — the correct result. Label-prior shift moved the
feature marginals enough for KS, PSI and JS to alarm, which is marginal drift
and not concept drift.

Measured mean cost per operation in the committed run: Page-Hinkley
4.4–15.6 µs, ADWIN 36–114 µs, KS 183–405 µs, PSI 266–730 µs, JS 267–664 µs.
These are single-process wall-clock numbers on the experiment host. They vary
substantially between runs under machine load (an earlier run measured ADWIN at
36–46 µs on every scenario, a later one at 98–114 µs for two scenarios), so they
are descriptive only and are excluded from the reproducibility digest.

### Static versus adaptive

| Scenario | Policy | Pre-drift acc. | Post-drift acc. | Post-drift macro-F1 | Post-promotion acc. | Gap closure | Promotions |
|---|---|---:|---:|---:|---:|---:|---:|
| stable | static | 0.9279 | — | — | — | — | 0 |
| stable | adaptive | 0.9279 | — | — | — | — | 0 |
| covariate abrupt | static | 0.9344 | 0.8920 | 0.8900 | — | — | 0 |
| covariate abrupt | adaptive | 0.9344 | 0.8920 | 0.8900 | — | — | 0 |
| concept abrupt | static | 0.9344 | 0.6300 | 0.5353 | — | — | 0 |
| concept abrupt | adaptive | 0.9344 | 0.6787 | 0.5499 | 0.7200 | 0.2956 | 1 |
| label shift | static | 0.9344 | 0.9547 | 0.9025 | — | — | 0 |
| label shift | adaptive | 0.9344 | 0.9547 | 0.9025 | — | — | 0 |

Monitor conclusions on the adaptive runs:

| Scenario | Conclusions | First confirmed concept window |
|---|---|---|
| stable | 24 stable | — |
| covariate abrupt | 9 statistical, 9 stable, 6 unconfirmed degradation, **0 confirmed** | — |
| concept abrupt | 6 confirmed, 17 stable, 1 unconfirmed degradation | sample 2400 |
| label shift | 14 statistical, 10 stable, **0 confirmed** | — |

### What the numbers show

- The conditional gate prevented a covariate shift from being reported as
  confirmed concept drift (0 confirmed windows in 24 evaluations), so no
  retraining or promotion happened for a change that did not alter
  `P(y|x)`.
- Concept drift was confirmed at sample 2400, 240 samples after onset. A
  candidate was promoted at sample 2900, after the 500-sample post-confirmation
  wait and the approval gate. Post-promotion accuracy was 0.7200 against 0.6300
  for the static model, closing 29.6% of the baseline-to-static gap. It did
  **not** recover to within 2 percentage points of the pre-drift baseline
  (0.9344), so no full-recovery delay is claimed.
- Label-prior shift was reported as statistical drift and never confirmed as
  concept drift; accuracy actually rose with the new prior (0.9547).
- On the stable stream, monitoring caused no retraining and static/adaptive
  metrics were identical.
- The first retrain attempt in an earlier protocol revision was trained on
  stale pre-drift data and was blocked by independent evaluation. That finding
  is why the committed protocol quarantines data from before confirmation and
  waits for post-drift labels.

## Tests actually run

```bash
python -m pytest ml_engine/tests/test_adaptive_learning.py -q
# 24 passed
```

Coverage includes: KS/PSI/JS on identical and shifted samples, ADWIN's bounded
input contract and step detection, Page-Hinkley detection, the three drift
conclusions, bounded advisory drift events, threshold bounds/approval/cooldown,
training blocked without confirmed drift, promotion denied without a gateway
decision and on self-approval or wrong role, evaluation contamination rejection,
the full approval path, history tamper detection, rollback approval/staleness/
target rules, manual and automatic rollback approval, monitoring-outage refusal,
stale-evaluation refusal across cycles, committed-config fidelity and experiment
determinism for a fixed seed.

## Limitations

- **Synthetic only.** The streams are class-conditional Gaussians. They test
  mechanics and failure modes, not attacker behaviour or real traffic.
- **Label latency is not modelled.** Labelled outcomes arrive in the same window
  as predictions; real labels can lag by hours or days.
- **Approval is simulated.** The study approver is an in-memory adapter. No real
  human approval process, signature or identity provider is integrated.
- **Overlapping windows.** The performance z-test assumes independent samples,
  but the rolling 300-sample window is re-evaluated every 100 samples, so
  p-values are optimistic. The confirmation streak reduces, but does not
  eliminate, this effect.
- **Conditional gate scope.** True-label probability collapse distinguishes the
  two synthetic concepts tested here. A confidently wrong model in a new input
  region could also show a conditional shift; the gate is evidence, not proof.
- **Noise-only covariate shift.** The covariate scenarios shift the four
  non-predictive features, which limits model degradation. Real covariate shifts
  on predictive features can degrade a fixed model more, and the monitor's
  response to that case is not measured here.
- **Learner is a reference linear model.** Fixed-epoch logistic regression with
  no hyperparameter search; recovery numbers reflect this learner.
- **ADWIN overhead.** The exact-window implementation is O(window) per update
  and is not representative of the O(log n) reference algorithm at high rates.
- **No production wiring.** No background monitoring worker, database, model
  binary store or gateway scoring integration is included; history and threshold
  revisions are local JSON, and the study configuration is committed at
  `ml_engine/configs/adaptive_v1.json`.
- **Thresholds are not exercised in production.** Adaptive threshold
  recommendations and approvals were exercised only in unit tests; the study
  does not promote any threshold.
- **No significance claims about technique rankings.** One seed, 3600 samples
  per scenario, descriptive comparisons only.

All outputs remain advisory. Adaptive thresholds cannot override independent
authorization requirements, and no runtime input in this module can promote a
model or change a security policy without a separately recorded human decision.
