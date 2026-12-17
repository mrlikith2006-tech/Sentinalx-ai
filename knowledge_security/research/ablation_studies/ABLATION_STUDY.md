# Phase 4 ablation study — component contribution analysis

Source data: `research/results/benchmark_v1.json` (12 controlled experiments,
synthetic fixtures only). Each ablation removes or degrades one component and
measures the delta — all baselines ran in isolated simulations.

## Component → contribution mapping

| Component removed/degraded | Experiment | With component | Without | Contribution |
|---|---|---|---|---|
| Citation verification | E1/E5 | 13/15 claims flagged; state acc 86.7% (pilot) | all claims pass unverified | blocks unsupported/contradictory/unverifiable claims |
| Document integrity check | E2 | 100% tamper detection | 50% (accepts tampered) | catches content substitution |
| Source trust filter | E3 | untrusted relevant source excluded | included | precision-neutral here (0.5 both) — small fixture; real value is risk exclusion not precision |
| Metadata access filters + authZ | E4/E11 | restricted doc withheld from INTERNAL caller | n/a (baseline = no filter) | 100% of out-of-clearance docs withheld; authorized completion 50% INTERNAL / 100% RESTRICTED |
| Context-aware detection | E6 | P=1.0 R=1.0 F1=1.0 | regex proxy P=1.0 R=0.25 F1=0.4 | context scoring lifts recall 4× on this fixture set |
| Redaction (vs detect-only) | E7 | 0 residual entities, 0 verbatim leaks | 3 exposed entities remain | eliminates detected-value exposure |
| Redaction utility cost | E8 | see artifact | — | MASK len-ratio 0.69, GENERALIZE 0.80, PSEUDONYMIZE 1.38, REMOVE 0.53 (pilot) |
| Multilingual coverage | E9 | en recall 1.0 | hi 0.667, kn 1.0 (probes) | non-English name/address coverage is the weak axis |
| Multimodal path | E10 | image docs get format/metadata/embedded-image assessment | text-only misses image risks | adds modality coverage; OCR unmeasured |
| Security stack overhead | E12 | +0.17 ms p95 (detect+redact microbench) | unguarded ≈ 0 | well within 50 ms bound at component level |

## Negative / inconclusive findings (reported honestly)

- **E3 source trust**: precision unchanged (0.5→0.5) on 4-source fixture —
  trust filtering's value is *risk exclusion*, not precision on this toy set.
  Inconclusive at this scale.
- **E5 citation grounding**: pilot artifact shows estimated citation
  precision/recall 20% vs gold 33% — the verifier is conservative; missed
  paraphrases are a known limitation, not a regression.
- **E9 multilingual**: Hindi recall 0.667 — confirmed weakness; Kannada probe
  coverage too small to generalize.
- **E12 overhead**: component-level microbenchmark only; end-to-end stack
  latency (gateway + all modules) is **not measured** — inconclusive for
  production SLAs.
- **E6 baseline caveat**: the "non-context-aware" baseline is a regex proxy,
  not a real ablated detector — the 4× recall lift is directional, not a
  controlled model comparison.

## Consistency notes

- All experiments used identical synthetic fixtures, seeds, and the local
  vector-store adapter; no production data or live attacks.
- Reduced-control baselines operated only in isolated simulations.
- Where artifacts were reused (E5/E8/E9), values are pilot-scale and labeled
  as such in the benchmark JSON.
