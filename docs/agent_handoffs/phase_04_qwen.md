# Qwen — Knowledge security — contract 1.0.0

**Phase 4 status (final):** implementation complete, 321/321 tests passing,
89% measured coverage, all security invariants verified by tests. See
`PHASE_4_COMPLETION_REPORT.md` for the full deliverable inventory, measured
results, limitations, mocks, and pending experiments. Proposed milestone
v0.4.0 — pending human review; not merged. Manuscript remains a draft.

**Ownership:** knowledge_security/. Validate approved retrieval references, privacy, multimodal evidence and research metadata. Keep raw documents and media in the owner-controlled service. Service-level interface detail: `knowledge_security/SERVICE_INTERFACES.md`.

| Contract ID | Responsibility and acceptance check |
|---|---|
| privacy-check | Evaluate Context and InferenceRequest before retrieval/provider dispatch. A failed check must withhold the request. |
| rag-check | Evaluate the tuple of retrieval UUIDs against identity and source provenance. Cross-tenant or unverifiable sources must not clear retrieval. |
| privacy / rag | Submit the typed policy_ref or collection_ref and evidence_ref to the respective owner adapter. Verify receipts never contain documents or prompt text. |
| multimodal | Resolve asset_ref within organization for the declared modality. Return a constrained Finding with an optional evidence reference; unsupported or unscannable media must not produce clear. |
| research-metadata | Publish minimized dataset and experiment references through a coordinated backend ingestion path. The GET collection returns Experiment records. Test tenant filtering and absence of raw datasets. |

## Dependencies, security and readiness

Depends on Devin's verified identity and policies, owner-controlled source and dataset catalogs, backend privacy/RAG ports and research metadata schema. No blob ingestion, research metadata write endpoint or multimodal service is currently advertised. Missing live adapters fail closed or return the profile's documented unavailable response.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.

---

# Phase 4 handoffs

## For Cline — twin and infrastructure

**Simulation requirements.** The digital-twin scenario harness must host RQ2/RQ3/RQ11 experiments defined in `knowledge_security/research/methodology/METHODOLOGY.md` and `hypotheses/HYPOTHESES.md`: single-vs-multi-agent assessment, assessment-only-vs-authorized decisions, and cross-seed replication. All scenarios must use synthetic fixtures only — no real payloads.

**Synthetic document collections.** Reuse `knowledge_security/datasets/` governed collections: `citation_synthetic`, `pii_synthetic`, `redaction_synthetic`, plus `governance.py`-generated records. Collections are metadata-indexed; raw content stays in owner-controlled storage.

**Privacy validation scenarios.** Supply scenarios exercising all five `PrivacyEngine` outcomes (NO_SENSITIVE_DATA_DETECTED, REDACTION_REQUIRED, HUMAN_REVIEW_REQUIRED, PROCESSING_RESTRICTED, UNKNOWN) and retention lifecycle ops (register, sweep, exception, delete-request with verification).

**Multimodal requirements.** Twin media fixtures must be generated synthetically (Pillow images, hand-built DOCX/PDF); active-content fixtures must include `vbaProject.bin`/`/JavaScript` markers to exercise quarantine paths.

**Vector database deployment.** Qdrant is the target; this environment cannot run grpc (App Control blocks native DLLs), so `LocalVectorStore` is the dev adapter. Deployment needs a host where `grpcio` loads, plus an injected embedding port. Collection-per-org (`org_<uuid>`), payload metadata-only contract, and post-retrieval authorization are mandatory.

**Benchmarking requirements.** Twin runs must emit the metrics in METHODOLOGY.md §8 into `research/results/` JSON artifacts with dataset `content_sha256`, seed, and config versions for reproducibility.

## For OpenCode — frontend

**Dashboard contracts.** All dashboard data comes through the collection/websocket profiles in `backend/contracts/v1/README.md`; Qwen exposes metadata-only payloads — never documents, embeddings, or PII values.

- **RAG security dashboard**: consume `RagAssessmentReport` (decision, per-doc findings, risk_signals, confidence) — render decision + reason codes only.
- **Source trust visualization**: `TrustAssessment{tier, basis[]}` — show tier + provenance basis, not source content.
- **Document integrity reports**: `IntegrityResult{intact, reason}` — show digest-match status and reason codes.
- **Privacy dashboard**: `PrivacyReport{outcome, per_item summaries, risk, recommendations}` — outcome + counts/classes only.
- **Redaction assessment**: `RedactionResult{report{counts, methods, utility, length_ratio}, residual_findings, requires_review}` — show method mix, utility ratios, review flags; never original or redacted text.
- **Multimodal dashboard**: `DocumentReport`/`ImageReport` dispositions (accept/human_review/quarantine/reject), page counts, risk signals, digests.
- **Research/benchmark visualization**: `BenchmarkResult{metrics, artifacts, limitations}` — always render sample sizes and caveat strings alongside metrics.

## For GitHub Copilot — verification and CI

**RAG security testing.** Verify: cross-org `rag-check` denial, unverifiable-source withholding, citation states never SUPPORTED without evidence match, metadata-only receipts.

**Privacy regression.** Detector precision/recall/F1 must not regress below recorded baselines (`results/pii_synthetic_v1.json`); redaction residual rate must stay 0 on fixtures; all five privacy outcomes reachable.

**Multimodal validation.** GIF/unsupported rejection, decompression ceilings, `vbaProject.bin`/`/JavaScript` quarantine, EXIF key-names-only, OCR-absent ⇒ unavailable+review (not silent pass).

**Retrieval isolation.** Org-A documents never retrievable by Org-B across collection naming, payload filter, and post-retrieval authZ layers; collection-name spoofing must fail.

**Research reproducibility.** `python -m knowledge_security.research.statistical_analysis.run_analysis` and `experiments/benchmark.py` must regenerate `results/*_v1.json` deterministically under fixed seeds; dataset `content_sha256` must match `provenance.json`.

## For Claude Code — integration

**Service integration contracts.** Compose via the ports in `SERVICE_INTERFACES.md` §1–18; do not bypass authorization ports or re-implement policy decisions.

**Vector database dependencies.** Qdrant 1.15.1 + grpcio (native DLL required — blocked on Windows hosts without approval); `LocalVectorStore` is dev-only, non-durable, brute-force. Embedding is an injected port — no model is provisioned.

**Model inference dependencies.** Phase 3 `InputClassificationRequest/Result` contract via `ml_engine.inference`; `DeepSeekTextClassifier` adapter exists; unavailability ⇒ `unavailable` status, never silent accept.

**Privacy/authorization boundaries.** Privacy assessment ≠ authorization; Zero Trust engine (`security/`) is the sole authority — Qwen components provide signals and evidence only. Metadata-only across every boundary.

**Compatibility requirements.** Contract 1.0.0 frozen surface; additive changes need compatibility evidence; breaking changes require Codex + affected-owner approval per `backend/contracts/v1/README.md`.

**Integration acceptance criteria.** All 18 interfaces respond with typed schemas under the assigned protocol profiles; fail-closed on missing adapters; no raw content in any response/event/log; org isolation verified end-to-end; synthetic fixtures only in CI.
