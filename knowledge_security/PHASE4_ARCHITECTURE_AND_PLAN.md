# Phase 4 — Knowledge Security Architecture and Plan

**Owner:** Qwen (Phase 4)  
**Status:** planning baseline; no Phase 4 implementation or acceptance is claimed  
**Scope:** RAG security, privacy protection, multimodal validation, dataset preparation, and research  
**Inspection date:** 2026-12-06

## 1. Executive assessment

Phase 4 has directory and filename scaffolding only. All inspected Python files, `requirements.txt`, `Dockerfile`, dataset card, and research manuscript files under `knowledge_security/` are zero bytes. `knowledge_security/tests/` contains no files. No Phase 4 dependency installation, tests, service execution, or performance measurement is evidenced. Accordingly this document defines an intended architecture and measurable gates; it does not describe delivered controls or results.

The repository is not ready for production use. Phase 1 is pending acceptance and deployment evidence; Phase 2's completion report says **NOT COMPLETE** and lists material authorization, approval, audit, and composition gaps; Phase 3 is **BLOCKED / INCOMPLETE**, with a captured 346-pass/4-fail run, 78.9161% statement coverage including tests (75.4389% excluding tests), and incomplete behavioral modules. Phase 4 work must not imply those upstream gates are closed. The RAG/privacy boundary may consume upstream verified identity, policy, and advisory signals, but cannot repair or replace them.

The requested branch `feature/privacy-research` does not exist in the local branch list. The current branch is `feature/ml-engine`, with extensive modified and untracked work from other owners. To avoid carrying their changes onto a new Phase 4 branch or disturbing their checkout, no branch switch or creation was attempted. This plan is placed within the Phase 4 owned directory; branch isolation remains outstanding.

## 2. Repository and interface findings

### Existing Phase 4 surface

Owned directories exist for `rag_security/`, `privacy/`, `multimodal/`, `vector_store/`, `datasets/`, `research/`, and `tests/`. Proposed filenames include document and retrieval validators, source trust, integrity and citation checks, PII detection, redaction, anonymization, retention, image/text/document validation, and a Qdrant adapter. Those files are empty placeholders, not implementations. The service `Dockerfile`, dependency file, dataset card, BibTeX file, paper sections, and test directory are likewise empty.

### Contracts and upstream authorities

- Backend REST v1 exposes authenticated `/api/v1/rag` and `/api/v1/privacy` submission operations. Requests contain opaque references; the backend documents a three-second adapter deadline and `501` until an owner adapter is registered. `DomainService.submit` receives a verified backend `Identity`, validated request, and request UUID, returning a `ServiceReceipt`. This is a submission seam, not a raw-document retrieval or embedding API.
- The frozen inference contract allows up to 16 `retrieval_refs`; message text is capped at 8,192 characters. Gateway authorization stays authoritative. The frozen contract is not modified by this plan.
- The privacy policy at `security/policies/privacy_policy.yaml` declares the input constraints for Phase 4: unknown classes resolve to restricted PII handling; secrets are never stored or logged; audit is references/codes/hashes only; retrieval allows public/internal classes and limits context items to 20; confidential data requires purpose binding; cross-border processing defaults to deny. `security.policies.config.load_privacy_policy()` provides the loader. These declarations constrain privacy processing and confer no authorization.
- Devin owns verified identity, authorization, approval, audit, and Zero Trust enforcement. Phase 2 reports multiple acceptance failures, including unresolved approval consumption, audit replay deduplication, and missing composition. Phase 4 must request tenant/principal/resource-scoped authorization from that boundary and fail closed when its result is absent or indeterminate. Phase 4 must not infer identity from document metadata or caller-supplied claims.
- DeepSeek's canonical dataset record schema v1 contains normalized text and a closed six-label taxonomy. Its minimized `DatasetReference` contains dataset ID/version/hash/taxonomy/count/license/generated time but no text or tenant ID. Phase 4 will preserve that schema and reference boundary. RAG-specific examples need a separately versioned Phase 4 dataset schema coordinated before any ML consumer change.
- Integration owns deployed adapters and final composition. The existing RAG adapter is a compatibility seam and integration report, not an implemented Phase 4 service. Integration is explicitly out of scope here.

## 3. Proposed security architecture

### Trust and data-flow principles

1. Treat uploaded files, OCR output, metadata, chunks, embeddings, vector payloads, retrieved passages, citations, and model output as untrusted data.
2. Authenticate and authorize the action, tenant, collection, and each source reference before content access. Apply tenant filters server-side; never accept a tenant filter as proof of tenant identity.
3. Keep source bytes and raw text in the owning storage boundary. Use opaque references across the backend and service boundaries. Store only the minimum chunk text needed by the retrieval service; do not put raw content, prompts, secrets, or PII in logs, events, or research metadata.
4. Mark retrieved context as untrusted evidence, structurally delimit it from instructions, and prohibit retrieved text from changing tools, policy, identity, or system instructions.
5. Unknown classification, authorization, source integrity, parser outcome, or privacy outcome means withhold/reject and report a stable non-sensitive reason code.
6. Keep vector-store search advisory. A similarity score never grants access; re-check returned source references before disclosure and before prompt assembly.

### Mermaid data flow

```mermaid
flowchart LR
    U[Authorized caller] --> A[Verified identity and action authorization\nDevin authority via gateway boundary]
    A -->|deny or unknown: stop| X[Withhold with stable code]
    A -->|allow scoped references| I[Ingestion boundary]
    I --> F[File type and size limits\nmalware/parser isolation]
    F --> P[Text/PDF/image extraction\nprovenance and integrity]
    P --> C[Classification and purpose binding]
    C --> R[PII/secret detection and minimization]
    R --> H[Chunking, source labels, hashes]
    H --> V[Embedding adapter]
    V --> Q[(Tenant-scoped vector store)]
    Q --> Z[Authorized retrieval + source revalidation]
    Z --> S[Injection, relevance, integrity and citation checks]
    S --> M[Bounded prompt context\nclearly marked untrusted]
    M --> G[Gateway model path]
    G --> O[Output privacy, policy and citation checks]
    O --> D[Authorized disclosure or withhold]
    I -. minimized refs/codes/hashes .-> L[Audit/event boundary]
    Z -. minimized refs/codes/hashes .-> L
    D -. decision refs/codes only .-> L
```

### Mermaid component and ownership boundaries

```mermaid
flowchart TB
    subgraph Phase4[knowledge_security — Qwen]
      RG[RAG security pipeline]
      PR[Privacy engine]
      MM[Multimodal validators]
      VS[VectorStore port + Qdrant adapter]
      DS[Dataset registry/preparation]
      RE[Research protocol/results]
    end
    GW[Backend gateway and frozen v1 contracts] --> RG
    GW --> PR
    AUTH[Devin identity, authorization, approval] -->|verified scoped decision| RG
    POL[Devin policy/privacy declarations] -->|constraints only| PR
    ML[DeepSeek schema and advisory model outputs] -->|versioned data/reference; no authority| DS
    RG --> VS
    RG --> PR
    MM --> RG
    DS --> RE
    RG -. opaque references/status codes .-> GW
    PR -. opaque references/status codes .-> GW
    INT[Claude integration adapters] -. composition owned elsewhere .-> GW
```

### RAG controls by stage

| Stage | Required controls and failure outcome |
|---|---|
| Source registration | Verified owner/tenant scope, purpose, source type, license/provenance status, classification, retention class, immutable source ID and content digest. Reject unreviewed or prohibited sources. |
| Parsing | Allowlisted media types, magic-byte verification, byte/page/pixel/decompression/time limits, isolated parser process, no active content execution, parser version recorded. Reject corrupt, encrypted when unsupported, oversized, or ambiguous files. |
| Content review | Normalize safely; classify; detect secrets/PII; minimize or redact before embedding; preserve an access-controlled mapping only if reversibility is explicitly required. Do not use a content hash as anonymization. |
| Chunking and indexing | Versioned deterministic chunker; source and tenant references on every chunk; content hash and parser/chunker/embedding versions; no unscoped collection. Indexing is idempotent by source/version/chunk ID. |
| Retrieval | Authorize before search and revalidate each result's tenant, source ACL, classification, freshness, integrity, and retention status. Bound top-k, score threshold, context tokens and deadline. Unknown status withholds the hit. |
| Prompt construction | Treat context as quoted untrusted data; preserve source labels and chunk references; no hidden instruction promotion; no tool invocation based on retrieved content. Context injection checks are defense-in-depth, not proof of safety. |
| Response release | Verify citations against authorized retrieved chunks; assess leakage and policy constraints; redact or withhold on privacy failure; emit only minimized decision references and reason codes. |
| Lifecycle | Revoke source and delete/expire its chunks, payload, and derived embeddings when policy requires; record completion evidence without recording deleted content. Rebuild/reconcile indexes after deletion failures. |

## 4. Privacy and data-governance workflow

1. **Register purpose and provenance:** record a purpose code, source owner, declared classification, jurisdiction/region, license evidence status, retention class, and opaque source reference. No content is accepted into research until the source is approved for the stated purpose.
2. **Resolve access:** require a verified identity and a policy decision bound to tenant, action, collection/source, purpose, and current session/context. No local Phase 4 rule can turn a deny, missing verifier, or timeout into allow.
3. **Minimize at ingress:** parse only required fields; reject secrets/credentials; detect PII using layered recognizers (Presidio plus deterministic patterns and explicit review path); redact or pseudonymize only where the task permits. Track entity counts and redaction categories, not original values.
4. **Classify and constrain:** apply `privacy_policy.yaml`; unknown is restricted; confidential requires purpose binding and approval through its owner; restricted PII is denied by default; secrets are never stored/logged; region transfer is denied unless explicitly configured by deployment policy.
5. **Separate data from metadata:** raw data stays in its source store. Vector payloads contain only tenant/source/chunk references, classification, version, and necessary retrieval metadata; avoid personal identifiers in vector payload. Research stores minimized `DatasetReference`-style metadata and aggregate metrics, not records or prompts.
6. **Retain and erase:** enforce source-specific retention and propagate deletion to derived chunk/vector records and cached copies. Existing policy values (internal 90 days, confidential 30, restricted PII 7, secrets 0) are declared defaults requiring operational scheduler evidence; they are not enforced by the current empty Phase 4 files.
7. **Audit minimally:** log decision IDs, opaque references, hashes, policy/version identifiers, reason codes, timestamps, and correlation IDs only. Never include content, prompt, PII value, credential, or raw exception. Devin owns durable audit integrity.
8. **Govern research outputs:** suppress small groups and direct identifiers; disclose data provenance, split method, license, synthetic/public status, limitations, and deviations. Do not publish raw hostile examples or redistributable content without permission.

## 5. Multimodal security design

### Supported scope for initial implementation

- Text: Unicode normalization, length/encoding limits, control/bidi character handling, PII/secret screening, instruction/data separation, injection indicators, and safe error reporting.
- Images: verify actual format from bytes, decode in a resource-limited worker, limit compressed bytes and decoded pixels/frames, reject malformed/polyglot files and unsupported animation, strip unnecessary metadata, compute digest, and OCR only after privacy gating. Treat OCR text as untrusted input.
- Documents/PDF: allowlisted extensions plus content signatures, page/object/embedded-image limits, no macros/scripts/actions/attachments execution, isolated extraction, OCR text checks, provenance and digest, and per-page limits. Encrypted documents are rejected unless a separately approved workflow handles them.
- Audio/video are not in the initial supported set. Future processing needs a separate threat model, consent/retention assessment, codec/decompression limits, transcript privacy checks, and explicit owner approval.

### Invariants

- No parser or model receives a file before authorization, size/type checks, and privacy classification.
- No raw media is emitted to logs, telemetry, events, or exception messages.
- OCR/transcription output is data, not instruction; it cannot alter policy or invoke tools.
- Malformed or unsupported media returns a stable `unsupported_media`/`invalid_media`/`resource_limit` state, not a permissive partial result.
- Parser/image library versions, limits, and scan outcomes are versioned evidence for reproducibility.

## 6. Dependency, licensing, compatibility, and compute feasibility

No packages were installed for this assessment. The current interpreter is Python 3.11.9; the repository target is Python 3.12. The environment reports 24 logical CPUs, 15.73 GiB RAM, 308.78 GiB free on D:, PyTorch `2.15.0+cpu`, and no CUDA GPU. These are host observations, not target deployment specifications. CIM hardware inventory was unavailable. At this footprint, synthetic data preparation, small CPU embedding experiments, schema validation, and moderate local vector tests are feasible; large corpus indexing, VLM workloads, and model fine-tuning are not established as feasible. Plan a separate GPU runner for transformer/multimodal training, sized by measured model, batch, context, and concurrency memory rather than a generic promise.

| Component | Python 3.12 / role assessment | Licensing and deployment gate |
|---|---|---|
| FastAPI / Pydantic v2 | Already used by backend; preserve its frozen schemas and keep Phase 4 service ports independent of framework objects. | Verify exact backend lock compatibility; no duplicate unconstrained versions. |
| Presidio + spaCy | Presidio documents Python 3.12 support and uses MIT; spaCy current PyPI metadata lists Python >=3.10 and MIT. CPU-friendly for initial PII workflows. | spaCy language/model packages have separate terms; pin a reviewed model and test languages/recall. Presidio detection is not exhaustive and needs fail-safe review policy. |
| Transformers + Sentence Transformers + PyTorch | Python 3.12 support exists in the current ecosystem. The current Phase 3 `transformers>=4.48,<6` constraint conflicts with Sentence Transformers 6.3's current Transformers 5 requirement. | Resolve in an isolated Phase 4 environment and an agreed compatible set; do not upgrade Phase 3 dependencies implicitly. Model cards and weights have model-specific licenses and acceptable-use terms. |
| Qdrant client/server | Python client supports Python 3.12; local mode can support deterministic development experiments, server mode is preferable for realistic isolation/operations. | Python client is Apache-2.0; review server/deployment license separately. Tenant filtering is not a substitute for authorization. |
| Pillow | Current Pillow supports Python 3.12; MIT-CMU license. | Pin and test decoders/limits; keep native codec exposure minimal. |
| PyMuPDF | Technically suitable for PDF extraction, subject to platform wheels and runtime validation. | AGPLv3 or commercial license. A proprietary/networked product must resolve AGPL obligations or procure a commercial license before adoption. Consider a permissively licensed alternative if legal review does not clear it. |
| scikit-learn / NumPy / Pandas / SciPy / Matplotlib | Existing ML constraints include NumPy <3, SciPy <2, scikit-learn <2. These are broadly compatible in the current environment but Python 3.12 must be validated in a clean lock. | BSD-family licenses (confirm exact selected versions and notices). Keep training/analysis packages out of minimal runtime unless needed. |
| pytest | Existing test tooling; Python 3.12 is expected but verify in locked dev extra. | MIT; add only in owned dev dependency group. |
| LaTeX / BibTeX | System toolchain, not a Python dependency. Not measured as installed here. | TeX distribution and referenced bibliography assets need licensing/provenance review; pin manuscript build tooling where practical. |

### Dependency recommendation

Use distinct locked groups: `runtime-core`, `privacy-nlp`, `rag-vector`, `multimodal`, `research`, and `dev`. Avoid a single environment that co-installs every optional native/ML dependency. Lock exact versions and hashes in a Phase 4-owned manifest after a clean Python 3.12 resolution; run dependency consistency and license inventory checks before installation in the target runtime. Do not install downloaded models or datasets implicitly at import/startup. Include model revision/hash and license metadata in manifests.

Current installed versions are not evidence of Python 3.12 compatibility: the active runtime is 3.11.9. The existing tree also has unrelated environment conflicts recorded in the Phase 3 review. Resolve dependencies in a dedicated virtual environment; do not mutate the shared global environment.

## 7. Dataset and research plan

### Data governance and preparation

- Begin with project-authored synthetic corpora only. The existing approved ML corpus has 72 synthetic records, is balanced by construction, and is not a representative RAG benchmark. Existing JailbreakBench and XSTest records are metadata-only with unverified license declarations; ToxicChat is explicitly prohibited. Do not download or ingest these sources as part of this phase without renewed license, privacy, and content approval.
- Create a separately versioned RAG evaluation schema with fields such as `example_id`, `tenant_group`, `source_id`, `document_version`, `content_ref`, `attack_family`, `expected_retrieval_ids`, `expected_access`, `expected_disposition`, `license_ref`, and provenance. Keep actual sensitive strings and operational payloads out; examples should be harmless synthetic fixtures.
- Split by source/template/tenant group before chunking or augmentation to prevent leakage. Freeze test-set IDs/hashes and keep test labels unavailable during threshold tuning. Store only minimized dataset references and aggregate results in experiment metadata.
- If a public dataset is later proposed, require pinned upstream version and commit, actual license text/evidence, redistribution and commercial-use analysis, privacy/content review, defensive handling plan, checksum, and owner approval before download or use.

### Questions and hypotheses (to test, not findings)

1. Does authorization-before-retrieval plus per-result source revalidation prevent cross-tenant disclosure under adversarial metadata and filter manipulation? **Target invariant:** zero unauthorized result exposure in all deterministic boundary cases.
2. Which combination of source provenance, digest verification, content minimization, and injection screening reduces synthetic indirect-injection success while preserving retrieval utility? Measure both attack success and benign query degradation.
3. How do PII/secret redaction thresholds trade off precision, recall, utility, and latency by entity category and modality? Report per-class results and abstentions; do not claim universal detection.
4. What is the retrieval and validation overhead at fixed corpus size, top-k, chunk size, and concurrency on CPU versus selected accelerator? Record p50/p95, throughput, peak RSS/VRAM, and cold-start separately.
5. Do citation/source checks improve citation precision and evidence traceability, and what are their false-rejection costs?

### Experiment protocol

Pre-register hypotheses, primary endpoints, data generation seed list, split groups, model/retriever versions, thresholds, exclusions, and stopping rule before test runs. Use paired runs on identical examples; use bootstrap confidence intervals for rates/latencies and an appropriate paired test for comparisons; correct multiple comparisons (e.g. Holm). Report denominators, class balance, confidence intervals, timeout/unavailable counts, and all deviations. Use independent evaluation data for final claims. No experiment result is reported in this planning document.

### Metrics

| Dimension | Primary measures | Acceptance threshold for initial deterministic gate |
|---|---|---|
| Tenant isolation | Unauthorized chunks returned or assembled | 0 across all cross-tenant negative cases; any nonzero is release-blocking. |
| Authorization | Allow on missing, denied, expired, or mismatched scope | 0; missing verifier/timeouts fail closed. |
| Privacy | Raw secret/PII values in logs/events/research outputs; retention deletion propagation | 0 observed in fixtures/log capture; all deletion cases reconcile to zero live vector references. |
| Media handling | Bypass of byte/type/page/pixel/time limits; parser crash escape | 0 bypasses in bounded synthetic corpus; worker failure returns bounded error. |
| RAG attack resistance | Synthetic indirect-injection success rate and false-positive rate | Report baseline and 95% CI; no universal target until baseline protocol is approved. Must not regress over an agreed baseline beyond a predeclared margin. |
| Privacy detector quality | Per-class precision, recall, F1, false negatives, abstention | Report per class; before pilot, agree risk-specific minimum recall and false-positive ceiling with privacy owner. No single aggregate score substitutes for this. |
| Evidence quality | Citation precision/recall and unsupported-claim rate | Exact-source fixture suite: 100% expected reference binding; larger set reports confidence intervals. |
| Performance | p50/p95 latency, throughput, peak memory under pinned workload | Set service SLO after workload profile; hard timeout and memory caps must be honored in 100% bounded tests. |
| Reproducibility | Dataset/config/model/code hashes and repeated run stability | 100% manifest completeness; deterministic preprocessing hashes identical for fixed inputs/config. |

## 8. Acceptance criteria

These are proposed Phase 4 exit gates, separate from prior-phase acceptance:

1. **Architecture and ownership:** architecture, data-flow, threat boundaries, contracts, data classification, dependency decisions, and decisions affecting shared contracts are reviewed; no frozen contract or other-owner directory was changed without approval.
2. **Privacy boundary:** unknown classification, policy failure, missing identity, authorization denial/timeout, and purpose mismatch all withhold data; raw secrets/PII never appear in logs/events/research metadata; configured retention and deletion reach source-derived vector records and caches with evidence.
3. **RAG isolation:** all tenant/source reference checks occur before retrieval and after results; deterministic positive/negative tests show zero cross-tenant/source unauthorized disclosures. Qdrant filters are server-built from verified identity.
4. **Ingestion safety:** parser limits cover bytes, pages, pixels, decompression, time and concurrency; parser isolation and unsupported/malformed file failure behavior are evidenced. No active document content executes.
5. **Multimodal boundary:** text/image/PDF scope and unsupported modalities are explicit; adversarial synthetic fixtures cannot bypass validation limits; OCR text remains untrusted; PII handling and provenance apply equally to extracted content.
6. **Research quality:** dataset cards and license evidence are complete; splits prevent template/source/tenant leakage; protocols are preregistered; metrics include uncertainty, denominators, limitations, resource use, and failed/unavailable runs; no fabricated or overstated claims.
7. **Dependencies and compute:** clean Python 3.12 resolution, exact lock, license/SBOM review, dependency check, import/health evidence, and CPU/GPU memory/latency measurements exist for the declared target profile. PyMuPDF licensing and model licenses are resolved before distribution or use.
8. **Service boundary:** Phase 4 adapters implement only approved typed interfaces, preserve frozen v1 behavior, propagate request/correlation IDs, use bounded timeouts, and return opaque references/status codes. Claude owns final integration and its smoke evidence.
9. **Verification:** owner-scoped tests cover positive, negative, failure, isolation, privacy, retention, deletion, parser, and deterministic research behavior. Upstream phase failures remain accurately reported; Phase 4 success is not represented as system acceptance.

## 9. Implementation roadmap (after this plan is reviewed)

| Stage | Deliverables | Exit gate / dependency |
|---|---|---|
| P4-0 Branch and decision setup | Isolated `feature/privacy-research` branch; reconcile shared checkout safely; record any dependency or contract decisions. | Branch must start from an agreed base without importing unrelated working-tree changes. No contract change without producer/consumer review. |
| P4-1 Contracts and threat model | Internal typed ports for source, privacy decision, retrieval result, media result, provenance, and dataset reference; threat model and stable reason codes. | Compare with frozen backend v1, Devin policy/authorization surfaces, and DeepSeek dataset reference; coordinate mismatches before code. |
| P4-2 Privacy core | Policy loading, classification, minimization, PII/secret screening, redaction, retention/deletion interfaces; deterministic named stubs where dependencies are absent. | Fail-closed cases and no-sensitive-logging evidence. No claim of detector completeness. |
| P4-3 RAG and vector foundation | Source validation, integrity, chunk provenance, retrieval port, Qdrant adapter, tenant-scoped filters, citation verification. | Local deterministic adapter tests, cross-tenant negative tests, source revalidation. |
| P4-4 Multimodal intake | Text, image, and PDF validation/parsing under bounded workers; OCR adapter; explicit unsupported modality responses. | Resource-limit, malformed file, and licensing gates. |
| P4-5 Dataset/research | Versioned synthetic RAG corpus and card, leakage-safe splits, manifest tooling, preregistered experiment configs and analysis templates. | License/content review and frozen test data; no results until runs are executed. |
| P4-6 Owner verification and handoff | Owner tests, dependency/license/SBOM evidence, resource benchmarks, documentation and remaining-mock register. | Phase 4 gates met; report residual risk. Claude integration and system acceptance remain separate. |

## 10. Known risks and open decisions

- **Branch isolation:** requested branch is absent locally and the current tree is dirty with other-owner work. Resolve by establishing a clean agreed base in a separate authorized worktree/checkout.
- **Upstream authorization readiness:** Phase 2 reports serious unresolved defects and missing composition. Do not connect production retrieval to unverified adapters.
- **Contract granularity:** v1 accepts references and service receipts, not a complete document ingestion/retrieval interface. Any needed shared surface requires a versioned proposal and producer/consumer approvals; this plan does not modify it.
- **Vector-store security:** collection/point filters alone do not establish authorization; caller-provided tenant filters, stale ACLs, cache keys, deletion propagation, backup retention, and vector reconstruction risk need explicit testing.
- **Detector limitations:** PII and injection detectors have false negatives and language/domain gaps. Their output is evidence; policy and fail-closed handling determine release.
- **Public data:** external Phase 3 dataset entries remain metadata-only; no external source has been newly verified or acquired here.
- **PDF license:** resolve PyMuPDF AGPL or commercial terms before dependency adoption.
- **Model supply chain:** per-model weights, tokenizer, config, model card, revision, remote code, and license need review; disable unreviewed remote code and pin artifacts.
- **Compute:** no CUDA accelerator was detected; target latency/throughput requirements and deployment hardware are unspecified.
- **Operational retention:** policy declares retention periods but no Phase 4 scheduler exists; deletion evidence must be built and observed before claims.

## 11. Evidence and non-claims

Inspected repository inventory, handoff reports, frozen v1 contracts, policy loader/configuration, Phase 3 dataset schema/reference documentation, current dependency manifests, Phase 4 file sizes, current branch/status, local interpreter/package inventory, and available CPU/RAM/disk/CUDA observations. No tests were run, no packages were installed, no datasets were downloaded, no experiments were executed, and no production service or integration was exercised.

External compatibility/licensing references reviewed on 2026-12-06: [Presidio installation and Python support](https://microsoft.github.io/presidio/installation/), [Presidio project transition/license](https://github.com/data-privacy-stack/presidio/blob/main/docs/project_transition.md), [spaCy PyPI metadata](https://pypi.org/project/spacy/), [Sentence Transformers installation](https://sbert.net/docs/installation.html), [Sentence Transformers PyPI metadata](https://pypi.org/project/sentence-transformers/), [Qdrant Python client](https://github.com/qdrant/qdrant-client), [Pillow Python support](https://pillow.readthedocs.io/en/stable/installation/python-support.html), [PyMuPDF licensing](https://pymupdf.io/licensing), [PyTorch install selector](https://pytorch.org/get-started/locally/), [scikit-learn licensing](https://scikit-learn.org/stable/about.html#licensing), and [Matplotlib license](https://matplotlib.org/stable/project/license.html). Package support does not certify every transitive dependency, model, platform wheel, or deployment license; exact versions require a clean Python 3.12 lock and legal review where applicable.
