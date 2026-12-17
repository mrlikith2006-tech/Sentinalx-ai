# Phase 4 service interfaces — knowledge_security

Typed service contracts for the Qwen-owned knowledge-security surface. All
interfaces are async, metadata-only, fail-closed, and consume verified
`Identity` (never caller-supplied tenant claims). Protocol profiles follow
`backend/contracts/v1/README.md` (gateway/submission/collection/artifact
profiles). Schema versions are pinned; breaking changes require the v1
approval process.

Conventions: `org_id` = verified organization UUID; all timestamps UTC;
errors use stable codes; timeouts bounded; events are metadata-only.

---

## 1. RAG security assessment
- **Responsibility**: assess a retrieval request end-to-end (query + candidate docs) and return an allow/deny/review decision with reasons.
- **Request**: `RagAssessmentRequest{request_id, query_ref, candidate_refs[], purpose, max_classification}`.
- **Response**: `RagAssessmentReport{decision: allow|deny|review, per_doc findings[], risk_signals[], confidence, assessment_id}`.
- **Protocol**: gateway async port (`RagSecurityPort`) or artifact profile.
- **AuthN**: verified Identity via credential→identify port. **AuthZ**: `rag.assess` action.
- **Errors**: 401 unauthenticated, 403 denied, 422 invalid, 503 unavailable/timeout.
- **Timeout**: 3 s per call (gateway profile). **Failure**: fail closed — no assessment ⇒ withhold.
- **Dependencies**: identity, authorization, optional classifier/privacy ports.
- **Example req**: `{"query_ref":"q-1","candidate_refs":["d-1"],"purpose":"audit"}` → `{"decision":"allow","findings":[...]}`.
- **Version**: contract 1.0.0. **Privacy**: no raw query/doc text in reports. **Acceptance**: deny on missing authZ; metadata-only evidence.

## 2. Document registration
- **Responsibility**: register document metadata + content digest into the org-scoped catalog before indexing.
- **Request**: `RegisterDocument{doc_ref, doc_version, content_sha256, classification, purposes[], source_ref, content_ref?}`.
- **Response**: `RegistrationReceipt{doc_ref, registered_at, status}`.
- **Protocol**: submission profile (HTTPS JSON) or internal adapter.
- **AuthN/AuthZ**: `documents.register`. **Errors**: 401/403/422/503; duplicate → 409 or idempotent receipt.
- **Timeout**: 3 s. **Failure**: reject; never partially register.
- **Dependencies**: catalog store (backend-owned persistence).
- **Example**: register → `{"status":"registered","doc_ref":"..."}`.
- **Version**: 1.0.0. **Privacy**: stores digests/metadata, never content. **Acceptance**: cross-org doc_ref invisible.

## 3. Document integrity verification
- **Responsibility**: verify a document's bytes against its registered digest/provenance before use.
- **Request**: `IntegrityCheck{doc_ref, observed_sha256, declared_format?}`.
- **Response**: `IntegrityResult{intact: bool, reason: ok|digest_mismatch|missing|unverifiable}`.
- **Protocol**: artifact/gateway port. **AuthZ**: `documents.verify`.
- **Timeout**: 3 s. **Failure**: `unverifiable` ⇒ treat as not intact (fail closed).
- **Dependencies**: catalog + hashing (no external calls).
- **Example**: tampered bytes → `{"intact":false,"reason":"digest_mismatch"}`.
- **Version**: 1.0.0. **Privacy**: hashes only. **Acceptance**: mismatch always reported.

## 4. Knowledge source trust assessment
- **Responsibility**: assign/return a trust tier for a source_ref within an org.
- **Request**: `TrustQuery{source_ref}`. **Response**: `TrustAssessment{tier: high|medium|low|unknown, basis[], assessed_at}`.
- **Protocol**: artifact port. **AuthZ**: `sources.read`.
- **Timeout**: 3 s. **Failure**: unknown tier ⇒ lowest trust (fail closed).
- **Dependencies**: source catalog. **Privacy**: metadata only.
- **Acceptance**: unverifiable source never returns `high`.

## 5. Authorized retrieval validation
- **Responsibility**: confirm a principal may retrieve a specific document/content_ref before content is returned.
- **Request**: `RetrievalAuthz{doc_ref, content_ref?, purpose}`.
- **Response**: `Check{permitted: bool, reason_code}`.
- **Protocol**: gateway port → Zero Trust policy. **AuthZ**: `rag.documents.read` per doc.
- **Timeout**: 3 s; denial ⇒ no content. **Failure**: unavailable ⇒ deny.
- **Dependencies**: Devin's authorization engine (delegation, not duplication).
- **Acceptance**: independent of similarity score and collection name.

## 6. Citation verification
- **Responsibility**: verify that claims in a response are supported by cited sources; distinguish citation existence from evidential support.
- **Request**: `CitationRequest{response_text_ref, citations[], claim_refs[]}` (content via resolve port).
- **Response**: `CitationReport{claims[]: {state: SUPPORTED|PARTIALLY_SUPPORTED|UNSUPPORTED|CONTRADICTORY|UNVERIFIABLE, evidence_match, confidence}, summary}`.
- **Protocol**: artifact profile. **AuthZ**: `rag.citations.verify`.
- **Timeout**: 3 s per op. **Failure**: unavailable ⇒ UNVERIFIABLE, never SUPPORTED.
- **Dependencies**: source resolver, privacy port. **Privacy**: digests/positions only.
- **Acceptance**: no claim marked SUPPORTED without matched evidence span.

## 7. Response grounding assessment
- **Responsibility**: aggregate citation + integrity + trust signals into a grounding verdict for a generated response.
- **Request**: `GroundingRequest{response_ref, citation_report_ref, source_trust_refs[]}`.
- **Response**: `GroundingReport{grounded: bool, unsupported_claims, confidence, warnings[]}`.
- **Protocol**: artifact port. **AuthZ**: `rag.grounding.assess`.
- **Failure**: any required input unverifiable ⇒ `grounded:false`.
- **Acceptance**: grounded only when all required checks pass.

## 8. Sensitive information detection
- **Responsibility**: detect PII/sensitive entities in text with classification, positions, confidence.
- **Request**: `DetectionRequest{text_ref|text, language?, thresholds?}`.
- **Response**: `DetectionReport{entities[]: {type, classification, span, confidence}, signals{counts,classes}, model_version}`.
- **Protocol**: artifact/gateway port. **AuthZ**: `privacy.detect`.
- **Timeout**: 3 s. **Failure**: detector error ⇒ UNKNOWN, not clean.
- **Dependencies**: optional NER engine port (unavailable ⇒ rule-based only, flagged).
- **Privacy**: entity values used internally; reports carry types/counts/positions — never values in events.
- **Acceptance**: multilingual limits documented; custom recognizers supported.

## 9. Data redaction
- **Responsibility**: transform text/JSON/documents per field policies (MASK/REMOVE/REPLACE/GENERALIZE/PSEUDONYMIZE) with residual assessment.
- **Request**: `RedactionRequest{input_ref|input, policies, methods, pseudonymizer_ref?}`.
- **Response**: `RedactionResult{output_ref, report{counts,methods,utility,length_ratio}, residual_findings[], requires_review}`.
- **Protocol**: artifact port. **AuthZ**: `privacy.redact`.
- **Failure**: residual sensitive data ⇒ requires_review; never silent pass.
- **Dependencies**: detector, anonymizer vault (protected mappings), policy config.
- **Privacy**: outputs are separate artifacts; originals unchanged; no values in metadata.
- **Acceptance**: residual detector re-run on every output.

## 10. Anonymization / pseudonymization
- **Responsibility**: issue/revoke/resolve protected pseudonym tokens; distinguish irreversible redaction from reversible pseudonymization.
- **Request**: `Pseudonymize{value_ref, scope}` / `Resolve{token, allow_check}` / `Revoke{token}`.
- **Response**: `PseudonymResult{token|value, status}` — resolve gated by explicit allow callback (deny default).
- **Protocol**: internal port (not network-exposed). **AuthZ**: `privacy.pseudonym.*`.
- **Dependencies**: HMAC key (≥32B, injected), vault store (dev: in-memory, non-durable).
- **Privacy**: mappings are personal-data processing; never logged.
- **Acceptance**: deterministic tokens; revocation effective.

## 11. Privacy risk assessment
- **Responsibility**: central orchestration — ingest privacy requests, classify data, evaluate policy, estimate risk, coordinate redaction, emit outcomes.
- **Request**: `PrivacyRequest{items[], purpose, mode: assess|redact}`.
- **Response**: `PrivacyReport{outcome: NO_SENSITIVE_DATA_DETECTED|REDACTION_REQUIRED|HUMAN_REVIEW_REQUIRED|PROCESSING_RESTRICTED|UNKNOWN, per_item[], risk, recommendations[], decision_metadata}`.
- **Protocol**: gateway/artifact port. **AuthZ**: `privacy.assess`.
- **Timeout**: 3 s/item bounded. **Failure**: detector unavailable ⇒ UNKNOWN (fail closed); restricted class ⇒ PROCESSING_RESTRICTED.
- **Dependencies**: detector, redactor, policy loader, central risk `Signals.privacy`.
- **Privacy**: assessment ≠ authorization; metadata-only reports/events.
- **Acceptance**: all five outcomes reachable; history org-scoped and bounded.

## 12. Data retention management
- **Responsibility**: inventory metadata, retention policies, expiration, authorized deletion, exceptions, exports, incidents.
- **Request**: `RetentionOp{op: register|sweep|delete_request|exception|export|report, record_ref?, policy?, ...}`.
- **Response**: typed per-op receipts/manifests (metadata only).
- **Protocol**: artifact/internal port. **AuthZ**: per-op actions (`privacy.records.*`, `privacy.policies.*`).
- **Failure**: approver absent ⇒ exception denied; deletion verified by read-back.
- **Dependencies**: record store (dev: in-memory, non-durable), approver port.
- **Privacy**: never deletes user files; metadata layer only. **Acceptance**: DPDP/GDPR mapping documented as partial.

## 13. Text validation
- **Responsibility**: validate text input — encoding, Unicode, length, language ID, structure, suspicious-content assessment, provenance, consistency.
- **Request**: `TextValidationRequest{items[], declared_format?, language_hint?}`.
- **Response**: `TextValidationReport{per_item: {status: accepted|review_required|rejected|unavailable, language, warnings[], confidence}, summary}`.
- **Protocol**: artifact port. **AuthZ**: `security.text.validate`.
- **Timeout**: 3 s/item. **Failure**: unknown language/control chars ⇒ review_required.
- **Dependencies**: optional Phase 3 classifier (`InputClassificationRequest` contract), PII port.
- **Privacy**: analysis on normalized copy; `source_sha256` binds original.
- **Acceptance**: normalization never alters integrity evidence.

## 14. Image validation
- **Responsibility**: validate PNG/JPEG/WebP/TIFF — format sniffing, size/dimension/pixel limits, safe decode, metadata minimization, OCR/extracted-text ports, provenance, privacy risk.
- **Request**: `ImageItem{item_ref, data|ref, declared_format?}` batch ≤8.
- **Response**: `ImageReport{per_item: {status, format, dims, sha256, metadata_keys[], risk_signals[], review_required}}`.
- **Protocol**: artifact port. **AuthZ**: `security.image.validate`.
- **Failure**: unsupported format ⇒ rejected; OCR port absent ⇒ unavailable+review.
- **Dependencies**: Pillow; optional OCR port (unprovisioned ⇒ unmeasured).
- **Privacy**: EXIF key names only; **no facial ID, attribute inference, surveillance**.
- **Acceptance**: decompression-bomb ceilings enforced.

## 15. Multimodal document scanning
- **Responsibility**: orchestrate PDF/DOCX/TXT/MD/PNG/JPEG — safe parsing, text+embedded-image extraction, page/document assessment, quarantine/review dispositions, separate redacted representations.
- **Request**: `DocumentItem{item_ref, data|ref, declared_format?}` batch.
- **Response**: `DocumentReport{per_doc: {parse_status, status, disposition: accept|human_review|quarantine|reject, pages[], entity_counts, digests, redacted_sha256?}}`.
- **Protocol**: artifact port. **AuthZ**: `security.documents.scan`.
- **Timeout**: per-config budget. **Failure**: parse failure ≠ unsafe — statuses kept distinct; active content ⇒ quarantine.
- **Dependencies**: pypdf, defusedxml/ElementTree, ImageValidator, PiiDetector, optional DataRedactor.
- **Privacy**: originals unchanged; redacted output separate artifact.
- **Acceptance**: "parsing is not confirmation of safety" invariant documented.

## 16. Vector database retrieval
- **Responsibility**: org-isolated embedding index + authorized similarity search with post-retrieval verification.
- **Request**: `IndexDoc{doc_ref, doc_version, text, classification, purposes[]}` / `Search{query|vector, purpose?, max_classification?, limit}` / `Delete{doc_ref}`.
- **Response**: `SearchHit[]{doc_ref, doc_version, score, text_sha256, classification, purposes, content_ref}` — never raw text.
- **Protocol**: internal adapter port (Qdrant local/remote or `LocalVectorStore` dev adapter).
- **AuthZ**: `rag.index`, `rag.documents.read`, `rag.delete` per operation.
- **Timeout**: 5 s/store call. **Failure**: store unavailable ⇒ no results (fail closed).
- **Dependencies**: Qdrant (grpc blocked in this env ⇒ local adapter used); embedding port (injected).
- **Privacy**: forbidden payload keys enforced; org_id filter + independent authZ.
- **Acceptance**: cross-org retrieval impossible; collection name never sole control.

## 17. Research experiment metadata
- **Responsibility**: publish minimized dataset/experiment references (IDs, digests, versions, seeds) — never raw datasets.
- **Request/Response**: `ExperimentMeta{experiment_id, dataset_version, seed, metrics_refs[]}` → receipt; `GET` collection returns Experiment records.
- **Protocol**: collection profile (HTTPS GET) + internal publish.
- **AuthZ**: org-scoped read. **Privacy**: metadata only.
- **Acceptance**: tenant filtering verified; no raw data in payloads.

## 18. Benchmark result retrieval
- **Responsibility**: serve versioned benchmark/analysis artifacts (metrics tables, figure refs) to dashboards and CI.
- **Request**: `BenchmarkQuery{benchmark_id, version}` → `BenchmarkResult{metrics{}, artifacts[], limitations[]}`.
- **Protocol**: collection profile. **AuthZ**: `research.read`.
- **Privacy**: aggregate metrics only. **Acceptance**: results carry sample sizes and caveats.

---

## Shared constraints

- No raw documents, prompts, embeddings, credentials, or PII values in any
  response, event, log, or fixture.
- Every interface fails closed on missing/denied/unavailable authorization.
- Timeouts bounded; no retry loops on authorization denials.
- Version compatibility: all contracts 1.0.0; additive changes need
  compatibility evidence; breaking changes need Codex + affected-owner approval.
