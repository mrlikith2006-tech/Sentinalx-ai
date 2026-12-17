# Vector store (Qdrant + local adapter)

`vector_store/qdrant_client.py` and `vector_store/access_manager.py` provide
the organization-isolated vector storage layer for Phase 4 RAG.

## Architecture

- **`QdrantVectorStore`** — production adapter over `qdrant-client` 1.15.1
  (local-path mode for dev, `url`+`api_key` for deployments). Lazy import:
  on hosts where grpc native libs are blocked (this environment — App
  Control), construction raises `ConnectionError("qdrant_unavailable:...")`
  rather than importing a broken binding.
- **`LocalVectorStore`** — deterministic in-process adapter with the identical
  async surface for development/tests when Qdrant is unavailable. Brute-force
  cosine scan, non-durable, **not production-ready** — named and documented
  as such per repo stub rules.
- **`VectorAccessManager`** — payload schema validation, query filter
  construction, and independent post-retrieval authorization.

## Access control (three independent layers)

1. **Collection isolation**: `org_<uuid>` per organization.
2. **Query-time filters**: `org_id` equality is mandatory; optional
   `purposes` match and `classification` ceiling filters are applied inside
   the vector query.
3. **Post-retrieval verification**: every returned point's payload is
   re-validated and each distinct `doc_ref` is independently authorized via
   `rag.documents.read` before content references are returned. Denied hits
   are dropped and counted (`denied_retrievals`) — similarity score and
   collection name are never treated as authorization.

## Payload contract (metadata only)

Required: `org_id`, `doc_ref`, `doc_version`, `embedding_version`,
`text_sha256`, `classification`, `purposes`, `indexed_at`. Optional:
`content_ref`, `embedding_model`. **Forbidden keys** (rejected at index and
verify time): `text`, `content`, `prompt`, `answer`, `body`, `raw`, `secret`,
`password`, `email`, `phone`, `ssn`, `token` — raw document text is embedded
for vectorization then discarded; only its SHA-256 persists.

## Operations

`index` (authorized `rag.index`, embedding-dim/finite validation),
`update_document` (delete-then-index new version), `search` (text or vector,
purpose/classification filters, independent verification),
`delete_document` (authorized `rag.delete` + remaining-count verification),
`verify_consistency` (payload audit of org collection),
`create_snapshot`/`recover_snapshot` (Qdrant snapshots; local adapter reports
`unsupported` honestly), `health`, `metrics` (op counts, p50/p95 latency,
denied retrievals), metadata-only event sink (`rag.indexed`, `rag.search`).

## Typed contracts for RAG gateway

`StoreConfig`, `EmbeddingResult` (injected `EmbedFn` — sync or async),
`IndexedDocument`/payload schema, `SearchHit` (doc_ref, version, score,
digests, classification, purposes, content_ref — no text), `StoreMetrics`.

## Environment notes

- `qdrant-client==1.15.1` installed; **grpc native DLL blocked by App
  Control** in this environment, so tests exercise `LocalVectorStore`. Real
  Qdrant deployment requires a host where grpcio loads (or grpc-free HTTP
  client path) — untested here.
- Embedding is an injected port; no embedding model is provisioned — tests
  use a deterministic fake (SHA-256-derived 8-dim vectors).
- Local adapter is single-process brute-force; production needs Qdrant
  server + HNSW (`hnsw_m`, `on_disk` configurable).

## Tests

`tests/test_vector_store.py` — 11 tests: payload validation (forbidden keys,
org mismatch), same-org index/search, cross-org isolation, purpose +
classification filtering, independent authorization denial, index/delete
permission gates, versioned updates, verified deletion, consistency/health,
embedding-dim rejection, metrics.
