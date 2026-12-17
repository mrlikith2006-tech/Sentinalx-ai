# Phase 4 research gap analysis

Evidence-supported gaps identified from `../literature_review/LITERATURE_REVIEW.md`
and mapped to SentinelAI X status. Gaps are hypotheses about the literature,
not claims of invention.

## Gaps and status

| # | Gap (evidence) | SentinelAI X coverage | Status |
|---|---|---|---|
| G1 | Integrated evaluation of detection + integrity + trust + privacy + access control as one pipeline is rare; most work evaluates single controls or attacks | Full Phase 4 pipeline implemented; E1–E12 benchmark | **Implemented (pilot-tested)**; confirmatory pending |
| G2 | Agent-security literature focuses on attacks (AgentPoison, InjecAgent, PoisonedRAG); defensive composition under independent authorization is under-evaluated | Assessment/authorization separation; RQ3 experiment designed | **Designed, pending** (needs twin harness) |
| G3 | Multilingual PII/redaction benchmarks are thin; published corpora skew English | en/hi/kn probes; hi recall 0.667 measured | **Partial** — real gap confirmed by our own results |
| G4 | Overhead-vs-effectiveness trade-offs for security stacks are under-measured | Component latencies measured (sub-ms); end-to-end pending | **Partial** |
| G5 | Citation verification distinguishing existence vs evidential support is uncommon | Implemented with 5-state claim model | **Implemented (pilot)**; FPR 0.5 on n=4 is a known weakness |
| G6 | Behavioral/anomaly signals for agent security lack standardized evaluation | Behavioral ports designed; no evaluation yet | **Pending** |
| G7 | Graph-based risk propagation for knowledge security is unexplored | Optional design only | **Pending** |
| G8 | Reproducible, seeded, leakage-safe dataset governance for security eval is uncommon | `governance.py` pipeline + dataset cards | **Implemented** |

## Potential research contributions (conditional)

1. A typed, composable defensive pipeline with metadata-only evidence and
   independent post-retrieval authorization — contribution **if** confirmatory
   experiments show it prevents unauthorized actions without utility loss.
2. Pre-registered hypothesis methodology separating confirmatory/exploratory
   results — contribution regardless of outcome direction.
3. Honest negative results (source-trust precision neutrality, Hindi recall
   gap) — publishable as measurement, not as framework superiority.

## Explicit non-claims

- Not claimed: first framework of its kind, production readiness, legal
  compliance, superiority over external systems, statistical significance on
  pilot data.
