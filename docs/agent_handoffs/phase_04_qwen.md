# Qwen — Knowledge security — contract 1.0.0

**Ownership:** knowledge_security/. Validate approved retrieval references, privacy, multimodal evidence and research metadata. Keep raw documents and media in the owner-controlled service.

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
