# Transformer threat-classification experiment

- Experiment: `transformer-v1` v1.0.0
- Run: `transformer-v1-20261201T152139Z-aaafd37b`
- Config hash: `sha256:aaafd37bd9f4578985c6780e8ca5bd2cfa03997f175bf11715d4e773793b0418`
- Dataset: `synthetic-security-events` v1.0.0
- Dataset content hash: `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Started: 2026-12-01T15:21:39.750935+00:00
- Completed: 2026-12-01T15:23:50.904615+00:00
- Status: experimental, CPU-only, advisory output only

## Protocol

The approved 72-record synthetic security-event corpus is split by the Phase 3 group-stratified splitter into 48 train, 12 validation and 12 test records. Record and group identifiers match the frozen baseline run; the test split is evaluated once after selection.

- Multi-class single-label classification over six defensive categories.
- Identical fine-tuning policy for every candidate: partial encoder freezing (50% of the lowest layers plus embeddings), 8 maximum epochs, batch size 8, learning rate 5e-05, balanced class weights, early stopping patience 3.
- Temperature scaling is fit on validation logits only. OOD thresholds are empirical validation quantiles at 0.95.
- The prompt-injection review threshold is selected on validation probabilities for `SUSPICIOUS_INPUT` and is a triage cutoff, not an authorization rule.
- Selection policy: Highest validation macro-F1; tie-break lowest validation log loss after temperature calibration; then lexicographic model_id. The held-out test split is excluded from selection, early stopping and calibration.

## Environment

- `accelerate`: 1.16.0
- `git_commit`: 5af657e49d694ae289efc9eb6d007a2a2a65cf96
- `git_dirty`: true
- `numpy`: 2.4.6
- `peft`: 0.22.0
- `platform`: Windows-10-10.0.26300-SP0
- `pydantic`: 2.14.4
- `python`: 3.11.9
- `safetensors`: 0.8.0
- `scipy`: 1.17.1
- `sentencepiece`: 0.2.3
- `tokenizers`: 0.23.3
- `torch`: 2.15.0+cpu
- `transformers`: 5.24.1

## Candidate selection

Licence, revision, architecture and download size were read from the public Hugging Face model API on 2026-12-01. A licence identifier is not legal clearance.

| Model | Base model | Revision | Architecture | Licence | Params (M) | Layers | Weights (MB) |
|---|---|---|---|---|---:|---:|---:|
| `distilbert-base-uncased` | `distilbert/distilbert-base-uncased` | `12040accade4` | `distilbert` | `apache-2.0` | 66.99 | 6 | 255.5 |
| `bert-base-uncased` | `google-bert/bert-base-uncased` | `86b5e0934494` | `bert` | `apache-2.0` | 110.11 | 12 | 420.0 |
| `roberta-base` | `FacebookAI/roberta-base` | `e2da8e2f811d` | `roberta` | `mit` | 124.70 | 12 | 475.7 |
| `deberta-v3-base` | `microsoft/deberta-v3-base` | `8ccc9b6f3619` | `deberta-v2` | `mit` | 184.00 | 12 | 354.0 |
| `modernbert-base` | `answerdotai/ModernBERT-base` | `8949b909ec90` | `modernbert` | `apache-2.0` | 149.66 | 22 | 570.9 |

## Validation results

| Model | Accuracy | Macro-F1 | Log loss | ECE | Temperature | Epochs | Train s | Artifact MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `distilbert-base-uncased` | 0.7500 | 0.7556 | 0.4929 | 0.2183 | 0.7165 | 8 | 7.9 | 256.1 |
| `bert-base-uncased` | 0.7500 | 0.7444 | 1.0510 | 0.2405 | 0.7081 | 8 | 16.2 | 418.4 |
| `roberta-base` | 0.9167 | 0.9111 | 0.2708 | 0.1191 | 0.7947 | 8 | 16.6 | 479.0 |
| `deberta-v3-base` | 0.6667 | 0.5619 | 0.8296 | 0.3124 | 0.3166 | 8 | 36.7 | 711.5 |
| `modernbert-base` | 0.9167 | 0.9111 | 0.0961 | 0.0658 | 0.1413 | 8 | 20.1 | 574.2 |

Validation selection: **`modernbert-base`**. The ranking and its tie-break rule are in `leaderboard.md`, `selection.json` and the hashed `selection.lock`.

## Held-out test results

| Model | Accuracy | Macro-F1 | PR-AUC | ROC-AUC | Log loss | ECE |
|---|---:|---:|---:|---:|---:|---:|
| `distilbert-base-uncased` | 0.5833 | 0.5278 | 0.7750 | 0.9167 | 1.2812 | 0.4367 |
| `bert-base-uncased` | 0.5000 | 0.4352 | 0.6999 | 0.8333 | 1.5311 | 0.2795 |
| `roberta-base` | 0.5833 | 0.5389 | 0.6852 | 0.8583 | 1.4630 | 0.2576 |
| `deberta-v3-base` | 0.3333 | 0.2698 | 0.7198 | 0.8417 | 1.3752 | 0.3508 |
| `modernbert-base` | 0.3333 | 0.2444 | 0.5169 | 0.8083 | 9.4922 | 0.6135 |

These values are descriptive. The test split contains 12 records, two per class, and was not used for selection, early stopping, calibration or OOD thresholds.

## Baseline comparison

The executed baseline protocol is in `ml_engine/docs/reports/baseline_v1/`. Both selected models were chosen on validation data only.

| Split | Metric | Baseline selected | Transformer selected | Delta |
|---|---|---:|---:|---:|
| validation | accuracy | 0.5833 | 0.9167 | 0.3333 |
| validation | f1_macro | 0.5667 | 0.9111 | 0.3444 |
| validation | pr_auc_macro | 0.7694 | 1.0000 | 0.2306 |
| validation | roc_auc_macro | 0.9250 | 1.0000 | 0.0750 |
| validation | log_loss | 0.8605 | 0.0961 | -0.7644 |
| validation | calibration_ece_top_label | 0.1184 | 0.0658 | -0.0526 |
| test | accuracy | 0.4167 | 0.3333 | -0.0833 |
| test | f1_macro | 0.3730 | 0.2444 | -0.1286 |
| test | pr_auc_macro | 0.5583 | 0.5169 | -0.0415 |
| test | roc_auc_macro | 0.7917 | 0.8083 | 0.0167 |
| test | log_loss | 1.5628 | 9.4922 | 7.9294 |
| test | calibration_ece_top_label | 0.3206 | 0.6135 | 0.2929 |

The highest baseline test macro-F1 was 0.4444 from `rule-keyword-tfidf`. That fact was observed after the baseline selection lock and is reported only as documented selection instability.

## Compute cost

| Model | Total params | Trainable | Train s | Epochs | Steps | Weights MB | Artifact MB | Inference batch ms | Peak WS MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `distilbert-base-uncased` | 66,958,086 | 21,858,822 | 7.9 | 8 | 48 | 255.5 | 256.1 | 40.864 | n/a |
| `bert-base-uncased` | 109,486,854 | 43,122,438 | 16.2 | 8 | 48 | 420.0 | 418.4 | 100.575 | n/a |
| `roberta-base` | 124,650,246 | 43,122,438 | 16.6 | 8 | 48 | 475.7 | 479.0 | 101.625 | n/a |
| `deberta-v3-base` | 184,426,758 | 43,517,190 | 36.7 | 8 | 48 | 354.0 | 711.5 | 186.490 | n/a |
| `modernbert-base` | 149,609,478 | 55,761,414 | 20.1 | 8 | 48 | 570.9 | 574.2 | 137.367 | n/a |

## Limitations

- The approved dataset is 72 project-authored synthetic template records; results do not establish real-world detection performance.
- The held-out test split contains 12 records, two per class. One error changes accuracy by about 0.083 and no confidence interval is claimed.
- Fine-tuning used a CPU-only runtime; latency and compute measurements describe this host and are not production service benchmarks.
- Temperature calibration and out-of-distribution thresholds were fit on 12 validation records, so both are correspondingly uncertain.
- The synthetic corpus is balanced by construction; deployment class prevalence and adversarial drift are not represented.
- Pretrained licence identifiers were read from upstream model metadata and are not a legal clearance for redistribution or commercial use.
- The transformers were pretrained on general web text, not on approved security telemetry. Transfer may encode irrelevant or biased patterns.
- Transformer predictions are advisory signals only. They must never independently authorize, deny or replace gateway policy enforcement.

## Reproduction

```text
python -m ml_engine.models.transformer.cli \
  --output ml_engine/experiments \
  --registry ml_engine/models/transformer_registry.json
```

The run artifacts, checkpoints and local registry are generated outputs and are not committed. Only the measured snapshot under `ml_engine/docs/reports/transformer_v1/` is committed.
