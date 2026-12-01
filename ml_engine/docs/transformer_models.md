# Transformer threat-classification experiment

**Advisory research only.** The transformer models in this document produce
review signals. No prediction grants, denies or changes a permission, and no
transformer replaces the gateway policy path or Devin's authorization engine.
Every artifact declares `advisory_only=true` and `authorization_effect="none"`.

## Scope

The experiment compares five pretrained encoders on the project-authored
`synthetic-security-events` corpus, version `1.0.0`. The corpus is 72 synthetic
template records split into the frozen group-isolated 48/12/12
train/validation/test partition. The split, labels, preprocessing and group
assignments match the baseline experiment.

This is not a benchmark against real security telemetry. It is a reproducible
protocol check on a small synthetic corpus.

## Candidates

Licences and revisions were read from the public Hugging Face model API on
2026-12-01. A licence identifier is not legal clearance for redistribution or
production use.

| Model | Base model | Architecture | Licence | Params (M) | Layers |
|---|---|---|---|---:|---:|
| `distilbert-base-uncased` | `distilbert/distilbert-base-uncased` | DistilBERT | Apache-2.0 | 66.99 | 6 |
| `bert-base-uncased` | `google-bert/bert-base-uncased` | BERT | Apache-2.0 | 110.11 | 12 |
| `roberta-base` | `FacebookAI/roberta-base` | RoBERTa | MIT | 124.70 | 12 |
| `deberta-v3-base` | `microsoft/deberta-v3-base` | DeBERTa-v2 | MIT | 184.00 | 12 |
| `modernbert-base` | `answerdotai/ModernBERT-base` | ModernBERT | Apache-2.0 | 149.66 | 22 |

## Protocol

- Six-class single-label classification over `BEHAVIORAL_ANOMALY`, `BENIGN`,
  `POLICY_VIOLATION`, `PRIVACY_RISK`, `SUSPICIOUS_INPUT` and `UNKNOWN`.
- Identical fine-tuning policy for every candidate: partial encoder freezing
  (embeddings plus the lowest 50% of layers), 8 maximum epochs, batch size 8,
  learning rate `5e-5`, balanced class weights, gradient clipping and early
  stopping patience 3.
- The upstream checkpoints are loaded in float32. This matters for
  `microsoft/deberta-v3-base`, whose published checkpoint stores float16
  weights; the first attempt failed with `expected scalar type Half but found
  Float` when the float32 loss met float16 logits. Loading now normalizes the
  model dtype explicitly.
- Temperature scaling is fit on validation logits only. OOD thresholds use
  validation quantiles at 0.95. The prompt-injection review threshold is
  selected on validation probabilities for `SUSPICIOUS_INPUT`.
- Selection uses validation macro-F1, then validation log loss after
  temperature calibration, then lexicographic model id. The held-out test split
  is not used for selection, early stopping, calibration or thresholds.
- DeBERTa's tokenizer is loaded through the pure-Python protobuf extraction
  path. The native `sentencepiece` extension is not relied on, because Windows
  Application Control blocks that extension on this host.

## Validation results

Run `transformer-v1-20261201T152139Z-aaafd37b` completed all five candidates
with no failures.

| Rank | Model | Accuracy | Macro-F1 | Log loss | ECE | Temperature | Train s |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | `modernbert-base` | 0.9167 | 0.9111 | 0.0961 | 0.0658 | 0.1413 | 20.1 |
| 2 | `roberta-base` | 0.9167 | 0.9111 | 0.2708 | 0.1191 | 0.7947 | 16.6 |
| 3 | `distilbert-base-uncased` | 0.7500 | 0.7556 | 0.4929 | 0.2183 | 0.7165 | 7.9 |
| 4 | `bert-base-uncased` | 0.7500 | 0.7444 | 1.0510 | 0.2405 | 0.7081 | 16.2 |
| 5 | `deberta-v3-base` | 0.6667 | 0.5619 | 0.8296 | 0.3124 | 0.3166 | 36.7 |

ModernBERT and RoBERTa tied on validation macro-F1 and accuracy. ModernBERT
won the pre-registered tie-break on calibrated validation log loss. The
selection was locked before test evaluation.

## Held-out test results

These values are descriptive. The test split has 12 records, two per class, and
was not used to tune or select anything.

| Model | Accuracy | Macro-F1 | PR-AUC | ROC-AUC | Log loss | ECE |
|---|---:|---:|---:|---:|---:|---:|
| `distilbert-base-uncased` | 0.5833 | 0.5278 | 0.7750 | 0.9167 | 1.2812 | 0.4367 |
| `bert-base-uncased` | 0.5000 | 0.4352 | 0.6999 | 0.8333 | 1.5311 | 0.2795 |
| `roberta-base` | 0.5833 | 0.5389 | 0.6852 | 0.8583 | 1.4630 | 0.2576 |
| `deberta-v3-base` | 0.3333 | 0.2698 | 0.7198 | 0.8417 | 1.3752 | 0.3508 |
| `modernbert-base` | 0.3333 | 0.2444 | 0.5169 | 0.8083 | 9.4922 | 0.6135 |

The validation-selected ModernBERT model was the weakest candidate on this
12-record test split. RoBERTa and DistilBERT both scored higher test macro-F1.
With two records per class, one changed prediction moves accuracy by about
0.083; this is a selection-instability observation, not evidence that
ModernBERT is generally worse. The test metrics remain excluded from all
choices.

## Baseline comparison

The baseline selected `svm-tfidf` on validation macro-F1 `0.5667`; its test
macro-F1 was `0.3730`. The transformer-selected validation macro-F1 was
`0.9111`, but its test macro-F1 was `0.2444`. The transformer also had much
higher test log loss (`9.4922` versus `1.5628`). The validation advantage did
not transfer to the small held-out split.

These comparisons do not establish that either family is superior. Both were
selected on 12 validation records and evaluated on 12 test records.

## Artifacts and reproducibility

- Experiment config hash:
  `sha256:aaafd37bd9f4578985c6780e8ca5bd2cfa03997f175bf11715d4e773793b0418`
- Selected artifact: `modernbert-base` v0.1.1,
  `sha256:92b34d06f549cae12c503aef0031289c8587fb51a308d5b40b26c40e0c5c1908`
- Dataset content hash:
  `sha256:bae5032babdeb637a54444323176ead497208b9de84b2e888da53ef0702ef09f`
- Selection lock:
  `sha256:e5b8dd6d686f7590f6423216f94e790475c3e922eac8a557c0a33b11180df8f6`
- Environment: Python 3.11.9, torch 2.15.0+cpu, transformers 5.24.1

The committed evidence snapshot is
[`reports/transformer_v1/README.md`](reports/transformer_v1/README.md). Model
checkpoints, caches and the local registry are generated outputs and are not
committed. A rerun is expected to produce different artifact hashes because
artifact metadata includes creation timestamps.

Reproduce the full five-model run with:

```powershell
$env:PYTHONPATH = "<repository root>"
python -m ml_engine.models.transformer.cli `
  --config ml_engine/configs/transformer_v1.json `
  --output ml_engine/experiments `
  --registry ml_engine/models/transformer_registry.json
```

## Limitations

- The 72-record synthetic corpus uses templates. Template overlap can reward
  memorization and does not measure real-world detection performance.
- Validation and test splits contain 12 records each. No confidence interval
  or significance claim is made.
- Temperature calibration and OOD thresholds were fit on 12 validation records.
- The synthetic corpus is balanced by construction; deployment prevalence and
  adversarial drift are not represented.
- CPU-only training and latency describe this host, not a production service.
- Pretrained encoders were trained on general web text, not approved security
  telemetry.
- The transformer outputs are advisory. They must never independently
  authorize, deny or replace gateway policy enforcement.
