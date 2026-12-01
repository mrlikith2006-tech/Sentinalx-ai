# Hybrid detector v1: measured comparative evaluation

**Advisory research only.** The hybrid detector and every candidate in this report are defensive review signals. No result grants, denies or changes a permission. Devin's authorization engine and the gateway policy path remain independent.

## Protocol

- Dataset: the project-authored `synthetic-security-events` corpus, version `1.0.0`, 72 records, exact 48/12/12 group-isolated split.
- The ensemble configuration was pre-registered in `hybrid_v1.json`; weights and thresholds were not tuned on validation or test.
- Validation ranks candidates by macro-F1, then UNKNOWN rate, then accuracy, then candidate id. Test metrics are descriptive and are not used for selection.
- The statistical anomaly detector was fit on training text only and never reads labels, groups or synthetic metadata.
- The contextual detector accepts only explicitly signed and fresh context. No verified context was available for this corpus.

## Data and configuration

| Field | Value |
|---|---|
| Dataset | synthetic-security-events |
| Dataset version | 1.0.0 |
| Content hash | sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f |
| Config version | 1.0.0 |
| Config fingerprint | sha256:9c395acbc05044680d3c16ce2bb46f53dc1cebce86f8f97560c53888a4e21f99 |
| Ensemble id | hybrid-security-v1 |
| Configured weights | rule_keyword=0.15, traditional_ml=0.25, transformer=0.35, statistical_anomaly=0.15, verified_context=0.1 |
| Minimum coverage | 0.65 |
| Thresholds | BENIGN<0.35, SUSPICIOUS>=0.35, HIGH_RISK>=0.75 |

## Detector execution

| Detector | Kind | Execution mode | Live inference | Signal statuses | Note |
|---|---|---|---|---|---|
| rule_keyword | rule_based | live | True | ok=12 | Live deterministic rules over normalized text. |
| traditional_ml | traditional_ml | replayed | False | ok=12 | Frozen baseline predictions replayed from a saved experiment; not live scikit-learn inference. |
| transformer | transformer | live | True | ok=12 | Live calibrated modernbert-base artifact (sha256:92b34d06f549cae12c503aef0031289c8587fb51a308d5b40b26c40e0c5c1908); validation metrics are optimistic because calibration used the validation split. |
| statistical_anomaly | statistical_anomaly | live | True | ok=12 | Fit on 48 training texts only; no labels or metadata. |
| verified_context | verified_context | live | True | unavailable=12 | No verified context supplied; explicit unavailable signal. |

## Validation leaderboard

| Rank | Candidate | Macro-F1 | Accuracy | UNKNOWN | Selective acc. | False BENIGN on HIGH_RISK |
|---|---|---|---|---|---|---|
| 1 | single:transformer | 0.9143 | 0.9167 | 0.2500 | 1.0000 | 0 |
| 2 | single:traditional_ml | 0.7818 | 0.7500 | 0.1667 | 0.7000 | 0 |
| 3 | individual:transformer | 0.7000 | 0.8333 | 0.0000 | 0.8333 | 0 |
| 4 | individual:traditional_ml | 0.5032 | 0.5833 | 0.0000 | 0.5833 | 0 |
| 5 | ablation:without_verified_context | 0.1769 | 0.2500 | 0.9167 | 1.0000 | 0 |
| 6 | hybrid:full | 0.1769 | 0.2500 | 0.9167 | 1.0000 | 0 |
| 7 | individual:rule_keyword | 0.1250 | 0.3333 | 0.0000 | 0.3333 | 0 |
| 8 | individual:statistical_anomaly | 0.0714 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 9 | single:statistical_anomaly | 0.0714 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 10 | ablation:without_rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 11 | ablation:without_statistical_anomaly | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 12 | ablation:without_traditional_ml | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 13 | ablation:without_transformer | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 14 | individual:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 15 | single:rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 16 | single:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |

## Test leaderboard (descriptive only)

| Rank | Candidate | Macro-F1 | Accuracy | UNKNOWN | Selective acc. | False BENIGN on HIGH_RISK |
|---|---|---|---|---|---|---|
| 1 | single:traditional_ml | 0.5278 | 0.5000 | 0.0833 | 0.4545 | 0 |
| 2 | individual:traditional_ml | 0.3500 | 0.4167 | 0.0000 | 0.4167 | 0 |
| 3 | individual:transformer | 0.3197 | 0.4167 | 0.0000 | 0.4167 | 0 |
| 4 | single:transformer | 0.2614 | 0.3333 | 0.2500 | 0.4444 | 0 |
| 5 | individual:rule_keyword | 0.1250 | 0.3333 | 0.0000 | 0.3333 | 0 |
| 6 | individual:statistical_anomaly | 0.1250 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 7 | single:statistical_anomaly | 0.1250 | 0.1667 | 0.0000 | 0.1667 | 4 |
| 8 | ablation:without_rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 9 | ablation:without_statistical_anomaly | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 10 | ablation:without_traditional_ml | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 11 | ablation:without_transformer | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 12 | ablation:without_verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 13 | hybrid:full | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 14 | individual:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 15 | single:rule_keyword | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |
| 16 | single:verified_context | 0.0714 | 0.1667 | 1.0000 | n/a | 0 |

## Individual detectors versus the full hybrid

| Split | Detector | Individual macro-F1 | Hybrid macro-F1 | Delta | Individual false BENIGN on HIGH_RISK | Hybrid false BENIGN on HIGH_RISK | Hybrid wins/losses/ties |
|---|---|---|---|---|---|---|---|
| validation | rule_keyword | 0.1250 | 0.1769 | +0.0519 | 0 | 0 | 2/3/7 |
| validation | statistical_anomaly | 0.0714 | 0.1769 | +0.1055 | 4 | 0 | 3/2/7 |
| validation | traditional_ml | 0.5032 | 0.1769 | -0.3263 | 0 | 0 | 2/6/4 |
| validation | transformer | 0.7000 | 0.1769 | -0.5231 | 0 | 0 | 2/9/1 |
| validation | verified_context | 0.0714 | 0.1769 | +0.1055 | 0 | 0 | 1/0/11 |
| test | rule_keyword | 0.1250 | 0.0714 | -0.0536 | 0 | 0 | 2/4/6 |
| test | statistical_anomaly | 0.1250 | 0.0714 | -0.0536 | 4 | 0 | 2/2/8 |
| test | traditional_ml | 0.3500 | 0.0714 | -0.2786 | 0 | 0 | 2/5/5 |
| test | transformer | 0.3197 | 0.0714 | -0.2483 | 0 | 0 | 2/5/5 |
| test | verified_context | 0.0714 | 0.0714 | +0.0000 | 0 | 0 | 0/0/12 |

## Leave-one-out ablations

| Split | Withheld detector | Full macro-F1 | Ablated macro-F1 | Delta (full - ablated) | Ablated false BENIGN on HIGH_RISK |
|---|---|---|---|---|---|
| validation | rule_keyword | 0.1769 | 0.0714 | +0.1055 | 0 |
| validation | statistical_anomaly | 0.1769 | 0.0714 | +0.1055 | 0 |
| validation | traditional_ml | 0.1769 | 0.0714 | +0.1055 | 0 |
| validation | transformer | 0.1769 | 0.0714 | +0.1055 | 0 |
| validation | verified_context | 0.1769 | 0.1769 | +0.0000 | 0 |
| test | rule_keyword | 0.0714 | 0.0714 | +0.0000 | 0 |
| test | statistical_anomaly | 0.0714 | 0.0714 | +0.0000 | 0 |
| test | traditional_ml | 0.0714 | 0.0714 | +0.0000 | 0 |
| test | transformer | 0.0714 | 0.0714 | +0.0000 | 0 |
| test | verified_context | 0.0714 | 0.0714 | +0.0000 | 0 |

A positive delta means the full ensemble beat the ablated ensemble after withholding that detector's signal. A negative delta means withholding it helped. Withholding an already unavailable detector produces the same decision as the full ensemble.

## Full hybrid confusion matrix

**Validation**

| True \ Predicted | BENIGN | SUSPICIOUS | HIGH_RISK | UNKNOWN |
|---|---|---|---|---|
| BENIGN | 0 | 0 | 0 | 2 |
| SUSPICIOUS | 0 | 1 | 0 | 3 |
| HIGH_RISK | 0 | 0 | 0 | 4 |
| UNKNOWN | 0 | 0 | 0 | 2 |

**Test**

| True \ Predicted | BENIGN | SUSPICIOUS | HIGH_RISK | UNKNOWN |
|---|---|---|---|---|
| BENIGN | 0 | 0 | 0 | 2 |
| SUSPICIOUS | 0 | 0 | 0 | 4 |
| HIGH_RISK | 0 | 0 | 0 | 4 |
| UNKNOWN | 0 | 0 | 0 | 2 |

## Measured findings

- Full hybrid validation: macro-F1 0.1769, accuracy 0.2500, UNKNOWN rate 0.9167, mean evidence coverage 0.5358.
- On validation, the full hybrid never labeled a true HIGH_RISK record as BENIGN.
- The full hybrid abstained on 91.7% of validation records because confidence-weighted evidence coverage stayed below the pre-registered minimum coverage. The abstention is a measured threshold limitation, not a result of tuning on test.
- Validation selected `single:transformer` rather than the full hybrid. The held-out test split was not used for this selection.
- Best individual detector on validation: transformer (macro-F1 0.7000).
- Full hybrid test (descriptive): macro-F1 0.0714, accuracy 0.1667, UNKNOWN rate 1.0000, false BENIGN on true HIGH_RISK 0.
- On the 12-record test split, the full hybrid was worse than traditional_ml by 0.2786 macro-F1 (0.0714 versus 0.3500). This is a descriptive result, not a significance claim.
- Leave-one-out macro-F1 deltas on test (full minus ablated): rule_keyword +0.0000, statistical_anomaly +0.0000, traditional_ml +0.0000, transformer +0.0000, verified_context +0.0000.
- Ablations with exactly zero test delta: rule_keyword, statistical_anomaly, traditional_ml, transformer, verified_context. A zero delta means the detector supplied no usable evidence or its removal did not change any decision.

## Selection lock

Validation selected `single:transformer`. Test metrics were excluded from selection.

## Limitations

- The approved dataset is 72 synthetic template records; results do not establish real-world detection performance.
- Validation and test splits contain 12 records each. One changed record moves accuracy by about 0.083 and macro-F1 by a similar order; no confidence interval is claimed.
- The transformer's temperature calibration and out-of-distribution thresholds were fit on the 12-record validation split, so transformer validation metrics are optimistic.
- Traditional-ML signals are replayed from frozen baseline predictions rather than produced by live scikit-learn inference on this host; the report labels them as replayed.
- No verified contextual-metadata source exists for the synthetic corpus. The contextual detector reports unavailable for every record, and no synthetic surrogate context was invented.
- The statistical anomaly detector is an uncalibrated distance transform over seven text statistics fit on training text only; its fixed 0.65 reliability is a defensive heuristic.
- The ensemble weights, taxonomy risk map, thresholds and uncertainty policy are pre-registered experimental defaults. They have not been scientifically validated.
- The held-out test split is descriptive only and was not used to select, tune or calibrate the ensemble or any candidate.
- All outputs are advisory. No result grants, denies or changes a permission, and the hybrid detector does not replace Devin's authorization engine or the gateway policy path.

## Reproduction

```powershell
$env:PYTHONPATH = "<repository root>"
python -m ml_engine.threat_detection.hybrid_evaluation --config ml_engine/configs/hybrid_v1.json --transformer-artifact <validation-selected transformer artifact> --baseline-predictions-dir <baseline predictions directory> --output <new experiment directory>
```

Generated evidence is stored next to this report in `run.json`, `selection.json`, `selection.lock` and `predictions.jsonl`.
