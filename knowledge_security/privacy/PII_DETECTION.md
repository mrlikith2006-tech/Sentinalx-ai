# Sensitive-information and PII detection

The owner-local implementation is `privacy/pii_detector.py`. `PiiDetector` is a
deterministic, dependency-free layered detector: built-in rule recognizers plus
optional caller-provisioned NER engines. It produces detection evidence for
privacy ingress/minimization decisions; it is not an authorization grant, and a
clean result never proves a text is free of sensitive data.

## Supported entity types

| Entity type | Data class (privacy_policy.yaml) | Primary methods |
|---|---|---|
| PERSONAL_NAME | restricted_pii | context rules (honorifics, contact labels); NER port |
| EMAIL | restricted_pii | rule, script-agnostic |
| TELEPHONE | restricted_pii | labeled/structured rules, digit-count validation |
| POSTAL_ADDRESS | restricted_pii | labeled and street-pattern rules (English formats) |
| GOVERNMENT_ID | restricted_pii | labeled IDs, SSN shape, Aadhaar shape (context-required) |
| FINANCIAL_ACCOUNT | restricted_pii | IBAN mod-97 (compact and spaced), labeled accounts |
| PAYMENT_CARD | restricted_pii | card-prefix + Luhn validation |
| AUTH_CREDENTIAL | credentials_secrets | secret assignments, Bearer tokens, PEM headers |
| API_KEY | credentials_secrets | known prefixes, assignments with entropy check |
| CONFIDENTIAL_DOC_IDENTIFIER | confidential | labeled document/file/record references |
| ORG_DEFINED_SENSITIVE | restricted_pii (deployment-reclassifiable) | custom recognizer registration only |

`DATA_CLASS` maps every type onto the declarative classes in
`security/policies/privacy_policy.yaml`. Detection never overrides policy;
`credentials_secrets` findings should be handled as never-store/never-log.

## Detection pipeline

1. **Candidate generation.** Every registered `Recognizer` and provisioned
   `NerEngine` emits `Candidate` spans. Rule recognizers apply per-rule
   validators (Luhn, IBAN mod-97, phone digit counts, entropy, shape) before a
   candidate exists — invalid-checksum card numbers and low-entropy key
   assignments are rejected, not merely down-weighted.
2. **Context awareness.** Rules may declare keywords; a keyword in an ±80-char
   window raises confidence by 0.08, absence lowers it by 0.08 when context is
   required (e.g. bare Aadhaar-shaped digit groups are ignored without an
   Aadhaar/government-ID keyword). Some rules are `context_required` outright.
3. **Thresholding.** `DetectorConfig.min_confidence` (default 0.5) plus optional
   per-type `thresholds` overrides filter candidates.
4. **Overlap resolution.** Greedy deterministic selection ordered by
   confidence, then span length, then start offset, recognizer name. One span
   wins; digit groups inside a valid IBAN or card cannot double-report as
   Aadhaar/phone/etc.
5. **Reporting.** `DetectionReport` carries exact spans, entity text,
   confidence, method (`rule`/`context`/`ner`/`custom`), recognizer id,
   data class, label and a SHA-256 fingerprint per entity, plus aggregate
   `DetectionSignals` (counts by type/class, credential/PII flags,
   minimization requirement). `assess_privacy()` exposes only signals — no
   values.

## Interfaces

- `register_recognizer()` / `register_ner()` — custom rule recognizers
  (`RuleRecognizer` + `Rule`) and NER engines. `ORG_DEFINED_SENSITIVE` is
  reachable only through this path, keeping organization-defined classes
  explicit. Unknown entity types are rejected.
- `ProvisionedNer` wraps a caller-loaded spaCy-style pipeline;
  `ProvisionedPresidio` wraps a caller-constructed Presidio `AnalyzerEngine`.
  Both translate model labels into detector types, record model versions, and
  **never download models, NLTK data or recognizers** — the deployment must
  provision and license them.
- `detect(text, language=...)` / `detect_batch(...)` — synchronous, CPU-bound;
  isolate in a worker for untrusted bulk input. Limits: 64 KiB text,
  512 entities, 1024-item batches.
- `model_version` is a content hash over all recognizer/NER name+version pairs,
  so reports are attributable to an exact recognizer set.
- `DetectionReport.log_record()` emits hashes, counts, classes and versions
  only — no entity text — matching the `logs: no_prompts_no_arguments_no_payloads`
  minimization rule. Module code performs no logging of entity values.

## Languages

`language` is a BCP-47-style tag (default `en`). Rules declare per-rule
language sets; script-agnostic rules (email, cards, IBAN, API prefixes,
credentials, Aadhaar shape) apply to every language. English-only rules cover
phone labels, postal addresses, government-ID labels, doc refs and person
names. `supported_languages()` reports coverage; uncovered languages silently
degrade to the script-agnostic subset — callers needing guaranteed coverage
must check it explicitly.

**Hindi (`hi`) and Kannada (`kn`) feasibility.** spaCy ships no official Hindi
or Kannada pipeline; its multilingual `xx` models are not production PII
models. Presidio's transformer-based multilingual support exists but requires
provisioned models and per-language evaluation. Realistic options, none
implemented here: Stanza (ships `hi` and `kn` pipelines with NER), AI4Bharat
IndicNER/IndicBERT-family models, or organization-authored rule sets
(transliteration patterns, native postal formats). The evaluated evidence:
script-agnostic rules still catch emails and international phone numbers in
Devanagari/Kannada text, while names and labeled identifiers in those scripts
are missed. Treat `hi`/`kn` as **not supported** for name/address coverage
until a provisioned, evaluated NER engine is added.

## External library evaluation

- **Microsoft Presidio** (`presidio-analyzer`, MIT): the most complete
  off-the-shelf option — pattern recognizers plus context words, spaCy or
  transformer NLP engines, allow-list support, Python 3.12-compatible per its
  docs. Adopted here only as an optional `ProvisionedPresidio` adapter. In
  this environment `import spacy`/`presidio_analyzer` fails: native extension
  DLLs are blocked by application control policy, so **no Presidio/spaCy
  detection quality was measured** — only the adapter contract is tested with
  fakes.
- **spaCy** (MIT): `en_core_web_*` pipelines give PERSON NER; per-language
  pipelines must be pinned and licensed separately. Blocked here for the same
  reason; `ProvisionedNer` accepts any loaded pipeline.
- **Rule-based (implemented)**: deterministic, auditable, zero-dependency,
  strong precision on structured identifiers (cards/IBAN/email/keys) via
  checksum validators. Weaknesses: names without labels/honorifics, paraphrased
  addresses, unseen ID formats, and all non-English named entities.
- Alternatives noted for future evaluation: Stanza, GLiNER, Microsoft
  Presidio-Image-Redactor (image path, out of scope), scrubadub (less
  maintained). No additional library was added as a hard dependency.

## Actual evaluation

`python -m knowledge_security.research.pii_evaluation` writes
`research/results/pii_synthetic_v1.json`. 43 synthetic cases (31 English
positives/negatives mix, 12 negatives, 4 Hindi/Kannada probes), all fixtures
fictional or reserved-format; license at `datasets/pii_synthetic/LICENSE.txt`.
Entity-level scoring requires exact type+text agreement with hand-authored
gold; 10 timed repetitions per case.

Observed run (Python 3.11.9, rules-only, no NER):

- **Overall: precision 1.000, recall 0.972, F1 0.986, FNR 0.028** (TP=35,
  FP=0, FN=1). English-only: precision/recall/F1 = 1.000.
- Per-type: perfect scores for email, telephone, postal address, government
  ID, financial account, payment card, auth credential and confidential doc
  ID. PERSONAL_NAME recall 0.75 (unlabeled names missed — NER needed);
  API_KEY recall 0.75 before the `sk_`/`pk_`/`rk_` prefix fix, 1.00 after.
- **Hindi: recall 0.667** (email caught, name missed). **Kannada: recall
  1.000** on the two probes (email + international phone only).
- Latency: p50 ≈ 0.038 ms, p95 ≈ 0.066 ms per detection (430 samples,
  in-process, no model inference).

## Limitations

- Rule recall is bounded by pattern coverage; names, addresses and IDs in
  unseen formats are missed (measured FN rate is on fixtures, not a population
  estimate). Precision on this fixture set is perfect partly because negatives
  were authored to probe known FP classes — real-world FP rate will differ.
- Checksum validators (Luhn, mod-97) prove format validity, not that a number
  is a real card/IBAN; they reduce but do not eliminate false positives.
- Confidence values are heuristic scores, not calibrated probabilities.
- Span-level exact-match scoring penalizes partial overlaps; the detector
  itself does not attempt entity boundary refinement beyond capture groups.
- spaCy/Presidio quality, multilingual NER and image/audio PII are unevaluated
  here; deployment requires provisioned models, pinned versions and a fresh
  per-language evaluation before any coverage claim.
- `PERSONAL_NAME` rule detection is deliberately conservative; production use
  should pair it with a reviewed NER engine and human review for low-confidence
  findings.
