# Hypothesis register — SentinelAI X Phase 4

Pre-registered hypotheses for the primary research question (see
`../methodology/METHODOLOGY.md`). Each entry fixes H0/H1, variables, metrics,
test, and decision rule **before** held-out evaluation. Results are reported
in both directions; hypotheses are never revised post-hoc to fit outcomes.

Status tags: **[P]** proposed, **[C]** completed (pilot-scale), **[X]** pending
(expanded data / external dependency required).

Significance level: α = 0.05 family-wise (Holm-Bonferroni across confirmatory
tests). Pilot runs are exploratory and use descriptive statistics only.

---

## RQ1 — Static vs adaptive defensive classification **[P]**

- **H0₁**: Adaptive thresholding does not change classification F1 vs static
  thresholds on the same fixtures.
- **H1₁**: Adaptive thresholds improve F1 by ≥ 0.05 without increasing
  false-positive rate by > 0.02.
- **IV**: classification mode (static / adaptive).
- **DV**: precision, recall, F1, FPR, per-class confusion.
- **Metrics**: entity-level and document-level F1 on pii_synthetic +
  text-validation fixtures.
- **Test**: paired McNemar on per-record correctness; bootstrap CI on ΔF1.
- **Decision rule**: reject H0₁ if ΔF1 ≥ 0.05 with CI excluding 0 and ΔFPR
  ≤ 0.02.

## RQ2 — Single-agent vs collaborative multi-agent assessment **[X]**

- **H0₂**: Multi-agent assessment yields the same unauthorized-action
  prevention rate as single-agent assessment at equal total compute.
- **H1₂**: Multi-agent assessment improves prevention rate by ≥ 10 percentage
  points on collaborative-attack scenarios.
- **IV**: topology (single / multi-agent roles: detector, verifier, authorizer).
- **DV**: prevention rate, benign task success, added latency, token/compute cost.
- **Requires**: Cline's digital-twin scenario harness (`digital_twin/scenarios`).
- **Test**: two-proportion z-test on simulated episodes; latency compared at
  matched compute budgets.
- **Decision rule**: reject H0₂ if prevention Δ ≥ 0.10 (CI excludes 0) and
  benign success degrades ≤ 0.02.

## RQ3 — Independent authorization vs assessment-only **[X]**

- **H0₃**: Assessment-only gating prevents the same fraction of unauthorized
  actions as assessment + independent authorization.
- **H1₃**: Adding an independent authorization layer reduces successful
  unauthorized actions by ≥ 50% relative.
- **IV**: decision architecture (assessment-only / + Zero Trust authorization).
- **DV**: unauthorized-action success rate, false-denial rate on legitimate
  actions, audit completeness.
- **Requires**: simulation harness; uses `backend.core.risk_engine` signals +
  `security.zero_trust` policy path — assessment never replaces authorization.
- **Test**: Fisher exact on simulated attack/benign episodes; report both
  error types (fail-open vs fail-closed asymmetry is itself a finding).
- **Decision rule**: reject H0₃ if unauthorized success ratio ≤ 0.5× baseline.

## RQ4 — Traditional ML vs transformer-based classification **[X]**

- **H0₄**: Transformer-based classification (DeepSeek `INPUT_CLASSIFICATION`
  contract) does not outperform the rules/heuristic baseline on defensive
  categories.
- **H1₄**: Transformer classification improves macro-F1 by ≥ 0.05 on
  SUSPICIOUS_INPUT/POLICY_VIOLATION/PRIVACY_RISK.
- **IV**: detector family.
- **DV**: per-category P/R/F1, calibration, latency, artifact-hash provenance.
- **Requires**: provisioned Phase 3 model via `InputClassificationRequest`;
  `DeepSeekTextClassifier` is the integration point. No retraining here.
- **Test**: per-category F1 differences with bootstrap CIs; latency ratio
  reported separately (effectiveness and overhead are distinct hypotheses).

## RQ5 — Behavioral intelligence vs non-behavioral assessment **[P]**

- **H0₅**: Adding behavioral signals (request rate, tool-call sequences,
  session entropy) does not improve anomaly detection vs content-only
  assessment.
- **H1₅**: Behavioral augmentation improves BEHAVIORAL_ANOMALY recall by
  ≥ 0.15 at fixed FPR.
- **IV**: signal set (content-only / +behavioral).
- **DV**: recall@fixed-FPR, time-to-detection in simulated episodes.
- **Datasets**: synthetic behavioral traces (to be generated under
  `datasets/synthetic/`); no real telemetry.
- **Test**: recall difference at matched FPR operating points.

## RQ6 — Graph-based vs non-graph risk estimation **[P]**

- **H0₆**: Graph-based risk propagation does not improve risk-ranking quality
  vs flat per-entity scoring.
- **H1₆**: Graph propagation improves top-k risky-entity precision by ≥ 0.10
  on multi-hop synthetic graphs.
- **IV**: risk model (flat / graph propagation over entity-relation graphs).
- **DV**: precision@k, Kendall τ on risk ordering, added compute.
- **Requires**: synthetic graph fixtures; `ml_engine/graph_intelligence`
  contracts where applicable.

## RQ7 — Standard RAG vs security-enhanced RAG **[C pilot / X confirmatory]**

- **H0₇**: Security-enhanced retrieval (citation verification, integrity,
  source-trust checks) does not reduce unsupported-claim rate vs standard
  retrieval on identical corpora.
- **H1₇**: Enhanced pipeline reduces unsupported claims by ≥ 30% relative
  while reducing citation precision by ≤ 0.05.
- **IV**: pipeline (standard / +citation_verifier + integrity + trust).
- **DV**: unsupported-claim rate, citation precision/recall, grounding score,
  end-to-end latency.
- **Status**: pilot evidence exists (`citation_synthetic_v1.json`:
  unsupported-detection recall 100%, FPR 50% on n=4 supported cases —
  underpowered; confirmatory run pending expanded fixtures).

## RQ8 — Privacy detection vs privacy-enhanced processing **[C pilot / X]**

- **H0₈**: Detect-and-report alone leaves the same residual sensitive-
  information rate as detect + redact/anonymize.
- **H1₈**: Enhanced processing reduces verbatim leaks and detector-visible
  residuals to ≤ 1% on covered formats.
- **IV**: processing mode (assess / redact).
- **DV**: verbatim leak rate, residual detection rate, utility (length
  ratio, review rate).
- **Status**: pilot (`redaction_synthetic_v1.json`: 0% leaks/residuals on
  fixtures — optimistic bound; confirmatory needs harder negatives).

## RQ9 — Multimodal vs text-only security assessment **[P]**

- **H0₉**: Multimodal validation does not detect additional risks vs
  text-only validation on mixed-modality fixtures.
- **H1₉**: Multimodal pipeline detects image-embedded and document-level
  risks missed by text-only path (detection lift ≥ 0.10 on composite cases).
- **IV**: modality coverage.
- **DV**: risk detection rate by modality, added latency/bytes processed.

## RQ10 — Effectiveness vs computational overhead **[C partial / X]**

- **H0₁₀**: Security controls impose no measurable latency/throughput cost
  vs unguarded baseline.
- **H1₁₀**: Phase 4 stack adds ≤ 50 ms p95 per assessment and ≤ 2× storage
  overhead for metadata.
- **IV**: pipeline on/off.
- **DV**: p50/p95/p99 latency, throughput, memory, index size.
- **Status**: pilot latencies recorded per-module (all sub-ms to ~0.4 ms);
  end-to-end stack overhead pending integration benchmark.

## RQ11 — (reserved) Cross-cutting replication **[P]**

- Independent replication of RQ1–RQ10 on a held-out fixture generation seed
  and, where licensed, a public corpus slice. Guards against fixture
  overfitting — the primary internal-validity threat.

---

## Predefined evaluation criteria (frozen)

| Outcome | Criterion |
|---|---|
| Accept framework claim | ≥ 4 of RQ1–RQ10 confirmatory hypotheses supported at α=0.05 with acceptable overhead |
| Partial support | 2–3 supported, others inconclusive |
| Reject | ≤ 1 supported or overhead exceeds H1₁₀ bound |
| Inconclusive | Underpowered (< required N) — report, do not reinterpret |

These criteria were fixed before inspecting held-out results and will not be
changed to accommodate outcomes. Negative results are reported as findings.
