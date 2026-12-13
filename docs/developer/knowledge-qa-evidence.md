# Phase 4 Knowledge Security — QA Evidence

Owner: Qwen (`knowledge_security/`). QA author: GitHub Copilot.
Branch: `feature/quality-assurance`. All fixtures synthetic; only the
approved in-process `LocalVectorStore` and deterministic fake embedders
were used. No real vector DB, credentials, documents, or network calls.

## New test files (172 tests)

| File | Tests | Area |
|---|---|---|
| `tests/unit/test_knowledge_contracts_qa.py` | 21 | request/document/source schema bounds; `scoped`, `relevance`, `valid_context`, `intact`, `grounded`, `extract_claims` |
| `tests/unit/test_knowledge_document_pipeline_qa.py` | 38 | `validate_document` formats/limits + `DocumentIntegrityService` lifecycle |
| `tests/unit/test_knowledge_source_trust_qa.py` | 21 | `assess_source` classifications, missing/stale/future evidence, trust≠grant, `SourceRegistry` |
| `tests/unit/test_knowledge_retrieval_qa.py` | 41 | `RetrievalValidator.evaluate` full failure matrix + `EmbeddingSimilarity` |
| `tests/unit/test_knowledge_citation_qa.py` | 26 | `CitationVerifier.verify`, `conservative_match`, TOCTOU, timeouts |
| `tests/unit/test_knowledge_vector_store_qa.py` | 44 | payload validation, filters, post-retrieval authz, `LocalVectorStore` |
| `tests/integration/test_knowledge_rag_gateway_qa.py` | 21 | `RagGateway.evaluate` stage ordering + failure matrix |
| `tests/security_regression/test_knowledge_invariants.py` | 12 | six mandatory invariants across real implementations |
| `tests/api_contract/test_knowledge_schemas_qa.py` | 16 | closed/frozen DTO schemas, metadata-only reports |

## Requirement → test mapping

1. **RAG request validation** — `TestRagRequestValidation` (query/limit/source bounds, digest pattern, duplicate refs via `invalid_query`), gateway `invalid_query`/`identity_mismatch`.
2. **Agent identity references** — `identity_mismatch` in retrieval + gateway + citation verifier tests.
3. **Independent retrieval authorization** — `TestAuthorizationEnforcement` (rag.retrieve/rag.read/rag.context.deliver/approval_required all fail closed).
4. **Source registration** — `SourceRegistry` scope checks; gateway `source_untrusted`.
5. **Document registration** — `TestIntegrityLifecycle` register/validate/review flow.
6. **Format validation** — 7 approved formats accepted; exe/empty/control-char/bad-JSON/NaN/docx-with-macro-XXE/path-escape rejected.
7. **Size validation** — `ParserLimits` byte/char/page/entry/expanded/timeout/memory bounds enforced.
8. **Integrity verification** — sha256 raw digest, tamper→QUARANTINED, `integrity_failed`/`integrity_mismatch` paths.
9. **Version tracking** — re-registration bumps `version`, records `previous_sha256`, `changed`.
10. **Provenance tracking** — `provenance_ref` required on Registration; `ContextProvenance` emitted per doc.
11. **Duplicate handling** — `duplicate_of` detection + retrieval digest dedup (`duplicate_count`).
12. **Lifecycle states** — REGISTERED→PENDING_VALIDATION→VERIFIED/QUARANTINED/REJECTED/REVOKED/EXPIRED transitions tested.
13. **Source trust assessment** — `assess_source` factor model, weighted coverage, classifications.
14. **Missing trust evidence** — UNKNOWN classification, `observation().available=False`, `score=None`; never RESTRICTED-as-score.
15. **Retrieval scope validation** — `scoped()` org/collection/source checks; `scope_denied`.
16. **Org isolation** — cross-org docs/manifests denied; `LocalVectorStore` org collections.
17. **Semantic relevance** — `relevance` lexical overlap, `lexical_similarity`, `EmbeddingSimilarity` cosine (hand-verified, bounded [0,1]).
18. **Retrieved-context validation** — `valid_context` limits/control chars; `invalid_context`.
19. **Citation verification** — per-citation authz, manifest match, version match, TOCTOU `source_changed`.
20. **Grounding** — `grounded()` verbatim containment; `grounding_failed` on fabrication; paraphrase rejected.
21. **Unsupported claims** — uncited → UNSUPPORTED + `missing_citation`/`missing_support` warnings.
22. **Missing-evidence handling** — `source_unavailable`, timeouts → UNVERIFIABLE, never SUPPORTED.
23. **Vector collections** — per-org collection naming, `ensure_collection`, consistency check.
24. **Authorized indexing** — `rag.index` grant required; payload validation before store.
25. **Authorized similarity retrieval** — org/purpose/classification filters + `verify_points` per-doc `rag.documents.read`.
26. **Document revocation** — `rag.delete` grant, post-delete exclusion from search.
27. **Vector DB unavailability** — `unavailable` status, fail-closed; authz-store failure denies points.
28. **Gateway timeout** — `asyncio.timeout` → `timeout` status, no output; constructor bounds 0<t≤30.

## Mandatory invariants — all pass (`test_knowledge_invariants.py`)

- Unauthorized documents never returned (authz deny → empty `documents`).
- Revoked docs excluded (delete → search empty).
- Retrieved content cannot grant permissions (injection-like text inert; only fixed action names reach authorizer).
- Source trust cannot override authorization (VERIFIED trust + deny → denied; trust DTO has no permission fields).
- Missing evidence ≠ verified support (`exists=None`, UNVERIFIABLE/UNSUPPORTED only).
- Semantic similarity ≠ factual proof (`similarity_only`/`no_match` never SUPPORTED; `grounded` is extractive-only).

## Verified

- `pytest tests/` → **1303 passed, 1 skipped, 2 xfailed, 1 failed** (61s).
  Sole failure: intentional `test_release_contract_manifest` freeze-drift (R-09, Codex-owned, unchanged).
- `ruff check tests/` → clean.
- Owner suites untouched; all tests use mocks/`LocalVectorStore` only.

## Observations for Qwen (non-blocking)

- **O-1**: `SearchHit`, `IndexedDocument`, `StoreMetrics` use `ConfigDict(frozen=True)` without `extra="forbid"` — inconsistent with the `Evidence` closed-schema convention; extra keys silently dropped. Recorded in `test_search_hit_extra_fields_silently_dropped_observation`.
- **O-2**: `QdrantVectorStore` untestable in this environment — `qdrant_client`/`grpc cygrpc` DLL blocked by Application Control. `LocalVectorStore` covers the same async surface; Qdrant paths remain owner-CI dependent.
- **O-3**: `DocumentIntegrityService.validate` requires byte-identical data to the registered digest; format-invalid content reaches QUARANTINED only after the digest check passes — correct but worth noting for callers.
- **O-4**: `multimodal/` validators (image/document scanner) have owner suites (`test_image_validator`, `test_document_scanner`) but were not re-tested here — outside the 28 listed areas.
- **O-5**: `privacy_engine` exercised via gateway privacy port mocks; its own owner suite (`test_privacy_engine.py`) covers engine internals — no duplication added.

## Performance note

`LocalVectorStore` is in-memory O(n) cosine scan — fine for tests, not a benchmark. No retrieval-quality metrics fabricated; `relevance`/cosine scores are deterministic functions verified by hand-checkable cases.
