# RAG Security frontend

The public Gateway supports `POST /api/v1/rag`, with `collection_ref` and
`evidence_ref` UUIDs. It requires `rag.submit` and returns an operation
receipt. It can return 501 until the owning service is connected. Acceptance
does not indicate retrieval permission, content delivery, or an assessment
outcome. The generic `GET /api/v1/events` contract supplies a `rag`
producer tag. The timeline filters the loaded Gateway page by that tag
and uses supplied occurrence timestamps. It does not infer RAG provenance for
other producers or imply complete knowledge security history.

## Integration gaps

- Repository and document inventory, registration, upload, document version
  history, provenance, integrity evidence, lifecycle and quarantine actions
  need independently authorized Gateway operations.
- Qwen's internal source trust, retrieval and citation contracts have no
  organization read transport here. The retrieval report must be paired
  with independent authorization evidence before displaying permission.
- Qwen's vector-store health and collection metadata are internal. They
  cannot be inferred from general Gateway readiness or retrieval latency.
- There is no RAG operation polling or result-history route. The generic
  event feed provides no document integrity details or claim evidence.

The optional development preview is a metadata-only illustration. It uses
projections of Qwen's document lifecycle, provenance, source trust, retrieval,
and citation interfaces. It contains no document text, queries, response
text, content references, embeddings, or service credentials. Its labels and
scores are fictional. A similarity score does not prove support. Integrity
verification concerns a document's registered evidence, and trust estimates
reflect source metadata.

## Measured data

Run `python frontend/scripts/project-rag-benchmarks.py` from the repository
root to refresh the dashboard's allowlisted aggregate metrics from Qwen's
committed retrieval and citation studies. The projection excludes document
contents, queries, and individual responses. Citation state accuracy measures
agreement with labeled evidence states. A separately measured response-level
grounding accuracy is unavailable.
