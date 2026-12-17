# Citation verification and response grounding

The owner-local implementation is in `citation_verifier.py`. `CitationVerifier`
produces typed claim/citation assessments and bounded, tenant-scoped history. It
does not wire a deployed service or alter frozen backend contracts. The original
`grounded(Generation, documents)` helper remains an extractive substring check for
the earlier gateway; it does not acquire these richer checks automatically.

## Citation and claim syntax

The explicit citation format is `[[doc:<canonical-lowercase-UUID>@v<version>]]`.
Version is an integer from 1 through 999999. Identifiers come from registered
documents, never generated guesses or URLs. The verifier never creates a missing
reference, guesses another version, follows a URL or fetches an arbitrary path.
Malformed markers retain only offsets and an invalid status, not their raw contents.
Plain numeric citations or Markdown links are not silently interpreted as document
identifiers. References outside the request's candidate set are unverifiable, and
that candidate set never substitutes for independent access permission.

Each nonempty response line is a claim unit; markers bind only to that line. One
unit may contain several sentences, permitting PARTIALLY_SUPPORTED results. This
deliberately limited extraction is not a general Markdown/footnote/sentence parser.
Callers should emit one atomic assertion per line. Citation-only lines are rejected.
Limits: 65,536 response characters, 4,096 characters per claim unit, 32 units, 128
citation occurrences and 64 candidate document IDs. Malformed requests fail before
service calls. Duplicate references generate a warning and do not increase grounding.

## Independent verification

The ports reuse backend Identity and Check. Authentication binds the claimed agent
to the verified principal. Authorization controls assessment, every source read and
history access. A resolver supplies the actual Document and independent ContextManifest.
The verifier checks organization, source/document/collection identity, digest, verified
document state, active source state, update time, expiry and requested version. It
recomputes SHA-256 from the source text and checks privacy before evidence matching.
After matching it rechecks permission and source/manifest equality. A changed or
unavailable source does not produce support. Missing, denied and unavailable references
share a non-disclosing unavailable result; `exists=null` means unknown, not false.

Citation existence and evidential support are independent fields. An accessible,
current document can exist while failing to support its associated claim. A digest
establishes content consistency, not truth, authenticity or source reliability.

## Matching semantics and states

The default conservative matcher checks normalized whole sentences, not arbitrary
substrings. Normalization is NFC, case folding, whitespace collapse and removal of
terminal sentence punctuation. It also recognizes a deliberately small set of
functional relations: opening time, closing time, capacity, catalogue code and
open/closed status. `opens at` and `closes at` map to the corresponding time relations.
Different values for the same subject/relation are contradictory under this controlled
single-context grammar. It does not establish whether a source is historically or
factually correct, or handle differing dates, units, quotations or contextual scopes.
Ordinary unrelated adjectives are not automatically declared contradictory.

For richer semantic evidence matching, inject `CitationPorts.match`. It must return
EvidenceMatch with an explicit state, confidence, method and bounded evidence spans.
An approved external entailment assessor can use `reviewed_entailment`; this label is
an adapter responsibility, not a built-in model approval mechanism. No new ML detector
or pretrained NLI model was implemented. Span bounds are validated against the actual
source, but the verifier cannot independently prove an external assessor's reasoning.

Similarity is exposed separately for diagnosis. The default diagnostic value is
lexical overlap, not a neural semantic score. External similarity-only results are
always UNVERIFIABLE, even with similarity=1.0. Positive support/contradiction without
evidence spans or positive confidence is likewise unverifiable. The local matching
budget is 32 sentence units per claim and 256 per source; larger matches abstain.

- **SUPPORTED:** at least one citation supports the whole claim unit and no cited
  evidence is classified contradictory. This is agreement with cited evidence, not truth.
- **PARTIALLY_SUPPORTED:** some sentences in the unit are supported but the whole unit
  is not. The implementation does not combine separate partially supporting sources
  into a new entailment proof; this can conservatively undercount joint support.
- **UNSUPPORTED:** no support was found by the configured matcher, or the unit has no
  citation. A valid paraphrase can be missed; unsupported does not mean factually false.
- **CONTRADICTORY:** cited evidence conflicts under the matcher. Contradiction takes
  precedence over a supporting citation; conflicting sources are explicitly warned.
- **UNVERIFIABLE:** reference, permission, version, privacy, integrity, availability,
  resource budget or matching evidence is insufficient. This is not evidence of falsity.

The aggregate state gives contradiction precedence, then complete support, partial
support, unverifiable evidence and unsupported evidence. Per-claim/per-citation
details remain visible; a green claim does not hide an additional invalid citation.

Citation completeness counts claim units with at least one syntactically valid
reference. Citation correctness is fully supporting citation occurrences divided by
all occurrences, or null if there are none. Grounding is fully supported claim units
divided by all units; partial/contradictory/unverifiable units receive no full credit.
Evidence confidence is the mean claim evidence confidence, zero for missing evidence.
These are conservative experimental summaries, not calibrated factual probabilities.

## History and frontend contract proposal

`CitationReport` is serialized by
[`citation_report_v1.schema.json`](citation_report_v1.schema.json), draft 2020-12,
`urn:sentinelai-x:knowledge-security:citation-report:1.0.0`. This is a Phase 4-owned
frontend DTO proposal. Codex and OpenCode review is required before publishing a
shared network API; no frontend code, route or frozen schema was changed.

The frontend can render the overall state, completeness/correctness/grounding,
human-readable summary and expandable claim rows. Each row exposes the five-state
label, confidence, warning codes, citation validity/existence/version status, method,
similarity and evidence spans with source/provenance/digest references. Show
UNVERIFIABLE distinctly from UNSUPPORTED and CONTRADICTORY. Display null correctness
as unavailable rather than zero. Display similarity as similarity, never proof of
truth. Keep all warnings visible even when another citation supports the claim.

Claim and citation offsets are Unicode code-point offsets into the exact original
response, with exclusive ends. Evidence spans refer to the exact source text matching
the reported digest. `response_sha256` binds highlights to UTF-8 response bytes.
JavaScript consumers must convert code points (for example using Array.from) rather
than treating these as UTF-16 indices, verify the response digest, and preserve the
original text without normalization before highlighting. Render as escaped text;
never insert response/source content as raw HTML. Document links must use a future
authorized resolver, not model-generated or guessed URLs. The DTO contains no source
text, response text, filename, raw invalid marker or raw exception.

History stores metadata-only reports in memory, default 256 entries globally per
verifier. Reads authenticate/authorize the tenant and recheck source-read permission
for resolved references. Records are historical assessments, not guarantees of current
source freshness; run verification again for current evidence. Eviction, restart,
multiworker coordination, durable retention and audit integration are not implemented.
Hashes are not anonymization and still require controlled metadata access.

Authentication/privacy setup and evidence assessment each have a bounded deadline
(default three seconds each). Evidence timeout yields explicit UNVERIFIABLE entries
for all unfinished claims, preserving their metric denominator. Setup failures raise
bounded errors without creating an assessment for an unverified principal. Cancellation
propagates. Injected callbacks must honor cancellation; blocking native model work
needs isolated workers and deployment admission limits. Source revalidation reduces
but cannot eliminate races without revision-bound atomic release mechanisms.

## Actual synthetic evaluation

Run `python -m knowledge_security.research.citation_evaluation`. The saved artifact is
`knowledge_security/research/results/citation_synthetic_v1.json`. It contains the
fictional evidence collection, questions, generated fixture responses, manual expected
states, link-support labels, actual reports, environment and aggregate metrics.
The 15 QA cases include exact support, a controlled semantic alias, unrelated text,
partial support, missing citation, wrong version, deliberately nonexistent test ID,
conflicting sources, two valid general paraphrases, wrong capacity, inactive source
and malformed identifier. The nonexistent reference is a negative fixture, never a
fabricated usable citation. All evidence was authored for this task; no external corpus
was downloaded. The collection has an explicit permissive fixture license at
`knowledge_security/datasets/citation_synthetic/LICENSE.txt`; third-party code is excluded.

Metric definitions distinguish corpus citation quality from detector performance:

- Gold citation precision = manually fully supporting links / all citation occurrences.
  Estimated precision substitutes the verifier's judgments. Gold citation recall =
  claim units with at least one manually fully supporting citation / all claim units
  requiring evidence. Estimated recall substitutes verifier judgments. A supporting
  link can still coexist with another contradictory link, so these metrics do not
  override the aggregate contradiction state or establish complete grounding.
- Unsupported-detection positives are manually UNSUPPORTED, PARTIALLY_SUPPORTED and
  CONTRADICTORY units; negatives are manually SUPPORTED units. Four unverifiable
  cases are reported separately and excluded from this binary classification task.
  Predictions other than SUPPORTED flag lack of full support. False-positive rate
  is false alarms / all genuinely supported cases, not / all test cases.
- Exact state accuracy includes all 15 cases. Timing covers the full verifier with
  in-memory identity/permission/privacy/resolver mocks, ten sequential runs per case.
  p95 uses the nearest-rank method. No network, model inference, generation or persistent
  storage is timed. Repetitions measure latency only; they do not increase sample size.

Observed final run (Python 3.11.9):

- 15 QA cases and 15 citation occurrences; exact state accuracy 13/15 (86.67%).
- Gold citation precision and recall: 5/15 (33.33%) each. Estimated precision and
  recall: 3/15 (20.00%) each. The mismatch comes from missed general paraphrases.
- Unsupported detection: TP=7, FP=2, TN=2, FN=0; precision 77.78%, recall 100%,
  F1 87.50%, false-positive rate 50% (2 of only 4 supported examples).
- 150 latency samples: median 0.1026 ms, p95 0.1573 ms.

These small, intentionally mixed synthetic fixtures are functional evidence only.
They neither establish general accuracy nor justify production thresholds. In particular,
the 100% recall is accompanied by a high false-positive rate. The rule matcher misses
ordinary paraphrases and lacks open-domain entailment, temporal reasoning, unit
conversion, indirect inference and general contradiction detection. No statistical
significance or production latency claim is made. Python 3.12 remains unverified.

Verification: 166 Phase 4 tests passed before the final matcher-budget/schema tests;
56 citation/gateway tests passed after those changes. Tests explicitly preserve the
two known paraphrase failures instead of treating passing software tests as perfect
semantic performance.
