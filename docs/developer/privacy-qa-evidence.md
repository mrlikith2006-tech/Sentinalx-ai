# Phase 4 Privacy — QA Evidence

Owner: Qwen (`knowledge_security/privacy/`). QA author: GitHub Copilot.
Branch: `feature/quality-assurance`. All personal data fictional
(`@example.com`, 555-01xx numbers, reserved-format identifiers).
No real PII, no regulatory-compliance claims.

## New test files (81 tests)

| File | Tests | Area |
|---|---|---|
| `tests/privacy/test_pii_detection_qa.py` | 18 | detection metrics, entity schema/positions, overlaps, thresholds, languages, batch/limits, privacy-safe outputs |
| `tests/privacy/test_redaction_qa.py` | 31 | MASK/REMOVE/REPLACE/GENERALIZE/PSEUDONYMIZE, JSON redaction, batch, residual assessment, report metadata, pseudonymizer |
| `tests/privacy/test_governance_qa.py` | 32 | `PrivacyEngine` outcomes, `DataGovernance` retention/lifecycle/deletion/exceptions/export/incidents |

## Requirement → test mapping

1. **Sensitive detection** — `TestDetectionMetrics` labeled corpus (12 cases, all 9 entity types).
2. **Entity schemas** — `DetectedEntity` closed/frozen, `data_class` mapping, fingerprint = sha256 of span.
3. **Position tracking** — exact `start`/`end` verified against `text.index()`.
4. **Overlapping entities** — greedy confidence resolution; no overlapping spans in output.
5. **Thresholds** — global `min_confidence` + per-type `thresholds` overrides verified both directions.
6. **English recognition** — context rules (`PERSONAL_NAME`, labeled phones) fire under `en`.
7. **Additional languages** — script-agnostic `*` rules apply under `hi`/`es`; custom recognizer adds `es`; English-only rules correctly skip.
8–12. **Masking/removal/replacement/generalization/pseudonymization** — `TestTransformMethods`, each verified on output text.
13. **JSON redaction** — nested strings, lists, `FieldPolicy` path override, non-string scalars preserved, type/size limits.
14. **Document text redaction** — `redact_text`/`redact_batch`.
15. **Batch** — `redact_batch`/`detect_batch` bounds (≤1024).
16. **Residual assessment** — re-detection on output; transformation artifacts filtered; genuine survivors counted (`residual_rate`).
17. **Data minimization** — `minimization_candidates` returns review queue only, never deletes.
18. **Sensitivity classification** — engine `_classify_item` floors + declared class; undeclared → UNKNOWN (fail closed).
19. **Privacy risk** — `PrivacyRisk` value/confidence/factors; `risk_observation`/`risk_signals` bridge to central `Signals.privacy`.
20. **Policy references** — `PrivacyPolicyView` over `privacy_policy.yaml`; unknown purpose → fail closed.
21–24. **Retention/expiration/deletion/lifecycle** — `register_record` computes `expires_at` from policy; `sweep` marks expired (never deletes); `request_deletion` per-record authz + identity match + 48h notice window + post-delete verification; `RetentionException` requires independent approver; `activate_policy` requires review.
25. **Privacy-safe logging** — `log_record()`, `report_metadata()`, `assess_privacy()` verified to exclude entity text/values (asserted by substring checks).
26. **Service failure** — broken detector → `UNKNOWN`; identify failure → `PROCESSING_RESTRICTED`; identity mismatch → `PROCESSING_RESTRICTED`; publish failure doesn't alter assessment; `health()` degrades after 3 consecutive failures.

## Measured metrics (actual, small synthetic corpus)

- **Entity-level recall: 100%** on the 12-case labeled corpus (11 positive + benign controls); precision 100%, F1 1.0 on this corpus — *not* a production estimate.
- **Residual sensitive-information rate**: 0 on clean redactions; ≥1 counted when a transformation artifact remains detectable (verified via planted `TOKEN-*` recognizer).
- **Information utility**: `length_ratio`, `entities_transformed`, `fields_transformed` reported per result.
- **Latency**: `detect_batch` of 10 × ~1.4KB texts completes in well under the 10s test bound (actual ~tens of ms on this machine).

## Coverage

`knowledge_security/privacy/` at **95%** combined (owner + QA suites):
`anonymizer` 100%, `data_redactor` 96%, `data_retention` 94%,
`pii_detector` 94%, `privacy_engine` 94%. Exceeds the 90% target.

## Invariants verified

- Sensitive values excluded from logs/events/reports (substring assertions on `log_record`, `report_metadata`, event payloads).
- Redaction reports carry hashes/counts/methods — never original values.
- Org isolation: cross-org record registration denied; cross-org deletion → `not_found`; incidents scope-checked.
- Unavailable privacy services cannot approve: detector failure → UNKNOWN; credential failure → PROCESSING_RESTRICTED; unknown purpose → `purpose_allowed=False`.
- Deletion requires `requested_by == agent_ref` + per-record `privacy.records.delete` grant + verification re-read.
- **Pseudonymization ≠ anonymization**: tokens are deterministic HMACs — equal inputs produce equal tokens (linkable); `resolve` denied by default and requires explicit allow; `revoke` supports erasure. Test `test_pseudonymization_is_not_anonymization` documents this.

## Limitations (honest)

- Rule-based detection is English-oriented; other languages rely on `*` rules or provisioned NER (spaCy/Presidio adapters tested synthetically — no real models downloaded).
- Pseudonyms are reversible with the key + vault; `InMemoryVaultStore` is non-durable dev-only.
- Residual detection is only as good as the detector — undetectable-by-rules sensitive data passes through.
- No regulatory compliance (GDPR/DPDP/HIPAA) is claimed; tests verify engineering invariants only.
- `multimodal`/image redaction paths have separate owner suites, not duplicated here.
