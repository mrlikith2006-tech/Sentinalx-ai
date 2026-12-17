# Measured findings

Each bullet is a direct reading of the generated comparison records. No finding is a production security claim, and no citation or external baseline is implied.

## Confirmed measurements

### Experiment 1 - Rules versus traditional machine learning

- **Random forest metadata minus keyword rules**: -0.2600 (95% CI -0.3626 to -0.1574; paired t p=0.0022; Wilcoxon p=0.0625; n=5). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0086. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

### Experiment 3 - Individual detectors versus the hybrid ensemble

- **hybrid:full vs individual:transformer (validation, f1_macro)**: measured difference -0.5231 (95% CI -0.7500 to -0.1845; bootstrap p=0.0010; Holm p=0.0130; exact McNemar p=0.0654; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.
- **hybrid:full vs single:traditional_ml (validation, f1_macro)**: measured difference -0.6049 (95% CI -0.6773 to -0.2937; bootstrap p=<0.0001; Holm p=<0.0001; exact McNemar p=0.0312; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.
- **hybrid:full vs single:transformer (validation, f1_macro)**: measured difference -0.7374 (95% CI -0.9286 to -0.3958; bootstrap p=<0.0001; Holm p=<0.0001; exact McNemar p=0.0078; n=12). the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact.

### Experiment 4 - Behavioral versus non-behavioral classification

- **Full multi-agent minus behavior-only**: 0.0660 (95% CI 0.0480 to 0.0839; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.

### Experiment 7 - Single-agent versus multi-agent classification

- **Full multi-agent minus threat_only**: 0.0588 (95% CI 0.0428 to 0.0749; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus behavior_only**: 0.0660 (95% CI 0.0480 to 0.0839; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus graph_only**: 0.0595 (95% CI 0.0509 to 0.0682; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus multi_no_graph**: 0.0153 (95% CI 0.0041 to 0.0265; paired t p=0.0131; Wilcoxon p=0.0137; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0393.
- **Full multi-agent minus multi_no_behavior**: 0.0233 (95% CI 0.0191 to 0.0276; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Full multi-agent minus multi_stale_graph**: 0.0153 (95% CI 0.0041 to 0.0265; paired t p=0.0131; Wilcoxon p=0.0137; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=0.0393.

### Experiment 9 - Explanation fidelity, stability and overhead

- **Exact Shapley minus KernelSHAP (elapsed ms)**: -0.7184 (95% CI -0.9235 to -0.5133; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.
- **Exact Shapley minus integrated gradients (elapsed ms)**: 1.6999 (95% CI 1.5752 to 1.8246; paired t p=<0.0001; Wilcoxon p=0.0020; n=10). the paired t interval excludes zero under the reported test; Holm-adjusted p=<0.0001.

## Negative, null and inconclusive results

### Experiment 1 - Rules versus traditional machine learning

- **Logistic TF-IDF minus keyword rules**: 0.0657 (95% CI -0.1759 to 0.3074; paired t p=0.4922; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Linear SVM TF-IDF minus keyword rules**: -0.0063 (95% CI -0.2696 to 0.2569; paired t p=0.9498; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Logistic TF-IDF minus keyword rules (macro FPR)**: -0.0167 (95% CI -0.0629 to 0.0296; paired t p=0.3739; Wilcoxon p=0.6250; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

### Experiment 2 - Traditional machine learning versus transformers

- **transformer:modernbert-base vs traditional:logreg-tfidf (test, f1_macro)**: measured difference -0.2000 (95% CI -0.3770 to 0.0758; bootstrap p=0.1450; Holm p=0.4350; exact McNemar p=0.6250; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs traditional:svm-tfidf (test, f1_macro)**: measured difference -0.1286 (95% CI -0.3235 to 0.1143; bootstrap p=0.4770; Holm p=0.4980; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs traditional:rf-metadata (test, f1_macro)**: measured difference 0.1333 (95% CI -0.0741 to 0.3611; bootstrap p=0.2490; Holm p=0.4980; exact McNemar p=0.3750; n=12). the paired record interval does not establish a difference.
- **transformer:modernbert-base vs rules:rule-keyword-tfidf (test, f1_macro)**: measured difference -0.2000 (95% CI -0.3571 to 0.0222; bootstrap p=0.0870; Holm p=0.3480; exact McNemar p=0.6250; n=12). the paired record interval does not establish a difference.

### Experiment 3 - Individual detectors versus the hybrid ensemble

- **hybrid:full vs ablation:without_rule_keyword (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_traditional_ml (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_transformer (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs ablation:without_verified_context (validation, f1_macro)**: measured difference 0.0000 (95% CI 0.0000 to 0.0000; bootstrap p=1.0000; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:rule_keyword (validation, f1_macro)**: measured difference 0.0519 (95% CI -0.1282 to 0.2515; bootstrap p=0.8300; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI -0.0865 to 0.3000; bootstrap p=0.5090; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs individual:traditional_ml (validation, f1_macro)**: measured difference -0.3263 (95% CI -0.4559 to -0.0125; bootstrap p=0.0270; Holm p=0.3240; exact McNemar p=0.2891; n=12). the unadjusted paired record result does not remain below 0.05 after Holm correction; this is a single frozen artifact.
- **hybrid:full vs individual:verified_context (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:rule_keyword (validation, f1_macro)**: measured difference 0.1055 (95% CI 0.0000 to 0.2509; bootstrap p=0.7240; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
- **hybrid:full vs single:statistical_anomaly (validation, f1_macro)**: measured difference 0.1055 (95% CI -0.0865 to 0.3000; bootstrap p=0.5090; Holm p=1.0000; exact McNemar p=1.0000; n=12). the paired record interval does not establish a difference.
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

### Experiment 4 - Behavioral versus non-behavioral classification

- **Behavior agent minus threat agent**: -0.0071 (95% CI -0.0342 to 0.0199; paired t p=0.5650; Wilcoxon p=0.6250; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Behavior agent minus graph agent**: -0.0064 (95% CI -0.0264 to 0.0135; paired t p=0.4834; Wilcoxon p=0.4922; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

### Experiment 5 - Graph versus non-graph classification

- **GCN minus feature-only MLP**: 0.0211 (95% CI -0.0746 to 0.1168; paired t p=0.5737; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **GCN minus graph statistical baseline**: -0.0200 (95% CI -0.1041 to 0.0642; paired t p=0.5462; Wilcoxon p=0.8125; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **GCN minus degree heuristic**: 0.0289 (95% CI -0.0224 to 0.0802; paired t p=0.1930; Wilcoxon p=0.1875; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

### Experiment 6 - Static versus adaptive models under synthetic drift

- **Adaptive minus static after concept drift**: -0.0159 (95% CI -0.0683 to 0.0365; paired t p=0.4466; Wilcoxon p=0.4375; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Adaptive minus static after covariate drift**: 0.0000 (95% CI 0.0000 to 0.0000; paired t p=1.0000; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.
- **Adaptive minus static after label shift**: 0.0000 (95% CI 0.0000 to 0.0000; paired t p=1.0000; Wilcoxon p=1.0000; n=5). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence. Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs.

### Experiment 7 - Single-agent versus multi-agent classification

- **Full multi-agent minus multi_no_threat**: -0.0047 (95% CI -0.0177 to 0.0084; paired t p=0.4389; Wilcoxon p=0.4316; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

### Experiment 8 - Centralized versus federated training

- **Centralized minus federated IID (4 clients)**: -0.0005 (95% CI -0.0017 to 0.0006; paired t p=0.3189; Wilcoxon p=0.2500; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Centralized minus federated non-IID (4 clients, alpha 0.3)**: -0.0005 (95% CI -0.0045 to 0.0034; paired t p=0.7652; Wilcoxon p=0.5566; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Federated IID minus federated non-IID**: 0.0000 (95% CI -0.0047 to 0.0048; paired t p=0.9967; Wilcoxon p=0.8457; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Centralized minus federated failure scenario**: 0.0008 (95% CI -0.0036 to 0.0052; paired t p=0.6854; Wilcoxon p=0.8457; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

### Experiment 9 - Explanation fidelity, stability and overhead

- **Exact Shapley minus KernelSHAP (median fidelity ratio)**: 0.0172 (95% CI -0.3469 to 0.3814; paired t p=0.9172; Wilcoxon p=1.0000; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Exact Shapley minus occlusion (median fidelity ratio)**: 0.0184 (95% CI -0.3099 to 0.3466; paired t p=0.9020; Wilcoxon p=0.6250; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.
- **Permutation minus mean-absolute SHAP (global fidelity)**: 0.0359 (95% CI -0.2999 to 0.3717; paired t p=0.8144; Wilcoxon p=0.9219; n=10). no statistically detectable difference at alpha=0.05; the interval includes zero, which is not evidence of equivalence.

### Experiment 10 - Performance under resource constraints

- **logreg-tfidf: default threads minus one thread (throughput)**: 302.9711 (95% CI -267.7023 to 873.6445; paired t p=0.1498; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **logreg-tfidf: default threads minus one thread (p95 latency)**: -0.3261 (95% CI -1.2761 to 0.6239; paired t p=0.2777; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **svm-tfidf: default threads minus one thread (throughput)**: 108.9564 (95% CI 15.5547 to 202.3582; paired t p=0.0375; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.
- **svm-tfidf: default threads minus one thread (p95 latency)**: -0.0205 (95% CI -0.8131 to 0.7722; paired t p=0.9217; Wilcoxon p=n/a; n=3). inconclusive because fewer than five paired seeds are available.

## What the evaluation does not establish

- It does not establish real-world detection performance: all data and models are synthetic or project-authored.
- It does not establish causal effects of architecture, graph structure or collaboration; those are measured associations under one protocol.
- It does not establish that any explanation is useful to a human reviewer or causally faithful beyond the deletion/perturbation measurements used here.
- It does not establish production latency, throughput or memory: measurements are in-process on one host.
- It does not authorize, deny or change any permission. Every signal remains advisory.
