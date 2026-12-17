# Multimodal text security validation

`multimodal/text_validator.py` validates untrusted text before retrieval/
generation. All 18 required capabilities are implemented; reports and events
are metadata-only (hashes, counts, codes, versions — never raw text).

## Coverage

- **Input/encoding/Unicode**: type/empty checks, control + bidi character
  detection, NFC normalization into an *analysis copy*. `source_sha256` binds
  the report to the exact original bytes — normalization never alters evidence.
- **Length**: configurable `max_text_length`, batch cap.
- **Language ID**: deterministic script-first detection — Devanagari→`hi`,
  Kannada→`kn`, Latin→English function-word probe, else `und`. No external
  language model; coverage is honestly limited to `en`, `hi`, `kn`.
- **Structure**: JSON parse validation, markup sniffing, CSV delimiter
  consistency; declared-format mismatch flags.
- **Sensitive info**: optional injected `PiiDetector` (entity counts/types).
- **Defensive assessment**: `classify` port; `DeepSeekTextClassifier` adapts the
  Phase 3 `InputClassificationRequest` inference contract — no retraining or
  duplicated detectors. Unavailable classifier → `unavailable`/review, never
  silent accept.
- **Provenance/consistency**: `TextProvenance` (refs, version, digest);
  digest is checked against the *original* text hash; missing provenance and
  language/format mismatches are flagged.
- **Confidence/status**: per-item and aggregate status
  (`accepted`/`review_required`/`rejected`/`unavailable`), heuristic
  confidence, warnings, human-readable summary, bounded org-scoped history,
  `SECURITY_ASSESSED`/`SECURITY_BLOCKED` events (producer `security`).

## Actual evaluation

`python -m knowledge_security.research.text_validation_evaluation` →
`research/results/text_validation_synthetic_v1.json`: 12 harmless synthetic
cases (en/hi/kn, JSON, malformed JSON, PII, injection attempt, undetermined,
control chars).

Observed run (Python 3.11.9, stub classifier + real PiiDetector):

- Status accuracy 75%; clean false-positive rate 20% (1/5 — the undetermined
  punctuation case); flag-miss rate 0%.
- Latency p50 ≈ 0.11 ms, p95 ≈ 0.30 ms per item.

## Limitations

- Language ID is heuristic: only `en`/`hi`/`kn` are supported; other scripts
  report `und`/`unsupported_language` and force review. Latin non-English
  text may misclassify as `en`.
- The evaluated classifier is a synthetic stub; real Phase 3 model accuracy
  is unmeasured here — wire `DeepSeekTextClassifier` with a provisioned
  `infer` callable for production evidence.
- Threat categories depend entirely on the injected classifier contract.
- Small fixture set; metrics are functional evidence, not population estimates.
