# Advisory hybrid security detector

**Advisory research only.** The hybrid detector combines independent defensive
review signals. No result grants, denies or changes a permission. Devin's
authorization engine and the gateway policy path remain independent and are
never replaced by this component. Every assessment declares
`advisory_only=true` and `authorization_effect="none"`.

## Scope

The detector merges five evidence families:

| Detector kind | Purpose | Implementation |
|---|---|---|
| `rule_based` | Transparent keyword and regex evidence over normalized text | `RuleKeywordDetector` |
| `traditional_ml` | Frozen or live TF-IDF/structural classifier | `TraditionalMlDetector` |
| `transformer` | Calibrated six-class transformer classifier | `TransformerDetector` |
| `statistical_anomaly` | Label-free robust text-statistic distance | `StatisticalAnomalyDetector` |
| `verified_context` | Explicitly signed, fresh contextual metadata | `VerifiedContextDetector` |

The implementation lives in `ml_engine/threat_detection/`:

- `hybrid_contracts.py` — typed signals, configuration, aggregation contracts,
  fingerprinting and central-risk export.
- `hybrid_adapters.py` — detector protocol and the five adapters.
- `hybrid_detector.py` — execution, availability, fallback and aggregation.
- `hybrid_evaluation.py` — comparative evaluation and evidence generation.

The canonical configuration is
[`../configs/hybrid_v1.json`](../configs/hybrid_v1.json).

## Contracts

`HybridInput` carries only request-scoped data: text, optional verified context,
optional correlation identifiers and the tenant/organization identifiers. It
never accepts a caller-supplied risk score or permission claim.

`DetectorSignal` is the standardized evidence unit. A signal contains the
detector id and kind, an explicit status (`ok`, `unavailable`, `timeout`,
`error`), an optional risk score, confidence, label, explanation, evidence
metadata and its execution mode (`live`, `replayed`, `none`). Missing evidence
is represented by a non-`ok` status. It is never encoded as a benign score.

`HybridAssessment` is the final advisory result. It includes the aggregate
score and label, coverage, uncertainty, contributions, disagreements, per-slot
signals and health metadata. The allowed labels are exactly `BENIGN`,
`SUSPICIOUS`, `HIGH_RISK` and `UNKNOWN`.

## Aggregation

Each configured detector has a pre-registered weight. The aggregate is
confidence-weighted:

```text
effective_weight_i = configured_weight_i * detector_confidence_i
coverage           = sum(effective_weight_i) / sum(configured_weight_i)
score              = sum(effective_weight_i * risk_i) / sum(effective_weight_i)
```

Only `ok` signals with finite risk and confidence participate. A missing,
failed, timed-out or unavailable detector reduces coverage instead of
contributing a zero-risk vote.

`hybrid_v1` weights are:

| Detector | Weight |
|---|---:|
| `rule_keyword` | 0.15 |
| `traditional_ml` | 0.25 |
| `transformer` | 0.35 |
| `statistical_anomaly` | 0.15 |
| `verified_context` | 0.10 |

The evidence floor is `min_coverage = 0.65`. Below it, the assessment is
`UNKNOWN` regardless of the partial score. Thresholds are `BENIGN<0.35`,
`SUSPICIOUS>=0.35` and `HIGH_RISK>=0.75`; `UNKNOWN` is reserved for abstention.

Configuration is fingerprinted with canonical JSON and SHA-256. Loading checks
the schema version, unique detector ids, weight bounds, threshold ordering and
the advisory flags before the detector is constructed. The canonical v1
fingerprint is:

```text
sha256:9c395acbc05044680d3c16ce2bb46f53dc1cebce86f8f97560c53888a4e21f99
```

## Availability and fallback

- Each slot has a timeout and an optional registered fallback detector.
- A fallback signal is accepted only when its confidence is reduced by the
  configured penalty and its evidence records the fallback source.
- Consecutive failures open a circuit breaker for the configured cooldown.
  While open, the slot returns an explicit `unavailable` signal with the
  cooldown deadline.
- Timeouts, exceptions and missing registrations are converted into explicit
  non-`ok` signals. They are never silently converted into `BENIGN`.
- `health()` reports configured and registered-but-unconfigured detectors,
  including call counts, last status, latency and the last error.

## Uncertainty and disagreement

The aggregate uncertainty combines four normalized components:

| Component | Default weight | Meaning |
|---|---:|---|
| Coverage deficit | 0.40 | How much configured evidence is missing |
| Disagreement | 0.25 | Spread between confident detector risks |
| Label ambiguity | 0.20 | Distance from the decision thresholds |
| Unknown share | 0.15 | Fraction of detectors returning `UNKNOWN` |

High uncertainty, severe disagreement or extreme label disagreement produces
`UNKNOWN` according to the pre-registered policy. The complete component
breakdown is retained in the assessment for review.

## Central-risk export

The only export is `to_central_risk_observation()`. It emits a single advisory
`threat` observation with the aggregate score and explanation. It emits no
observation when:

- the assessment is `UNKNOWN`;
- coverage is below the configured floor;
- confidence or score is non-finite or zero;
- the detector is not advisory.

The export cannot mutate permissions and contains no authorization decision.

## Measured results

Run `hybrid-v1-20261201T154500Z-measured` evaluated the pre-registered
configuration on the frozen 48/12/12 synthetic split. The transformer artifact
was the validation-selected `modernbert-base`; traditional-ML signals were
replayed from the frozen `svm-tfidf` predictions because live scikit-learn
artifact loading is blocked on this host.

| Candidate | Split | Macro-F1 | Accuracy | UNKNOWN rate |
|---|---|---:|---:|---:|
| `hybrid:full` | validation | 0.1769 | 0.2500 | 0.9167 |
| `hybrid:full` | test (descriptive) | 0.0714 | 0.1667 | 1.0000 |
| `single:transformer` | validation | 0.9143 | 0.9167 | 0.2500 |
| `single:transformer` | test (descriptive) | 0.2614 | 0.3333 | 0.2500 |
| `single:traditional_ml` | test (descriptive) | 0.5278 | 0.5000 | 0.0833 |

Mean full-hybrid validation coverage was `0.5358`, below the pre-registered
`0.65` floor. The ensemble therefore abstained on 91.7% of validation records
and 100% of test records. This is a measured threshold limitation, not a result
of tuning: the weights, floor and thresholds were fixed before evaluation and
were not adjusted after test results were seen.

Validation ranking selected `single:transformer`, not the full hybrid. The
selection lock was written before test evaluation. On validation, the full
hybrid never labeled a true `HIGH_RISK` record as `BENIGN`; its abstention
behavior traded coverage for that conservative property.

Supporting evidence is committed in
[`reports/hybrid_v1/`](reports/hybrid_v1/README.md), including the run
report, leaderboard, selection lock, predictions and configuration snapshot.

## Selection outcome

- Validation-selected candidate: `single:transformer`.
- Selected validation macro-F1: `0.9143`, UNKNOWN rate `0.2500`.
- Selection lock:
  `sha256:6a454bb89d2061611efe236477f5a10d28fcadc8c95b0a979e3e1a13d886f370`.
- Full hybrid was not selected because its validation macro-F1 was `0.1769`
  and its coverage stayed below the pre-registered floor.

The selection is a protocol result on a small synthetic corpus. It does not
establish production detection performance and does not authorize deployment.

## Limitations

- The corpus contains 72 synthetic template records; validation and test each
  contain 12. One changed record moves accuracy by about 0.083.
- Transformer calibration and OOD thresholds were fit on the same 12-record
  validation split used for selection, so transformer validation metrics are
  optimistic.
- Traditional-ML evidence is replayed from saved predictions on this host.
- No signed contextual metadata exists for the corpus; `verified_context`
  reports `unavailable` for every record and no surrogate was invented.
- The statistical anomaly score is an uncalibrated distance transform over
  seven text statistics; its reliability value is a defensive heuristic.
- Weights, thresholds, uncertainty policy and the taxonomy risk map are
  pre-registered experimental defaults, not validated policy.
- Test metrics are descriptive only and were not used to select, tune or
  calibrate anything.
- All outputs are advisory and none grant, deny or change a permission.

## Reproduction

```powershell
$env:PYTHONPATH = "<repository root>"
python -m ml_engine.threat_detection.hybrid_evaluation `
  --config ml_engine/configs/hybrid_v1.json `
  --transformer-artifact <validation-selected transformer artifact> `
  --baseline-predictions-dir <baseline predictions directory> `
  --output <new experiment directory>
```

The evaluator writes `report.md`, `leaderboard.md`, `run.json`,
`selection.json`, `selection.lock` and `predictions.jsonl`. The committed
snapshot is the measured evidence for this document, not a production
validation package.
