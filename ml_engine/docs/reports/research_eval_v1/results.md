# Phase 3 research evaluation - measured results

All numbers in this file are generated from trial records written by the research-evaluation harness. Frozen studies are labelled; skipped or failed trials are not replaced with synthetic values.

## Overall status

| # | Experiment | Accepted / requested | Primary comparison | Δ (95% CI) | p | Reading |
|---:|---|---:|---|---:|---:|---|
| 1 | Experiment 1 - Rules versus traditional machine learning | 5/5 | Logistic TF-IDF minus keyword rules | 0.0657 | 0.4922 | not_significant |
| 2 | Experiment 2 - Traditional machine learning versus transformers | 1/1 | transformer:modernbert-base vs traditional:logreg-tfidf (test, f1_macro) | -0.2000 | 0.1450 | not_significant |
| 3 | Experiment 3 - Individual detectors versus the hybrid ensemble | 1/1 | hybrid:full vs ablation:without_rule_keyword (validation, f1_macro) | 0.1055 | 0.7240 | not_significant |
| 4 | Experiment 4 - Behavioral versus non-behavioral classification | 10/10 | Behavior agent minus threat agent | -0.0071 | 0.5650 | not_significant |
| 5 | Experiment 5 - Graph versus non-graph classification | 5/5 | GCN minus feature-only MLP | 0.0211 | 0.5737 | not_significant |
| 6 | Experiment 6 - Static versus adaptive models under synthetic drift | 5/5 | Adaptive minus static after concept drift | -0.0159 | 0.4466 | not_significant |
| 7 | Experiment 7 - Single-agent versus multi-agent classification | 10/10 | Full multi-agent minus threat_only | 0.0588 | <0.0001 | significant |
| 8 | Experiment 8 - Centralized versus federated training | 10/10 | Centralized minus federated IID (4 clients) | -0.0005 | 0.3189 | not_significant |
| 9 | Experiment 9 - Explanation fidelity, stability and overhead | 10/10 | Exact Shapley minus KernelSHAP (median fidelity ratio) | 0.0172 | 0.9172 | not_significant |
| 10 | Experiment 10 - Performance under resource constraints | 3/3 | logreg-tfidf: default threads minus one thread (throughput) | 302.9711 | 0.1498 | inconclusive |

## Experiment details

## Experiment 1 - Rules versus traditional machine learning

**Hypothesis.** A non-learned keyword/regex detector will be less accurate than traditional classifiers on the same leakage-checked synthetic split.

**Status.** 5/5 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `logreg-tfidf` | 5 | 0.512 [0.253, 0.771] | 0.558 [0.252, 0.863] | 0.550 [0.312, 0.788] | 0.090 [0.042, 0.138] | 0.450 [0.212, 0.688] | 0.665 [0.519, 0.811] | n/a | 0.956 [0.780, 1.132] |
| `rf-metadata` | 5 | 0.187 [0.041, 0.332] | 0.186 [0.028, 0.344] | 0.200 [0.061, 0.339] | 0.160 [0.132, 0.188] | 0.800 [0.661, 0.939] | 0.371 [0.199, 0.543] | n/a | 16.280 [7.953, 24.606] |
| `rule-keyword-tfidf` | 5 | 0.447 [0.390, 0.503] | 0.450 [0.412, 0.488] | 0.467 [0.410, 0.523] | 0.107 [0.095, 0.118] | 0.533 [0.477, 0.590] | 0.522 [0.451, 0.594] | n/a | 0.239 [0.150, 0.327] |
| `svm-tfidf` | 5 | 0.440 [0.171, 0.710] | 0.452 [0.161, 0.742] | 0.500 [0.247, 0.753] | 0.100 [0.049, 0.151] | 0.500 [0.247, 0.753] | 0.656 [0.537, 0.774] | n/a | 1.392 [1.063, 1.720] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Logistic TF-IDF minus keyword rules | seed | 0.0657 | -0.1759 to 0.3074 | 0.4922 | 1.0000 | n/a | 5 | not_significant |
| Linear SVM TF-IDF minus keyword rules | seed | -0.0063 | -0.2696 to 0.2569 | 0.9498 | 1.0000 | n/a | 5 | not_significant |
| Random forest metadata minus keyword rules | seed | -0.2600 | -0.3626 to -0.1574 | 0.0022 | 0.0086 | n/a | 5 | significant |
| Logistic TF-IDF minus keyword rules (macro FPR) | seed | -0.0167 | -0.0629 to 0.0296 | 0.3739 | 1.0000 | n/a | 5 | not_significant |

**Measured findings.**

- **Logistic TF-IDF minus keyword rules**: 0.0657 (95% CI -0.1759 to 0.3074; paired t p=0.4922; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Linear SVM TF-IDF minus keyword rules**: -0.0063 (95% CI -0.2696 to 0.2569; paired t p=0.9498; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Random forest metadata minus keyword rules**: -0.2600 (95% CI -0.3626 to -0.1574; paired t p=0.0022; Wilcoxon p=0.0625; n=5). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0086. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Logistic TF-IDF minus keyword rules (macro FPR)**: -0.0167 (95% CI -0.0629 to 0.0296; paired t p=0.3739; Wilcoxon p=0.6250; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

- Charts in this section: `exp01-rules-vs-ml.svg`.

## Experiment 2 - Traditional machine learning versus transformers

**Hypothesis.** A fine-tuned transformer will exceed traditional classifiers on the frozen synthetic test split, but its validation-to-test gap may be larger than the traditional models' gap.

**Status.** 1/1 accepted trials; failed=0, skipped=0; seeds: 42.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `rules:rule-keyword-tfidf` | 1 | 0.444 | 0.417 | 0.500 | 0.100 | 0.500 | 0.554 | 0.249 | 0.090 |
| `traditional:logreg-tfidf` | 1 | 0.444 | 0.417 | 0.500 | 0.100 | 0.500 | 0.558 | 0.465 | 0.398 |
| `traditional:rf-metadata` | 1 | 0.111 | 0.167 | 0.083 | 0.183 | 0.917 | 0.320 | 0.189 | 8.205 |
| `traditional:svm-tfidf` | 1 | 0.373 | 0.400 | 0.417 | 0.117 | 0.583 | 0.558 | 0.321 | 0.675 |
| `transformer:distilbert-base-uncased` | 1 | 0.528 | 0.583 | 0.583 | 0.083 | 0.417 | 0.775 | 0.437 | 3.428 |
| `transformer:modernbert-base` | 1 | 0.244 | 0.194 | 0.333 | 0.133 | 0.667 | 0.517 | 0.614 | 11.145 |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| transformer:modernbert-base vs traditional:logreg-tfidf (test, f1_macro) | record | -0.2000 | -0.3770 to 0.0758 | 0.1450 | 0.4350 | 0.6250 | 12 | not_significant |
| transformer:modernbert-base vs traditional:svm-tfidf (test, f1_macro) | record | -0.1286 | -0.3235 to 0.1143 | 0.4770 | 0.4980 | 1.0000 | 12 | not_significant |
| transformer:modernbert-base vs traditional:rf-metadata (test, f1_macro) | record | 0.1333 | -0.0741 to 0.3611 | 0.2490 | 0.4980 | 0.3750 | 12 | not_significant |
| transformer:modernbert-base vs rules:rule-keyword-tfidf (test, f1_macro) | record | -0.2000 | -0.3571 to 0.0222 | 0.0870 | 0.3480 | 0.6250 | 12 | not_significant |

**Measured findings.**

- **transformer:modernbert-base vs traditional:logreg-tfidf (test, f1_macro)**: measured difference -0.2000 (95% CI -0.3770 to 0.0758; bootstrap p=0.1450; Holm p=0.4350; exact McNemar p=0.6250; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs traditional:svm-tfidf (test, f1_macro)**: measured difference -0.1286 (95% CI -0.3235 to 0.1143; bootstrap p=0.4770; Holm p=0.4980; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs traditional:rf-metadata (test, f1_macro)**: measured difference 0.1333 (95% CI -0.0741 to 0.3611; bootstrap p=0.2490; Holm p=0.4980; exact McNemar p=0.3750; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs rules:rule-keyword-tfidf (test, f1_macro)**: measured difference -0.2000 (95% CI -0.3571 to 0.0222; bootstrap p=0.0870; Holm p=0.3480; exact McNemar p=0.6250; n=12). the paired record interval does not establish a difference.

- Charts in this section: `exp02-frozen-transformer-vs-ml.svg`.

**Limitations.**

- transformers is not installed, so transformer training and inference were not rerun; only committed predictions and metrics are used.
- The frozen test split has 12 records; one changed prediction moves accuracy by about 0.083.
- The transformer validation predictions were not committed, so record-level validation comparisons are unavailable.

## Experiment 3 - Individual detectors versus the hybrid ensemble

**Hypothesis.** The hybrid ensemble will improve high-risk recall or macro-F1 over individual detectors and leave-one-out ablations on the frozen splits.

**Status.** 1/1 accepted trials; failed=0, skipped=0; seeds: 42.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ablation:without_rule_keyword@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_rule_keyword@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_statistical_anomaly@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_statistical_anomaly@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_traditional_ml@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_traditional_ml@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_transformer@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_transformer@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_verified_context@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `ablation:without_verified_context@validation` | 1 | 0.177 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `hybrid:full@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `hybrid:full@validation` | 1 | 0.177 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:rule_keyword@test` | 1 | 0.125 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:rule_keyword@validation` | 1 | 0.125 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:statistical_anomaly@test` | 1 | 0.125 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:statistical_anomaly@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:traditional_ml@test` | 1 | 0.350 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:traditional_ml@validation` | 1 | 0.503 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:transformer@test` | 1 | 0.320 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:transformer@validation` | 1 | 0.700 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:verified_context@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `individual:verified_context@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:rule_keyword@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:rule_keyword@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:statistical_anomaly@test` | 1 | 0.125 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:statistical_anomaly@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:traditional_ml@test` | 1 | 0.528 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:traditional_ml@validation` | 1 | 0.782 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:transformer@test` | 1 | 0.261 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:transformer@validation` | 1 | 0.914 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:verified_context@test` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `single:verified_context@validation` | 1 | 0.071 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| hybrid:full vs ablation:without_rule_keyword (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_statistical_anomaly (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_traditional_ml (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_transformer (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_verified_context (validation, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs individual:rule_keyword (validation, f1_macro) | record | 0.0519 | -0.1282 to 0.2515 | 0.8300 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs individual:statistical_anomaly (validation, f1_macro) | record | 0.1055 | -0.0865 to 0.3000 | 0.5090 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs individual:traditional_ml (validation, f1_macro) | record | -0.3263 | -0.4559 to -0.0125 | 0.0270 | 0.3240 | 0.2891 | 12 | not_significant |
| hybrid:full vs individual:transformer (validation, f1_macro) | record | -0.5231 | -0.7500 to -0.1845 | 0.0010 | 0.0130 | 0.0654 | 12 | significant |
| hybrid:full vs individual:verified_context (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:rule_keyword (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:statistical_anomaly (validation, f1_macro) | record | 0.1055 | -0.0865 to 0.3000 | 0.5090 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:traditional_ml (validation, f1_macro) | record | -0.6049 | -0.6773 to -0.2937 | <0.0001 | <0.0001 | 0.0312 | 12 | significant |
| hybrid:full vs single:transformer (validation, f1_macro) | record | -0.7374 | -0.9286 to -0.3958 | <0.0001 | <0.0001 | 0.0078 | 12 | significant |
| hybrid:full vs single:verified_context (validation, f1_macro) | record | 0.1055 | 0.0000 to 0.2509 | 0.7240 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_rule_keyword (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_statistical_anomaly (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_traditional_ml (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_transformer (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs ablation:without_verified_context (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs individual:rule_keyword (test, f1_macro) | record | -0.0536 | -0.1667 to 0.0756 | 0.5280 | 1.0000 | 0.6875 | 12 | not_significant |
| hybrid:full vs individual:statistical_anomaly (test, f1_macro) | record | -0.0536 | -0.2167 to 0.1086 | 0.7310 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs individual:traditional_ml (test, f1_macro) | record | -0.2786 | -0.5088 to -0.0037 | 0.0460 | 0.6440 | 0.4531 | 12 | not_significant |
| hybrid:full vs individual:transformer (test, f1_macro) | record | -0.2483 | -0.4824 to 0.0043 | 0.0600 | 0.7800 | 0.4531 | 12 | not_significant |
| hybrid:full vs individual:verified_context (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:rule_keyword (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:statistical_anomaly (test, f1_macro) | record | -0.0536 | -0.2167 to 0.1086 | 0.7310 | 1.0000 | 1.0000 | 12 | not_significant |
| hybrid:full vs single:traditional_ml (test, f1_macro) | record | -0.4563 | -0.7257 to -0.0952 | 0.0050 | 0.0750 | 0.2188 | 12 | not_significant |
| hybrid:full vs single:transformer (test, f1_macro) | record | -0.1899 | -0.4038 to 0.0479 | 0.1560 | 1.0000 | 0.6875 | 12 | not_significant |
| hybrid:full vs single:verified_context (test, f1_macro) | record | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | 1.0000 | 12 | not_significant |

**Measured findings.**

- **hybrid:full vs ablation:without_rule_keyword (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_traditional_ml (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_transformer (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_verified_context (validation, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:rule_keyword (validation, f1_macro)**: measured difference 0.0519 (95% CI -0.1282 to 0.2515; bootstrap p=0.8300; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI -0.0865 to 0.3000; bootstrap p=0.5090; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:traditional_ml (validation, f1_macro)**: measured difference -0.3263 (95% CI -0.4559 to -0.0125; bootstrap p=0.0270; Holm p=0.3240; exact McNemar p=0.2891; n=12). the unadjusted paired record result does not remain below 0.05 after Holm correction; this is a single frozen artifact.
- **hybrid:full vs individual:transformer (validation, f1_macro)**: measured difference -0.5231 (95% CI -0.7500 to -0.1845; bootstrap p=0.0010; Holm p=0.0130; exact McNemar p=0.0654; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.
- **hybrid:full vs individual:verified_context (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:rule_keyword (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI -0.0865 to 0.3000; bootstrap p=0.5090; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:traditional_ml (validation, f1_macro)**: measured difference -0.6049 (95% CI -0.6773 to -0.2937; bootstrap p=<0.0001; Holm p=<0.0001; exact McNemar p=0.0312; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.
- **hybrid:full vs single:transformer (validation, f1_macro)**: measured difference -0.7374 (95% CI -0.9286 to -0.3958; bootstrap p=<0.0001; Holm p=<0.0001; exact McNemar p=0.0078; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.
- **hybrid:full vs single:verified_context (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_rule_keyword (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_statistical_anomaly (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_traditional_ml (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_transformer (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_verified_context (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:rule_keyword (test, f1_macro)**: measured difference -0.0536 (95% CI -0.1667 to 0.0756; bootstrap p=0.5280; Holm p=1.0000; exact McNemar p=0.6875; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:statistical_anomaly (test, f1_macro)**: measured difference -0.0536 (95% CI -0.2167 to 0.1086; bootstrap p=0.7310; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:traditional_ml (test, f1_macro)**: measured difference -0.2786 (95% CI -0.5088 to -0.0037; bootstrap p=0.0460; Holm p=0.6440; exact McNemar p=0.4531; n=12). the unadjusted paired record result does not remain below 0.05 after Holm correction; this is a single frozen artifact.
- **hybrid:full vs individual:transformer (test, f1_macro)**: measured difference -0.2483 (95% CI -0.4824 to 0.0043; bootstrap p=0.0600; Holm p=0.7800; exact McNemar p=0.4531; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:verified_context (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:rule_keyword (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:statistical_anomaly (test, f1_macro)**: measured difference -0.0536 (95% CI -0.2167 to 0.1086; bootstrap p=0.7310; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:traditional_ml (test, f1_macro)**: measured difference -0.4563 (95% CI -0.7257 to -0.0952; bootstrap p=0.0050; Holm p=0.0750; exact McNemar p=0.2188; n=12). the unadjusted paired record result does not remain below 0.05 after Holm correction; this is a single frozen artifact.
- **hybrid:full vs single:transformer (test, f1_macro)**: measured difference -0.1899 (95% CI -0.4038 to 0.0479; bootstrap p=0.1560; Holm p=1.0000; exact McNemar p=0.6875; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:verified_context (test, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.

- Charts in this section: `exp03-individual-vs-hybrid.svg`, `exp03-ablations.svg`.

**Limitations.**

- The hybrid run is a single frozen artifact; no seed-level interval or training-variance estimate is available.
- Validation and test splits contain 12 records each.
- Several candidates emit UNKNOWN for most records, so selective and full-coverage metrics tell different stories.

## Experiment 4 - Behavioral versus non-behavioral classification

**Hypothesis.** The behavioral agent will perform differently from the threat and graph agents when each sees only its own evidence slice.

**Status.** 10/10 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105, 106, 107, 108, 109, 110.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms | Unknown rate | Review rate | Agent calls/case |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `behavior_only` | 10 | 0.869 [0.851, 0.887] | 0.785 [0.757, 0.812] | 0.975 [0.965, 0.985] | n/a | n/a | n/a | n/a | 0.630 [0.556, 0.703] | 0.000 [0.000, 0.000] | 0.568 [0.548, 0.587] | 1.000 [1.000, 1.000] |
| `graph_only` | 10 | 0.876 [0.859, 0.892] | 0.779 [0.753, 0.806] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 0.617 [0.560, 0.675] | 0.000 [0.000, 0.000] | 0.586 [0.569, 0.603] | 1.000 [1.000, 1.000] |
| `multi_all` | 10 | 0.935 [0.924, 0.946] | 0.878 [0.859, 0.898] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.811 [2.590, 3.033] | 0.036 [0.028, 0.045] | 0.970 [0.964, 0.975] | 3.000 [3.000, 3.000] |
| `threat_only` | 10 | 0.876 [0.860, 0.892] | 0.780 [0.755, 0.806] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 0.535 [0.476, 0.595] | 0.000 [0.000, 0.000] | 0.586 [0.562, 0.609] | 1.000 [1.000, 1.000] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Behavior agent minus threat agent | seed | -0.0071 | -0.0342 to 0.0199 | 0.5650 | 0.9668 | n/a | 10 | not_significant |
| Behavior agent minus graph agent | seed | -0.0064 | -0.0264 to 0.0135 | 0.4834 | 0.9668 | n/a | 10 | not_significant |
| Full multi-agent minus behavior-only | seed | 0.0660 | 0.0480 to 0.0839 | <0.0001 | <0.0001 | n/a | 10 | significant |

**Measured findings.**

- **Behavior agent minus threat agent**: -0.0071 (95% CI -0.0342 to 0.0199; paired t p=0.5650; Wilcoxon p=0.6250; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Behavior agent minus graph agent**: -0.0064 (95% CI -0.0264 to 0.0135; paired t p=0.4834; Wilcoxon p=0.4922; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Full multi-agent minus behavior-only**: 0.0660 (95% CI 0.0480 to 0.0839; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.

- The behavioral condition is the multi-agent behavior agent. No standalone `ml_engine/behavioral_analysis` implementation exists, so this is a proxy rather than an independent behavioral detector.
- Charts in this section: `exp04-behavioral-vs-nonbehavioral.svg`.

**Limitations.**

- The behavioral proxy is the multi-agent behavior agent, not a standalone behavioral-analysis module.
- All evidence is synthetic; the agents are advisory and do not change permissions.

## Experiment 5 - Graph versus non-graph classification

**Hypothesis.** A graph neural network will outperform a feature-only MLP on synthetic organizational graphs when relational structure carries signal.

**Status.** 5/5 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `degree_heuristic` | 5 | 0.327 [0.292, 0.362] | n/a | n/a | n/a | n/a | n/a | 0.314 [0.276, 0.352] | n/a |
| `graph:gcn-v1` | 5 | 0.356 [0.287, 0.425] | n/a | n/a | n/a | n/a | n/a | 0.086 [0.021, 0.151] | n/a |
| `graph_statistical` | 5 | 0.376 [0.309, 0.443] | n/a | n/a | n/a | n/a | n/a | 0.171 [0.110, 0.232] | n/a |
| `nongraph:non-graph-mlp-v1` | 5 | 0.335 [0.269, 0.401] | n/a | n/a | n/a | n/a | n/a | 0.093 [-0.043, 0.229] | n/a |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| GCN minus feature-only MLP | seed | 0.0211 | -0.0746 to 0.1168 | 0.5737 | 1.0000 | n/a | 5 | not_significant |
| GCN minus graph statistical baseline | seed | -0.0200 | -0.1041 to 0.0642 | 0.5462 | 1.0000 | n/a | 5 | not_significant |
| GCN minus degree heuristic | seed | 0.0289 | -0.0224 to 0.0802 | 0.1930 | 0.5790 | n/a | 5 | not_significant |

**Measured findings.**

- **GCN minus feature-only MLP**: 0.0211 (95% CI -0.0746 to 0.1168; paired t p=0.5737; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **GCN minus graph statistical baseline**: -0.0200 (95% CI -0.1041 to 0.0642; paired t p=0.5462; Wilcoxon p=0.8125; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **GCN minus degree heuristic**: 0.0289 (95% CI -0.0224 to 0.0802; paired t p=0.1930; Wilcoxon p=0.1875; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

- The GCN and MLP were trained under the same reduced graph budget. The run also reports graph-statistical and degree-heuristic baselines, which are not learned neural comparators.
- Charts in this section: `exp05-graph-vs-nongraph.svg`.

**Limitations.**

- The graph protocol is reduced to keep repeated seeds affordable.
- Synthetic graph ground truth is generated by a latent process and is not a measure of real compromise.

## Experiment 6 - Static versus adaptive models under synthetic drift

**Hypothesis.** An adaptive retraining policy will recover more post-drift macro-F1 than a static policy when drift is detected and a candidate is promoted.

**Status.** 5/5 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105.

**Measured systems.**

| System | n | Pre-drift F1 | Post-drift F1 | Recovery samples | Retrains | Post batches |
|---|---:|---:|---:|---:|---:|---:|
| `adaptive:concept_abrupt` | 5 | 0.926 [0.860, 0.992] | 0.537 [0.449, 0.625] | n/a | 1.200 [0.645, 1.755] | 1.800 [1.245, 2.355] |
| `adaptive:covariate_abrupt` | 5 | 0.926 [0.860, 0.992] | 0.895 [0.791, 0.998] | 420.000 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `adaptive:label_shift` | 5 | 0.926 [0.860, 0.992] | 0.884 [0.737, 1.031] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `adaptive:stable` | 5 | 0.923 [0.847, 0.999] | n/a | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `static:concept_abrupt` | 5 | 0.926 [0.860, 0.992] | 0.553 [0.482, 0.624] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `static:covariate_abrupt` | 5 | 0.926 [0.860, 0.992] | 0.895 [0.791, 0.998] | 420.000 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `static:label_shift` | 5 | 0.926 [0.860, 0.992] | 0.884 [0.737, 1.031] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| `static:stable` | 5 | 0.923 [0.847, 0.999] | n/a | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Adaptive minus static after concept drift | seed | -0.0159 | -0.0683 to 0.0365 | 0.4466 | 1.0000 | n/a | 5 | not_significant |
| Adaptive minus static after covariate drift | seed | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | n/a | 5 | not_significant |
| Adaptive minus static after label shift | seed | 0.0000 | 0.0000 to 0.0000 | 1.0000 | 1.0000 | n/a | 5 | not_significant |

**Measured findings.**

- **Adaptive minus static after concept drift**: -0.0159 (95% CI -0.0683 to 0.0365; paired t p=0.4466; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Adaptive minus static after covariate drift**: 0.0000 (95% CI 0.0000 to 0.0000; paired t p=1.0000; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Adaptive minus static after label shift**: 0.0000 (95% CI 0.0000 to 0.0000; paired t p=1.0000; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

- Concept drift: static post-drift macro-F1 0.553, adaptive 0.537, mean retrains 1.2. The measured difference is reported above without post-hoc protocol changes.
- No marginal drift detector reported a non-null delay on the concept-abrupt stream in these trials; the adaptive policy's own degradation monitor is separate from those detectors.
- Charts in this section: `exp06-static-vs-adaptive.svg`, `exp06-concept-drift-curve.svg`.

**Limitations.**

- The reduced adaptive protocol uses 1,800 samples and 150 epochs to keep five seeds affordable.
- A negative or near-zero gap-closure result is a real measured outcome, not a reason to tune the protocol after seeing test results.
- The drift streams are synthetic.

## Experiment 7 - Single-agent versus multi-agent classification

**Hypothesis.** Collaborative fusion will improve binary macro-F1 over the best single agent, and removing an informative agent will reduce that advantage.

**Status.** 10/10 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105, 106, 107, 108, 109, 110.

**Measured systems.**

| System | n | F1 macro | Precision | Recall | FPR macro | FNR macro | PR-AUC | ECE | Latency ms | Unknown rate | Review rate | Agent calls/case |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `behavior_only` | 10 | 0.869 [0.851, 0.887] | 0.785 [0.757, 0.812] | 0.975 [0.965, 0.985] | n/a | n/a | n/a | n/a | 0.563 [0.496, 0.630] | 0.000 [0.000, 0.000] | 0.568 [0.548, 0.587] | 1.000 [1.000, 1.000] |
| `graph_only` | 10 | 0.876 [0.859, 0.892] | 0.779 [0.753, 0.806] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 0.589 [0.547, 0.630] | 0.000 [0.000, 0.000] | 0.586 [0.569, 0.603] | 1.000 [1.000, 1.000] |
| `multi_all` | 10 | 0.935 [0.924, 0.946] | 0.878 [0.859, 0.898] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.648 [2.492, 2.805] | 0.036 [0.028, 0.045] | 0.970 [0.964, 0.975] | 3.000 [3.000, 3.000] |
| `multi_no_behavior` | 10 | 0.912 [0.899, 0.924] | 0.838 [0.817, 0.860] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.213 [2.137, 2.289] | 0.003 [0.000, 0.006] | 1.000 [1.000, 1.000] | 2.000 [2.000, 2.000] |
| `multi_no_graph` | 10 | 0.920 [0.910, 0.930] | 0.852 [0.835, 0.869] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.199 [2.111, 2.287] | 0.009 [0.007, 0.012] | 1.000 [1.000, 1.000] | 2.000 [2.000, 2.000] |
| `multi_no_threat` | 10 | 0.940 [0.928, 0.951] | 0.887 [0.866, 0.907] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.244 [2.139, 2.350] | 0.315 [0.296, 0.334] | 1.000 [1.000, 1.000] | 2.000 [2.000, 2.000] |
| `multi_stale_graph` | 10 | 0.920 [0.910, 0.930] | 0.852 [0.835, 0.869] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 2.452 [2.331, 2.573] | 0.009 [0.007, 0.012] | 1.000 [1.000, 1.000] | 3.000 [3.000, 3.000] |
| `threat_only` | 10 | 0.876 [0.860, 0.892] | 0.780 [0.755, 0.806] | 1.000 [1.000, 1.000] | n/a | n/a | n/a | n/a | 0.501 [0.447, 0.556] | 0.000 [0.000, 0.000] | 0.586 [0.562, 0.609] | 1.000 [1.000, 1.000] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Full multi-agent minus threat_only | seed | 0.0588 | 0.0428 to 0.0749 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Full multi-agent minus behavior_only | seed | 0.0660 | 0.0480 to 0.0839 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Full multi-agent minus graph_only | seed | 0.0595 | 0.0509 to 0.0682 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Full multi-agent minus multi_no_graph | seed | 0.0153 | 0.0041 to 0.0265 | 0.0131 | 0.0393 | n/a | 10 | significant |
| Full multi-agent minus multi_no_behavior | seed | 0.0233 | 0.0191 to 0.0276 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Full multi-agent minus multi_no_threat | seed | -0.0047 | -0.0177 to 0.0084 | 0.4389 | 0.4389 | n/a | 10 | not_significant |
| Full multi-agent minus multi_stale_graph | seed | 0.0153 | 0.0041 to 0.0265 | 0.0131 | 0.0393 | n/a | 10 | significant |

**Measured findings.**

- **Full multi-agent minus threat_only**: 0.0588 (95% CI 0.0428 to 0.0749; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus behavior_only**: 0.0660 (95% CI 0.0480 to 0.0839; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus graph_only**: 0.0595 (95% CI 0.0509 to 0.0682; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus multi_no_graph**: 0.0153 (95% CI 0.0041 to 0.0265; paired t p=0.0131; Wilcoxon p=0.0137; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0393.
- **Full multi-agent minus multi_no_behavior**: 0.0233 (95% CI 0.0191 to 0.0276; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus multi_no_threat**: -0.0047 (95% CI -0.0177 to 0.0084; paired t p=0.4389; Wilcoxon p=0.4316; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Full multi-agent minus multi_stale_graph**: 0.0153 (95% CI 0.0041 to 0.0265; paired t p=0.0131; Wilcoxon p=0.0137; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0393.

- Full multi-agent mean F1 0.935 versus best single agent `threat_only` 0.876. Removing the threat agent (`multi_no_threat`) measured 0.940; this negative ablation result is reported as measured and should not be interpreted as the threat agent being useless outside this regime.
- The hard regime was selected with one probe seed; it is exploratory and the 10 seeds are not a random sample of drift conditions.
- Charts in this section: `exp07-single-vs-multi-agent.svg`, `exp07-ablations.svg`.

**Limitations.**

- The hard regime was selected with one probe seed, so it is a researcher degree of freedom.
- Three unrelated tests in ml_engine/multi_agent were failing before this research harness was added; the probe runs themselves completed.
- All cases and agents are synthetic and advisory.

## Experiment 8 - Centralized versus federated training

**Hypothesis.** Federated training will approach centralized accuracy under IID partitioning, degrade under non-IID partitioning, and degrade further under client failures.

**Status.** 10/10 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105, 106, 107, 108, 109, 110.

**Measured systems.**

| System | n | Final F1 | Accuracy | Best accuracy | Convergence round | Client failures | Wall seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| `federated:centralized` | 10 | 0.713 [0.698, 0.728] | 0.715 [0.700, 0.730] | 0.719 [0.703, 0.735] | 0.667 [-0.768, 2.101] | 0.000 [0.000, 0.000] | 0.259 [0.232, 0.287] |
| `federated:federated_failure_8_rate0.1` | 10 | 0.712 [0.698, 0.726] | 0.715 [0.701, 0.729] | 0.719 [0.704, 0.734] | 3.333 [-8.921, 15.587] | 9.700 [7.267, 12.133] | 0.283 [0.258, 0.308] |
| `federated:federated_iid_16` | 10 | 0.713 [0.698, 0.729] | 0.715 [0.700, 0.730] | 0.718 [0.702, 0.735] | 1.000 [-1.484, 3.484] | 0.000 [0.000, 0.000] | 0.417 [0.390, 0.444] |
| `federated:federated_iid_16_partial0.5` | 10 | 0.712 [0.698, 0.726] | 0.714 [0.700, 0.728] | 0.719 [0.705, 0.734] | 1.000 [-1.484, 3.484] | 0.000 [0.000, 0.000] | 0.267 [0.227, 0.307] |
| `federated:federated_iid_4` | 10 | 0.713 [0.698, 0.729] | 0.715 [0.700, 0.731] | 0.719 [0.703, 0.735] | 0.667 [-0.768, 2.101] | 0.000 [0.000, 0.000] | 0.209 [0.189, 0.228] |
| `federated:federated_iid_8` | 10 | 0.713 [0.698, 0.728] | 0.716 [0.701, 0.730] | 0.719 [0.703, 0.735] | 0.667 [-0.768, 2.101] | 0.000 [0.000, 0.000] | 0.284 [0.261, 0.307] |
| `federated:federated_noniid_16_a0.3` | 10 | 0.714 [0.700, 0.729] | 0.716 [0.702, 0.730] | 0.719 [0.703, 0.734] | 1.500 [-3.274, 6.274] | 0.000 [0.000, 0.000] | 0.440 [0.404, 0.476] |
| `federated:federated_noniid_4_a0.3` | 10 | 0.713 [0.699, 0.727] | 0.716 [0.702, 0.729] | 0.717 [0.703, 0.732] | 3.250 [-4.027, 10.527] | 0.000 [0.000, 0.000] | 0.214 [0.199, 0.229] |
| `federated:federated_noniid_8_a0.05` | 10 | 0.710 [0.695, 0.726] | 0.714 [0.700, 0.728] | 0.715 [0.701, 0.729] | 3.333 [1.899, 4.768] | 0.000 [0.000, 0.000] | 0.294 [0.243, 0.344] |
| `federated:federated_noniid_8_a0.3` | 10 | 0.714 [0.697, 0.730] | 0.716 [0.700, 0.732] | 0.717 [0.702, 0.733] | 4.500 [-3.131, 12.131] | 0.000 [0.000, 0.000] | 0.284 [0.256, 0.312] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Centralized minus federated IID (4 clients) | seed | -0.0005 | -0.0017 to 0.0006 | 0.3189 | 1.0000 | n/a | 10 | not_significant |
| Centralized minus federated non-IID (4 clients, alpha 0.3) | seed | -0.0005 | -0.0045 to 0.0034 | 0.7652 | 1.0000 | n/a | 10 | not_significant |
| Federated IID minus federated non-IID | seed | 0.0000 | -0.0047 to 0.0048 | 0.9967 | 1.0000 | n/a | 10 | not_significant |
| Centralized minus federated failure scenario | seed | 0.0008 | -0.0036 to 0.0052 | 0.6854 | 1.0000 | n/a | 10 | not_significant |

**Measured findings.**

- **Centralized minus federated IID (4 clients)**: -0.0005 (95% CI -0.0017 to 0.0006; paired t p=0.3189; Wilcoxon p=0.2500; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Centralized minus federated non-IID (4 clients, alpha 0.3)**: -0.0005 (95% CI -0.0045 to 0.0034; paired t p=0.7652; Wilcoxon p=0.5566; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Federated IID minus federated non-IID**: 0.0000 (95% CI -0.0047 to 0.0048; paired t p=0.9967; Wilcoxon p=0.8457; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Centralized minus federated failure scenario**: 0.0008 (95% CI -0.0036 to 0.0052; paired t p=0.6854; Wilcoxon p=0.8457; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

- Communication byte counters are zero because the study runs in-process without network envelopes. The result measures learning behaviour, not transport cost.
- Charts in this section: `exp08-centralized-vs-federated.svg`.

**Limitations.**

- The federation is simulated in-process; it does not exercise network transport, authentication or a real distributed deployment.
- All clients and labels are synthetic.
- Communication byte counters are zero because no network envelopes are created in this local simulation.

## Experiment 9 - Explanation fidelity, stability and overhead

**Hypothesis.** Exact Shapley will be the most faithful local method but will cost more than gradient, occlusion or linear approximations; stability will vary by model family and perturbation source.

**Status.** 10/10 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103, 104, 105, 106, 107, 108, 109, 110.

**Measured systems.**

| System | n | Fidelity ratio (median) | Stability Spearman | Stability Jaccard | Elapsed ms | Model evals |
|---|---:|---:|---:|---:|---:|---:|
| `global:linear_coefficient` | 10 | 1.282 [1.006, 1.557] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.000 [0.000, 0.000] | 1.000 [1.000, 1.000] |
| `global:mean_abs_shap` | 10 | 1.420 [1.141, 1.700] | 0.828 [0.765, 0.892] | 0.810 [0.750, 0.870] | 0.000 [0.000, 0.000] | 1.000 [1.000, 1.000] |
| `global:permutation` | 10 | 1.354 [0.870, 1.837] | 0.415 [0.265, 0.565] | 0.562 [0.495, 0.628] | 3.589 [3.167, 4.011] | 190.000 [190.000, 190.000] |
| `local:exact_shapley` | 10 | 1.700 [1.477, 1.923] | 0.907 [0.891, 0.922] | 0.868 [0.844, 0.893] | 1.860 [1.726, 1.994] | 1,056.0 [1,056.0, 1,056.0] |
| `local:integrated_gradients` | 10 | 1.573 [1.315, 1.831] | 0.888 [0.856, 0.920] | 0.853 [0.828, 0.879] | 0.160 [0.134, 0.187] | 10.000 [10.000, 10.000] |
| `local:kernel_shap` | 10 | 1.683 [1.456, 1.910] | 0.915 [0.899, 0.932] | 0.852 [0.823, 0.881] | 2.579 [2.379, 2.778] | 1,120.0 [1,120.0, 1,120.0] |
| `local:linear_additive` | 10 | 1.496 [1.282, 1.710] | 0.905 [0.880, 0.930] | 0.878 [0.835, 0.921] | 0.095 [0.078, 0.112] | 1.000 [1.000, 1.000] |
| `local:occlusion` | 10 | 1.682 [1.368, 1.995] | 0.914 [0.897, 0.931] | 0.868 [0.841, 0.895] | 0.416 [0.374, 0.458] | 144.000 [144.000, 144.000] |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| Exact Shapley minus KernelSHAP (median fidelity ratio) | seed | 0.0172 | -0.3469 to 0.3814 | 0.9172 | 1.0000 | n/a | 10 | not_significant |
| Exact Shapley minus KernelSHAP (elapsed ms) | seed | -0.7184 | -0.9235 to -0.5133 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Exact Shapley minus integrated gradients (elapsed ms) | seed | 1.6999 | 1.5752 to 1.8246 | <0.0001 | <0.0001 | n/a | 10 | significant |
| Exact Shapley minus occlusion (median fidelity ratio) | seed | 0.0184 | -0.3099 to 0.3466 | 0.9020 | 1.0000 | n/a | 10 | not_significant |
| Permutation minus mean-absolute SHAP (global fidelity) | seed | 0.0359 | -0.2999 to 0.3717 | 0.8144 | 1.0000 | n/a | 10 | not_significant |

**Measured findings.**

- **Exact Shapley minus KernelSHAP (median fidelity ratio)**: 0.0172 (95% CI -0.3469 to 0.3814; paired t p=0.9172; Wilcoxon p=1.0000; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Exact Shapley minus KernelSHAP (elapsed ms)**: -0.7184 (95% CI -0.9235 to -0.5133; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Exact Shapley minus integrated gradients (elapsed ms)**: 1.6999 (95% CI 1.5752 to 1.8246; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Exact Shapley minus occlusion (median fidelity ratio)**: 0.0184 (95% CI -0.3099 to 0.3466; paired t p=0.9020; Wilcoxon p=0.6250; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Permutation minus mean-absolute SHAP (global fidelity)**: 0.0359 (95% CI -0.2999 to 0.3717; paired t p=0.8144; Wilcoxon p=0.9219; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

- Local mean elapsed time: exact Shapley 1.860 ms, KernelSHAP 2.579 ms, integrated gradients 0.160 ms. Fidelity ratios are the module's own deletion measurements, not a universal ranking.
- Exact Shapley is affordable only because these synthetic models have six features; production-width models would need sampling.
- Charts in this section: `exp09-xai-tradeoff.svg`.

**Limitations.**

- The synthetic models have only six features, which makes exact Shapley affordable; production-width models would need sampling methods.
- Explanation quality is measured by deletion and perturbation tests, not by human usefulness.
- No SHAP, transformers or matplotlib packages are available in this environment; the study uses the module's own implementations.

## Experiment 10 - Performance under resource constraints

**Hypothesis.** Restricting inference to one compute thread will reduce throughput and increase latency for the two text classifiers.

**Status.** 3/3 accepted trials; failed=0, skipped=0; seeds: 101, 102, 103.

**Measured systems.**

| System | n | P95 latency ms | Throughput rps | Peak memory bytes | Artifact bytes |
|---|---:|---:|---:|---:|---:|
| `logreg-tfidf:default-threads` | 3 | 1.234 [0.275, 2.192] | 1,179.0 [714.005, 1,643.9] | 14,129 | 583,060 |
| `logreg-tfidf:one-thread` | 3 | 1.560 [0.810, 2.310] | 875.992 [741.991, 1,010.0] | 14,185 | 583,060 |
| `svm-tfidf:default-threads` | 3 | 2.007 [1.197, 2.816] | 749.182 [550.431, 947.934] | 17,107 | 563,881 |
| `svm-tfidf:one-thread` | 3 | 2.027 [1.598, 2.456] | 640.226 [529.842, 750.610] | 17,090 | 563,881 |

**Paired comparisons.**

| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |
|---|---|---:|---|---:|---:|---:|---:|---|
| logreg-tfidf: default threads minus one thread (throughput) | seed | 302.9711 | -267.7023 to 873.6445 | 0.1498 | 0.4493 | n/a | 3 | inconclusive |
| logreg-tfidf: default threads minus one thread (p95 latency) | seed | -0.3261 | -1.2761 to 0.6239 | 0.2777 | 0.5555 | n/a | 3 | inconclusive |
| svm-tfidf: default threads minus one thread (throughput) | seed | 108.9564 | 15.5547 to 202.3582 | 0.0375 | 0.1499 | n/a | 3 | inconclusive |
| svm-tfidf: default threads minus one thread (p95 latency) | seed | -0.0205 | -0.8131 to 0.7722 | 0.9217 | 0.9217 | n/a | 3 | inconclusive |

**Measured findings.**

- **logreg-tfidf: default threads minus one thread (throughput)**: 302.9711 (95% CI -267.7023 to 873.6445; paired t p=0.1498; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **logreg-tfidf: default threads minus one thread (p95 latency)**: -0.3261 (95% CI -1.2761 to 0.6239; paired t p=0.2777; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **svm-tfidf: default threads minus one thread (throughput)**: 108.9564 (95% CI 15.5547 to 202.3582; paired t p=0.0375; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **svm-tfidf: default threads minus one thread (p95 latency)**: -0.0205 (95% CI -0.8131 to 0.7722; paired t p=0.9217; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.

- `logreg-tfidf` throughput ratio (one thread / default): 0.743. This is a single-host, in-process measurement.
- `svm-tfidf` throughput ratio (one thread / default): 0.855. This is a single-host, in-process measurement.
- Charts in this section: `exp10-latency.svg`, `exp10-throughput.svg`.

## Statistical reading guide

- Seed-level comparisons use a two-sided paired t interval over seeds. Wilcoxon signed-rank is reported as a secondary check.
- With five paired seeds, an exact two-sided Wilcoxon test cannot reach p<0.05. A non-significant result is not evidence of equivalence.
- Frozen studies use paired record bootstrap and exact McNemar. These are descriptive because the artifact represents one training seed.
- Multiple seed-level comparisons within an experiment receive a Holm adjustment; the unadjusted paired t p-value remains the primary row.
