# Secure RAG gateway

This owner-local implementation reuses frozen backend Identity, Authorization,
Check and SecurityEvent types. contracts.py defines internal ports only; it does
not modify public schemas or implement final integration. An independent adapter
must bind each decision to the exact identity, request, action and reference tuple.
The gateway calls authorization for retrieval, document read, generation and release.
Privacy checks are mandatory before retrieval, on context and on generated output.

SourceRegistry is an owner-provisioned in-memory development catalog. Registration
must never be exposed to untrusted request callers. Its manifests must come from a
trusted ingestion process, independently of retrieval hits. Durable catalogs,
registration authentication and deployment wiring are future owner-coordinated work.

Generation receives documents as typed untrusted data. Production generation adapters
must keep these in data fields, never promote content into privileged instructions,
and must not execute tools. The gateway permits only extractive claims whose exact
text occurs in their cited authorized document. This is conservative provenance
grounding, not factual truth or general semantic entailment. Lexical overlap confidence
is a heuristic and does not override access, privacy or integrity checks. Trust scores
are catalog evidence; approval is required regardless of the score.

The overall processing deadline is configurable (default three seconds); terminal
publication has a separate equal deadline. There are no automatic retries or unsafe
fallbacks. Missing/failed mandatory services, invalid context, empty retrieval or
publication failures withhold output. Async adapters must honor cancellation; blocking
parsers/providers require worker isolation outside this module. Caller cancellation
propagates; no durable cancellation receipt is promised. Lifecycle stages are recorded
in the terminal SecurityEvent, without document text or query. Schema-invalid requests
raise Pydantic validation errors before service calls; transport must not log their raw
values. No durable replay/idempotency store is provided.

Synthetic service fixtures and negative cases live in knowledge_security/tests.
Run `python -m pytest knowledge_security/tests/test_rag_gateway.py -q`.
No live retrieval, model, privacy, authorization or publication adapter is supplied.

The planning document's claimed dependency conflict was incorrect: Transformers >=5
overlaps the existing >=4.48,<6 range. Exact dependency resolution remains unverified.
