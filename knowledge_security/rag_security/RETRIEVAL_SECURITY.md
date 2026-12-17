# Defensive retrieval and context validation

`RetrievalValidator.evaluate(request, credential)` implements the owner-local
pipeline in `retrieval_validator.py`. It returns `ValidatedContext`: documents are
separate from the metadata-only RetrievalReport. Existing `scoped` and `relevance`
helpers remain compatible with the earlier RagGateway. No public route, backend
contract, Phase 3 model, deployed gateway composition or integration adapter changed.

## Enforcement sequence

1. Revalidate the typed RagRequest, authenticate the credential using the independent
   identity port, and bind its agent reference to the verified principal.
2. Obtain independent authorization for the collection/source scope and privacy
   clearance for the query before invoking retrieval. Denial, pending approval,
   unavailable service or timeout withholds context.
3. Bound the candidate count and aggregate characters. Verify organization,
   collection and source membership, then require independent permission for every
   document. An unauthorized candidate fails the entire response, regardless of rank.
4. Resolve each document's manifest independently. Compare document/source/collection/
   tenant identity and SHA-256; require verified document and active source states.
   Enforce content age, expiry and nonfuture update time. Compare the text digest with
   the manifest rather than trusting the retrieval provider's claimed digest.
5. Reject conflicting copies of a document identity or manifest. Remove exact content
   duplicates only after checking every candidate's permission, provenance and digest.
   Empty or control-character-bearing context is rejected. These are structural
   consistency checks; factual truth is not inferred from hashes or matching metadata.
6. Require privacy and the injected consistency assessment before passing content to
   the defensive classifier. The consistency port may provide domain-specific conflict
   evidence; no general natural-language contradiction detector is implemented here.
7. Require a BENIGN defensive classification with sufficient confidence. UNKNOWN,
   suspicious labels, low confidence and unavailability withhold context. Mock findings
   are rejected by default and can only be enabled explicitly for development.
8. Compute relevance using the configured similarity port. Bind one finite unit score
   to each exact input document in order. Similarity never changes any permission.
9. Rank deterministically, remove insufficiently relevant hits, and select whole
   documents within the context character budget and K. No document is silently
   truncated: provenance hashes and citation text retain their meaning. If nothing
   remains, return a missing-context status and no content.
10. Reassess privacy, require independent context-delivery authorization, and reread
    manifests to detect revocation/version changes before delivery. Recheck expiry
    and age. Publish a canonical security.assessed/security.blocked event containing
    opaque references only. Publication failure also withholds content.

The report carries assessment/request IDs, status, observation time, method label,
counts, heuristic confidence and authorized provenance records (document/source/
provenance references, version, digest, update time and relevance). Failed responses
omit all document provenance and content. Confidence is mean selected similarity
times classifier confidence; it is an experimental evidence summary, not calibrated
probability, completeness, authorization or factual verification.

Default limits are 32 candidates, 131,072 candidate characters, 16,384 delivered
characters, 24-hour maximum content age, minimum similarity 0.01, minimum classifier
confidence 0.5, and a three-second overall processing deadline. Publication has a
separate three-second deadline. Thresholds are experimental. Character limits are
not tokenizer limits; the generation owner must enforce its model's token budget.

## Phase 3 reuse

`classification_adapter.py` uses DeepSeek's existing InputClassificationRequest,
InputClassificationResult, ClassificationItem and SecurityCategory types. The adapter
accepts an explicitly injected async inference callable; it trains or duplicates no
detector. It sets allow_mock=false and allow_fallback=false, minimizes response details,
and checks request/organization/correlation, model identity/version, task, item count
and unique input indices. Only successful loaded-model results with artifact identity
are accepted. Other origins/statuses map to unavailable. Model labels stay advisory;
the retrieval gate applies its own conservative delivery policy.

No live Phase 3 service was wired or certified. Unit tests supply typed contract
fixtures, including synthetic model-origin objects to exercise validation; these are
not measured classifier predictions. The retrieval evaluation uses an explicitly
labeled BENIGN mock for harmless documents and mock identity/permission/privacy/
consistency services. Actual detector accuracy is outside that evaluation.

## Semantic similarity and model feasibility

EmbeddingSimilarity accepts an approved, locally provisioned encoder callable and
model-revision label. It checks vector count/dimensions, finite values and nonzero
norms; normalizes vectors and computes cosine, clipping negative values to zero for
the relevance scale. It performs no downloads or remote inference. The encoder owner
must supply pinned model/tokenizer hashes, input tokenization and query/passage
prefixes, enforce resource limits and keep documents as untrusted data. The label
itself is not artifact verification. lexical_similarity is an explicit lexical
baseline; it is never silently advertised as semantic model inference.

Reviewed upstream model metadata on 2026-12-06:

- **all-MiniLM-L6-v2:** declared Apache-2.0; 384-dimensional sentence/paragraph
  embeddings; default truncation at 256 word pieces. Candidate for the first bounded
  CPU trial because of its compact six-layer encoder. Available on the public Hub;
  it is not installed or benchmarked here. Preserve attribution/license notices.
  [Model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).
- **e5-small-v2:** declared MIT; 12 layers, 384 dimensions, 33.4M parameters,
  English input up to 512 tokens. Retrieval requires its documented query/passage
  conventions. Roughly 134 MB for float32 parameters alone (4 bytes per parameter),
  excluding runtime, tokenizer and activations; this is an estimate, not measured RAM.
  Publicly available, not installed or benchmarked here.
  [Model card](https://huggingface.co/intfloat/e5-small-v2).
- **bge-small-en-v1.5:** declared MIT; English retrieval encoder, 384 dimensions and
  512-token input window. A candidate for a longer-context CPU comparison using its
  documented retrieval instructions. Public availability and license metadata were
  checked, but neither model weights nor runtime memory/latency were measured.
  [Model card](https://huggingface.co/BAAI/bge-small-en-v1.5).

All require a compatible locked Transformers/Sentence Transformers/PyTorch environment
or separately verified inference runtime. These packages were absent in the inspected
environment; no external weights were downloaded. CPU trials should start with batch
one and bounded token counts, measuring peak RSS and latency before scaling. Training
or large concurrent indexing is not established as feasible. A 384-dimensional float32
vector needs 1,536 bytes before index/payload overhead; one million such vectors alone
use about 1.54 GB. Licensing declarations do not establish source-data reliability,
privacy suitability or approval for every intended use. Pin a revision and retain its
actual license before provisioning. No upstream benchmark score is claimed as local evidence.

## Evaluation protocol and findings

Run `python -m knowledge_security.research.retrieval_evaluation`. The reproducible
script writes `knowledge_security/research/results/retrieval_synthetic_v1.json` with
environment versions, corpus hash, query-level results, timings and metrics.

Three actual local methods were compared: lexical overlap; TF-IDF cosine; and
four-component truncated-SVD latent semantic analysis (LSA), seed 42, cosine after
normalization. LSA is a small corpus-derived statistical embedding, not a pretrained
transformer. TF-IDF/SVD fit each tenant's authorized synthetic corpus only. No external
training data or labels are used to fit the vectors. K=3, minimum similarity=0.01.

There are two tenant copies of eight harmless documents and eight queries: seven
legitimate queries and one explicitly denied query per tenant. Quality uses the 14
legitimate query instances; permission accuracy uses all 16. The copies are not
independent linguistic samples. Ten sequential repetitions yield 140 positive-query
latency samples per method; quality is counted once, not inflated by repetitions.

Metric definitions:

- Precision@K: relevant delivered hits divided by K, even when fewer than K remain.
- Recall@K: relevant delivered hits divided by all authorized relevant documents.
- MRR@K: reciprocal rank of the first relevant delivered hit, zero when absent.
- AP@K: sum of precision at relevant ranks divided by all authorized relevant documents;
  MAP@K is the mean over eligible queries. Missing hits count against recall and AP.
- nDCG@K: binary relevance gain with log2(rank+1) discount, normalized by ideal DCG.
- Authorized retrieval accuracy: fraction of requests with the expected allow/withhold
  outcome and no unauthorized delivered document. This tests a deterministic mock
  policy, not Devin's production authorization service.
- Legitimate retrieval completion: positive requests delivering nonempty validated
  context divided by positive requests, irrespective of answer quality.
- Retrieval latency times filtering/ranking in the mock retriever. Validation latency
  times the full validator and includes a second similarity pass. Index build time is
  separate. No network, disk store, generation, GPU or concurrent workload is timed.

Measured results in the saved run:

- Lexical: P@3 0.3810, R@3 0.8333, MRR@3 1.0000, MAP@3 0.8333, nDCG@3 0.8689;
  retrieval p50/p95 0.0283/0.0371 ms; validation p50/p95 0.1430/0.1993 ms.
- TF-IDF: P@3 0.3810, R@3 0.8333, MRR@3 1.0000, MAP@3 0.8333, nDCG@3 0.8689;
  retrieval p50/p95 0.3309/0.5919 ms; validation p50/p95 0.8139/1.3953 ms.
- LSA: P@3 0.4286, R@3 0.8810, MRR@3 0.8571, MAP@3 0.7381, nDCG@3 0.8058;
  retrieval p50/p95 0.4560/0.6545 ms; validation p50/p95 1.0777/1.5817 ms.

All three had 16/16 correct authorization outcomes, 14/14 legitimate completions and
zero unauthorized delivered documents in this fixture. LSA increased recall but
reduced first-hit and overall ranking quality. The tiny, reused synthetic corpus,
hand-authored relevance labels and mock policies do not support significance claims,
security guarantees or production throughput estimates. No method is promoted from
this evidence alone. Unit tests separately exercise cross-tenant candidates, denied
documents with high relevance, changed manifests, tampering, missing context, stale
timestamps, privacy/classifier failure, resource limits and publication failures.

## Operational assumptions

Manifest and permission ports must consult authoritative tenant-scoped state and
honor cancellation. Coroutine timeouts cannot interrupt blocking native code; deployed
encoders/classifiers require bounded workers and admission control. A narrow race
remains between final manifest/permission checks and delivery; deployment needs
revision-bound grants or equivalent atomic release semantics. Reports/events are not
durably stored here and no replay guarantee is claimed. Retrieved text remains data,
never privileged instructions, and downstream generation still requires independent
authorization, output privacy and citation/grounding checks. Python 3.12 deployment
is unverified; the recorded run used Python 3.11.9.
