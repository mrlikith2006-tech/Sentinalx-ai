# Phase 4 literature review

**Scope**: defensive security for LLM-integrated applications, RAG systems, and
autonomous agents. **Method**: targeted searches of arXiv, ACM DL, NeurIPS/ICML/
ICLR proceedings, USENIX, NDSS, NIST, OWASP; ~31 verified references in
`../references.bib`. Inclusion: peer-reviewed or authoritative technical sources
directly relevant to a defensive Zero Trust multi-agent framework. Exclusion:
marketing material, unverified blogs, non-defensive attack tooling.

**Honesty note**: this is a focused review (~31 sources), not an exhaustive
systematic review; it does not support "first of its kind" claims.

## 1. LLM and agent security

- **Indirect prompt injection** — Greshake et al., AISec 2023, DOI
  10.1145/3605764.3623985 (peer-reviewed workshop). Shows retrieved data can
  carry adversarial instructions; taxonomy of impacts (data theft, worming,
  ecosystem contamination). Demonstrated on Bing Chat and synthetic apps.
  *Relevance*: motivates treating all retrieved content as untrusted — the core
  assumption of our pipeline.
- **Universal transferable attacks** — Zou et al., arXiv 2307.15043 (preprint).
  Gradient+greedy suffix search transfers across aligned models incl. closed
  systems. *Relevance*: adaptive, non-static defenses are needed.
- **AgentPoison** — Zou et al., NeurIPS 2024 (peer-reviewed). Backdoor
  poisoning of agent memory/RAG knowledge bases, ≥80% ASR, no fine-tuning.
  *Relevance*: direct evidence that knowledge stores are an attack surface —
  motivates integrity/trust/isolation controls.
- **InjecAgent** — Zhan et al., ACL 2024 Findings (peer-reviewed). Benchmark of
  indirect prompt injections in tool-integrated agents. *Relevance*: evaluation
  methodology for agent-level injection.
- **HarmBench / AgentHarm** — Mazeika et al., ICML 2024; Andriushchenko et al.,
  arXiv 2410.09024. Standardized harmfulness evaluation for LLMs/agents.
  *Relevance*: benchmark-design precedent; our work is defensive, not
  red-teaming.
- **Universal adversarial triggers** — Wallace et al., EMNLP 2019 (peer-reviewed).
  Token-level triggers flip model behavior. *Relevance*: input-layer threats
  our text validation must screen.
- **Multi-agent frameworks** — AutoGen (arXiv 2308.08155, preprint), CAMEL
  (NeurIPS 2023, peer-reviewed). *Relevance*: the collaborative topologies our
  authorization layer must govern.

## 2. Retrieval and knowledge integrity

- **RAG** — Lewis et al., NeurIPS 2020 (peer-reviewed). Foundational
  retrieval-augmented generation. *Relevance*: the pipeline we secure.
- **Seven failure points in RAG** — Barnett et al., arXiv 2401.05856 (preprint).
  Catalogs retrieval/grounding/citation failure modes. *Relevance*: maps to our
  citation-verification and integrity controls.
- **Corrective RAG / Graph RAG** — Yan et al., arXiv 2401.15884;
  Edge et al., arXiv 2404.16130 (preprints). Improve retrieval quality.
  *Relevance*: complementary to, not substitutes for, security controls.
- **PoisonedRAG** — Zou et al., arXiv 2402.07867 (preprint). Knowledge-
  corruption attacks on RAG corpora. *Relevance*: evidence for source-trust and
  integrity requirements.

## 3. Privacy-preserving AI and sensitive-data detection

Published benchmarks for multilingual PII/redaction are thin; our synthetic
fixtures fill a gap but are not a substitute for licensed corpora. Relevant
context: NIST AI RMF 1.0 and GenAI Profile (NIST AI 600-1, 2024) frame privacy
risk management; EU AI Act (Reg. 2024/1689) imposes record-keeping duties.
OWASP Top 10 for LLM Apps 2025 ranks prompt injection and sensitive-information
disclosure as leading risks. Membership-inference (Shokri et al., IEEE S&P
2017, peer-reviewed) and training-data extraction (Carlini et al., USENIX Sec
2021, peer-reviewed) bound what "privacy" can guarantee — we claim detection
and redaction, not anonymity.

## 4. Zero Trust, governance, explainability

- **NIST SP 800-207** (2020): Zero Trust Architecture — per-resource authZ,
  continuous verification. *Relevance*: our authorization boundary.
- **NIST AI RMF 1.0 / AI 600-1**: govern/map/measure/manage functions.
- **EU AI Act 2024/1689**: risk-tiered obligations.
- **Explainability**: LIME (Ribeiro et al., KDD 2016) and SHAP (Lundberg & Lee,
  NeurIPS 2017) — peer-reviewed; our explanations are rule/metadata-based, not
  post-hoc model explanations.
- **HITL**: Amershi et al., CHI 2019 (peer-reviewed) — guidelines for
  human-AI interaction; informs review workflows.

## 5. ML foundations referenced

- **Federated learning**: McMahan et al., AISTATS 2017 (peer-reviewed,
  FedAvg) — context for federated privacy (not implemented).
- **Concept drift**: Gama et al., ACM CSUR 2014; Lu et al., IEEE TKDE 2019
  (peer-reviewed) — motivates adaptive thresholds.
- **Graph security**: Dai et al., arXiv 1806.00076 (preprint) — adversarial
  attacks on graph data; context for planned graph-risk work.
- **Multimodal**: Bailey et al., arXiv 2309.00236 (Image Hijacks, preprint) —
  adversarial images controlling generative models; motivates bounded image
  validation.

## Comparative positioning

| Capability | Closest cited work | Our distinction |
|---|---|---|
| Agent memory/RAG poisoning defense | AgentPoison (attack), PoisonedRAG (attack) | defensive verification pipeline, not attack |
| Prompt-injection defense | OWASP guidance, InjecAgent (benchmark) | composed controls + independent authZ |
| Citation/grounding | Barnett et al. failure taxonomy | implemented verifier with typed states |
| Privacy | NIST/EU frameworks (governance) | implemented detect→redact→residual pipeline |
| Zero Trust for agents | NIST SP 800-207 (network-centric) | applied to agent actions/documents |

No claim of novelty beyond this table is made.
