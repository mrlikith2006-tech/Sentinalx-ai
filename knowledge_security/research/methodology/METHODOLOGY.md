# SentinelAI X research methodology

Formal methodology for evaluating the Phase 4 defensive security framework.
Companion hypothesis register: `../hypotheses/HYPOTHESES.md`.

## 1. Research question

> Can an adaptive Zero Trust multi-agent security framework improve defensive
> security assessment and prevent unauthorized AI agent actions while
> preserving legitimate task performance and acceptable computational overhead?

Decomposed into falsifiable sub-questions (RQ1–RQ11, see HYPOTHESES.md), each
mapped to controlled comparisons rather than absolute claims.

## 2. Study design

**Type**: controlled comparative experiments + simulation-based evaluation.
**Unit of analysis**: a single assessment decision or agent action within a
scenario episode. **Replication unit**: scenario × seed.

All experiments compare systems on identical synthetic inputs under identical
seeds. No production traffic, real user data, or live attack tooling is used.
Attack scenarios are defensive simulations: benign-vs-adversarial *descriptions*
and policy-violation fixtures, never operational payloads.

## 3. Variables

### Independent variables (manipulated)

| Factor | Levels |
|---|---|
| Classification mode | static rules / adaptive thresholds |
| Assessment topology | single agent / collaborative multi-agent |
| Decision authority | assessment-only / assessment + independent authorization |
| Detector family | traditional ML / transformer-based (DeepSeek contract) |
| Assessment basis | behavioral signals / content-only |
| Risk model | graph-based / non-graph |
| Retrieval pipeline | standard RAG / security-enhanced RAG |
| Privacy processing | detect-only / detect + redact/anonymize |
| Modality | text-only / multimodal (text+image+document) |

### Dependent variables (measured)

- **Security effectiveness**: detection precision/recall/F1, unsupported-claim
  detection, unauthorized-action prevention rate (simulated), false-positive rate.
- **Utility preservation**: task success rate on benign workloads, citation
  correctness, answer quality proxies.
- **Overhead**: p50/p95/p99 latency, throughput, memory, CPU, storage.
- **Privacy outcomes**: residual sensitive-information rate, verbatim leak rate.

### Controlled variables (held constant within a comparison)

- Model versions, embedding versions, detector `model_version` strings.
- Dataset version (`content_sha256`), split assignment, random seed.
- Hardware profile, timeout budgets, batch sizes.
- Policy configuration version (`EngineConfig`/`ScoringConfig` versions).
- Synthetic fixture generation parameters.

### Confounders acknowledged

- Detector recall bounds all downstream redaction/privacy outcomes — reported
  as a limitation, not controlled away.
- Synthetic distribution ≠ production distribution; all claims are scoped to
  the fixture regime.

## 4. Hypotheses

See `hypotheses/HYPOTHESES.md` — H0/H1 pairs for each comparison, all
pre-registered before held-out evaluation. Null hypotheses are retained;
results are reported regardless of direction.

## 5. Experimental conditions

Each experiment defines: **condition cells** (IV level combinations),
**scenario suite** (synthetic workload), **metric battery**, **stopping rule**
(fixed sample count, not "until significant").

### Baseline systems

- **B0 — Unguarded**: direct inference, no Phase 4 controls.
- **B1 — Static rules**: fixed thresholds, single-pass detection.
- **B2 — Assessment-only**: privacy/RAG assessment without authorization gate.
- **B3 — Phase 4 stack as built**: current implementation (the treatment).
- External baselines where feasible: Presidio analyzer (blocked in this
  environment — documented, not substituted silently).

## 6. Datasets

All evaluation uses the governed datasets under `datasets/`:
`citation_synthetic` (15 QA cases), `pii_synthetic` (43 cases),
`redaction_synthetic` (22 records), text-validation fixtures (12 cases),
image/document fixtures generated per-run, vector-store fixtures. Schema and
provenance per `dataset_card.md` and `governance.py`.

**Requirements for future experiments**: minimum 100 cases per cell for
proportion metrics (Wilson CI half-width ≤ ~0.10 at p=0.5); group-disjoint
splits enforced by `partition()`; versioned fixtures only.

## 7. Sample size

Current fixtures are **pilot-scale** (12–43 cases per suite) — sufficient for
functional verification and latency characterization, **not** for confirmatory
hypothesis testing. Confirmatory runs require the expanded datasets noted in
RESEARCH_GAPS.md; until then all hypothesis results are exploratory.

## 8. Evaluation protocol

1. Pre-register hypothesis, metrics, thresholds, and stopping rule
   (this document + HYPOTHESES.md).
2. Fix dataset version + seed; generate/verify fixtures.
3. Run each condition cell N times; record raw outputs (JSON artifacts under
   `results/`).
4. Compute metrics with `research/statistical_analysis/` tooling.
5. Report effect sizes + confidence intervals, not just p-values.
6. Held-out test split is touched **once**, after analysis plan is frozen.

## 9. Statistical analysis

- Proportions: Wilson score intervals; two-proportion z-tests or Fisher exact
  for small counts.
- Paired comparisons (same fixture, two systems): McNemar's test.
- Latency: report p50/p95/p99 + bootstrap CIs; no normality assumptions.
- Multiple comparisons: Holm-Bonferroni correction across the hypothesis
  family; exploratory results labeled as such.
- Effect sizes mandatory (difference in proportions, odds ratio, latency ratio).

## 10. Reproducibility

- Every run records: dataset `content_sha256`, code version (git SHA),
  config versions, seed, Python version, dependency versions, hardware class.
- Results artifacts are JSON under `research/results/` with raw per-case rows.
- Deterministic seeds throughout (`GovernanceConfig.seed`, per-eval seeds).
- No manual result editing; anomalies documented, not silently dropped.

## 11. Ethical considerations

- Synthetic/fictional data only; reserved domains (`example.*`), fictional
  names, test card numbers. No real personal data, credentials, or attack
  payloads anywhere in the pipeline.
- Security experiments are defensive: adversarial fixtures are *descriptions*
  of attack classes, not weaponized inputs.
- Findings are scoped honestly; no claims of production readiness,
  certification, or superiority over external systems without independent
  replication.

## 12. Threats to validity

- **Construct validity**: synthetic "attacks" may not represent real
  adversarial distributions; detector recall bounds downstream claims.
- **Internal validity**: single-machine latency measurements; warmup effects
  mitigated by ≥5 timed repetitions.
- **External validity**: English-centric fixtures; hi/kn coverage limited;
  small samples; no production telemetry.
- **Conclusion validity**: pilot-scale N; multiplicity across 11 RQs;
  exploratory/confirmatory boundary enforced by pre-registration.

## 13. Confirmatory vs exploratory

- **Confirmatory** (pre-registered, held-out): citation grounding (RQ7),
  PII/redaction residual rates (RQ9), org-isolation (part of RQ3), latency
  overhead (RQ11) — once expanded datasets exist.
- **Exploratory** (current): all single-run synthetic evaluations in
  `results/*_v1.json` — functional evidence only, explicitly labeled.

## 14. Coordination

- **DeepSeek (Phase 3)**: consumes `dataset_schema_v1.json`-compatible records
  from `datasets/` via `governance.py`; classification contract
  (`InputClassificationRequest`) is the integration point for RQ4/RQ8.
  DeepSeek's completed experiments are cited as prior work, not re-run here.
- **Cline (digital twin)**: `digital_twin/` scenarios will host the simulation
  harness for RQ2/RQ3/RQ11; this methodology defines the metrics and protocols
  they must implement. Pending — no twin experiments are claimed complete.

## 15. Experiment status registry

| Experiment | RQ | Status |
|---|---|---|
| Citation verification eval | RQ7 | completed (pilot) |
| PII detection eval | RQ9 | completed (pilot) |
| Redaction eval | RQ9 | completed (pilot) |
| Text validation eval | RQ10 | completed (pilot) |
| Static-vs-adaptive classification | RQ1 | pending |
| Single-vs-multi-agent assessment | RQ2 | pending (needs twin harness) |
| Assessment-only vs authorized | RQ3 | pending (needs twin harness) |
| Traditional-vs-transformer detector | RQ4 | pending (needs DeepSeek model) |
| Behavioral-vs-content assessment | RQ5 | pending |
| Graph-vs-non-graph risk | RQ6 | pending |
| Standard-vs-secure RAG | RQ7/RQ8 | partially covered by citation eval |
| Privacy detect-vs-enhanced | RQ9 | partially covered by redaction eval |
| Multimodal-vs-text-only | RQ10 | pending |
| Security-vs-overhead tradeoff | RQ11 | partially covered (latency artifacts) |
