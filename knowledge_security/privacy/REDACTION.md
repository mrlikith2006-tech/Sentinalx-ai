# Data redaction, pseudonymization and anonymization

`privacy/data_redactor.py` transforms detected sensitive entities;
`privacy/anonymizer.py` provides the reversible-mapping vault. Both consume
`PiiDetector` output — redaction inherits every detector limitation (see
PII_DETECTION.md); a clean redaction result never proves the input contained
nothing sensitive.

## Terminology (enforced, not aspirational)

- **MASK / REMOVE / REPLACE / GENERALIZE** are *redaction* methods. They
  reduce exposure; they do not establish anonymity.
- **PSEUDONYMIZE** substitutes a stable `PXN-<hmac>` token via
  `HmacPseudonymizer`. It is **reversible** by whoever controls the vault key
  and store, so it is personal-data processing, not anonymization.
- **Anonymization** in this codebase means irreversible REMOVE/GENERALIZE with
  no retained mapping (`anonymization_policy()`). Even then, quasi-identifiers
  may re-identify a person — no transform guarantees complete anonymity.

## Transformation methods

| Method | Behavior | Reversible? |
|---|---|---|
| MASK | Shape-preserving (`j***@example.com`); `keep_domain` optionally retains an email domain | No (information lost) |
| REMOVE | Deletes the span; for AUTH_CREDENTIAL/API_KEY the assignment label (`password:`, `api_key=`) is removed too, so the next word cannot be re-read as the secret | No |
| REPLACE | Static placeholder (`[TYPE]` or configured `placeholder`) | No |
| GENERALIZE | Category label (`[EMAIL]`, `[PERSON]`, …); `keep_domain` yields `[EMAIL]@domain` | No |
| PSEUDONYMIZE | Deterministic HMAC token, consistent for the same value+class within a namespace | Yes — via vault only |

## Pseudonymization vault

`HmacPseudonymizer(key, namespace, store, allow)`:

- Token = `PXN-` + HMAC-SHA256(key, `namespace|data_class|value`)[:32]. The
  same input always maps to the same token (cross-document consistency).
- Key must be ≥32 bytes, provisioned by the deployment — never logged or
  stored in reports.
- `resolve(token)` requires the injected `allow(action, token)` callback to
  permit `pseudonym.resolve`; default denies. Resolution returns the original
  value only to authorized callers.
- `revoke(token)` drops the mapping (erasure support).
- `InMemoryVaultStore` is non-durable, process-local — tests/evaluation only.
  Production needs an approved durable store behind the same access controls.

## Redaction pipeline

`DataRedactor(detector, policy, pseudonymizer=None, event_sink=None)`:

1. `detector.detect()` produces typed, positioned entities.
2. `_rule_for()` resolves the rule: JSON `field_policies` (dot paths, `*`
   segment wildcard, `[]` list marker) override entity-type rules, which fall
   back to the `"*"` wildcard.
3. Spans are rewritten back-to-front-equivalent (single pass, cursor-based);
   entity offsets in `RedactedEntity` refer to the **original** text.
4. **Residual assessment**: the detector re-runs on the output. Findings that
   are our own artifacts — `[LABEL]` placeholders, mask runs, issued `PXN-`
   tokens — are filtered out; genuine survivors count as residual. This caught
   real issues during development (masked addresses re-matching the address
   label rule, `password: inside` re-reading as a credential, `PXN-` tokens
   matching ID patterns).
5. **Review flagging**: entities below `review_threshold` (default 0.75) or
   any residual set `requires_review` + `review_reasons`; `fail_on_residual`
   escalates status to `residual_sensitive`.
6. **Reports**: `RedactionResult.report_metadata()` and the `event_sink`
   payload contain hashes, counts, methods, versions, utility ratios — never
   entity text or values. Exceptions carry stable codes only.

## APIs

- `redact_text(text, language=...)` / `redact_batch(texts)` — plain text.
- `redact_json(data)` — recursively redacts every string scalar, preserves
  keys, structure, non-string types and ordering; per-path `FieldPolicy`
  overrides; rejects unsupported types and >4096 strings.
- `redact_text_event(text)` — async wrapper publishing a metadata-only event.
- `RedactionPolicy.version` versions the rule set; `detector_version` binds
  reports to the exact recognizer set.

## Utility and formatting

MASK/GENERALIZE preserve surrounding text and most punctuation; REMOVE deletes
inline (may leave double spaces — cosmetic, documented). JSON redaction
preserves schema shape exactly. `utility.length_ratio` reports size change;
semantic adequacy is not measured automatically.

## Actual evaluation

`python -m knowledge_security.research.redaction_evaluation` writes
`research/results/redaction_synthetic_v1.json`: 22 synthetic records (20 text,
1 JSON, negatives included) × 4 policies × 5 timed runs.

Observed run (Python 3.11.9, rules-only detector):

| Policy | Verbatim leak | Residual detection | Review rate | Length ratio | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| mask_default | 0.0 | 0.0 | 0.18 | 0.69 | 0.087 | 0.37 |
| generalize_anonymize | 0.0 | 0.0 | 0.18 | 0.80 | 0.088 | 0.28 |
| pseudonymize | 0.0 | 0.0 | 0.18 | 1.38 | 0.105 | 0.31 |
| remove_all | 0.0 | 0.0 | 0.18 | 0.53 | 0.084 | 0.26 |

- **Zero verbatim leaks and zero detector-visible residuals** on fixtures —
  expected: fixtures use formats the detector fully covers. Real-world leak
  rates will be higher wherever detection misses (unlabeled names, novel ID
  formats, non-English text).
- Review rate ~18% comes from low-confidence detections (bare phone numbers),
  not failures.
- PSEUDONYMIZE inflates length (~38%) due to 36-char tokens; REMOVE shrinks
  text ~47%. Utility is approximated by length ratio only — no human
  adequacy rating was performed.

## Limitations

- Effectiveness is bounded by detector recall; redaction cannot remove what
  was never detected. NER-backed detection and per-language evaluation remain
  future work (see PII_DETECTION.md).
- MASK preserves shape, which can leak length/format information; GENERALIZE
  is safer but loses utility. `keep_domain` retains email domains — a policy
  choice that may itself be sensitive for small organizations.
- PEM redaction removes the header line; armored key bodies are out of scope.
- Residual artifact filtering recognizes this module's own outputs; foreign
  placeholder styles may still count as residual (fail-safe direction).
- The in-memory vault is non-durable; production pseudonymization needs an
  approved store, key management and audited resolve paths.
- No claim of complete anonymity is made anywhere in this framework.
