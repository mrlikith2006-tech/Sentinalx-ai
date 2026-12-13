# Multimodal Security QA Evidence — Phase 4

Scope: `knowledge_security/multimodal/` — text validation, image
validation, document scanning. Owner: Qwen. QA owner: GitHub Copilot.
Branch: `feature/quality-assurance`.

## Suites added (118 tests)

| Suite | Layer | Tests | Coverage |
|---|---|---|---|
| `tests/unit/test_text_validation_qa.py` | unit | 31 | encoding/Unicode NFC, length bounds, EN/HI/KN language ID, unsupported-language flags, format detection (plain/json/markup/csv), malformed JSON, control/bidi chars, PII → review, classifier port matrix, privacy denial, publish failure, timeout, history |
| `tests/unit/test_image_validation_qa.py` | unit | 25 | PNG/JPEG/WEBP/TIFF accepted; GIF + non-image explicit reject; declared-format mismatch; byte/dimension/pixel/metadata limits; EXIF key-names-only minimization; SHA-256 image+pixel hashes; OCR completed/unavailable/failed/sensitive-text paths |
| `tests/unit/test_document_scanner_qa.py` | unit | 32 | PDF/DOCX/TXT/Markdown parsing, embedded-image extraction (accepted/skipped/error), core.xml metadata keys, page-level assessments, multi-doc aggregation, active-content flags → quarantine, entity → review/CONFIDENTIAL/RESTRICTED, redaction hash chain, page/text/byte/batch limits, timeout, health tracking, value-free reports |
| `tests/integration/test_multimodal_pipeline_qa.py` | integration | 11 | composed text→image→document pipelines, PII end-to-end, redaction preserves original digest, cross-org history isolation, missing-validator fail-closed |
| `tests/api_contract/test_multimodal_schemas_qa.py` | api_contract | 12 | all DTOs frozen + `extra="forbid"`, field/hash bounds, closed status/disposition enums, config limits, metadata-only exports |
| `tests/security_regression/test_multimodal_invariants.py` | security_regression | 7 | INV-MM-1..7 below |

## Verified invariants (all pass)

- **INV-MM-1** Unsupported/corrupt inputs → explicit `rejected`/`unavailable`, never silent accept.
- **INV-MM-2** `parse_status="parsed"` ≠ safety — parsed docs with entities still get `review_required`/`quarantined`; report carries `parsed_not_safe_note`.
- **INV-MM-3** Active content (PDF `/JavaScript`, DOCX `vbaProject.bin`) → quarantine/human_review. The scanner only regex-flags byte patterns; there is no execution path — confirmed by inspection and by disposition assertions.
- **INV-MM-4** Reports, `report_metadata()`, summaries and published events carry hashes/counts/codes only — substring-asserted absence of fixture PII.
- **INV-MM-5** Missing classifier → item `unavailable`; missing image validator → image docs never `accepted`; broken ports → `unavailable` + health degradation.
- **INV-MM-6** Assessment history keyed by `(organization_id, assessment_id)`; other tenants get `None`.
- **INV-MM-7** Authorization denial yields zero per-item assessments (`documents == ()`).

## Actual results

- New suites: **118 passed**.
- Full suite (`pytest tests/ knowledge_security/tests`): **1821 passed, 1 skipped, 2 xfailed, 1 failed** — sole failure is the intentional R-09 frozen-contract drift (`test_release_contract_manifest`), Codex-owned, unchanged.
- `knowledge_security/multimodal/` coverage (owner + QA suites): **90%** — text_validator 91%, image_validator 93%, document_scanner 87%.
- `ruff check` on all new files: clean.

## Format support actually verified

- **Text:** plain, JSON (valid + malformed), markup, CSV detection; EN/HI/KN identification; other scripts → `language_supported=False` / unsupported warnings.
- **Images:** PNG, JPEG, WEBP, TIFF decode-verified via PIL; GIF and non-image bytes rejected explicitly.
- **Documents:** PDF (pypdf text extraction), DOCX (ZIP + `word/document.xml` via defusedxml), TXT, Markdown. Image-native PNG/JPEG docs delegate to `ImageValidator`. Embedded `word/media/*` images extracted and assessed.

## Limitations and honest caveats

- **Active-content detection is regex-based** (`_ACTIVE_PDF`, `_ACTIVE_DOCX`) — it flags known markers in the first 2–4 MB. Novel/obfuscated active content may evade it; quarantine is advisory, not proof of safety.
- **PDF embedded-image extraction** (`page.images`) is environment-dependent; DOCX `word/media/` extraction is deterministic and covered. PDF image paths partially covered (87% module coverage reflects this).
- **OCR** is port-injected; no real OCR engine is bundled — tested via deterministic stub only.
- **No script/macro execution occurs anywhere** in the pipeline (verified: scanner performs byte-pattern search only; images decoded via PIL thumbnail under pixel ceilings).
- Parsing success is reported separately from safety (`parse_status` vs `status`/`disposition`) — tests assert the distinction rather than conflating them.
- `QdrantVectorStore`-style external dependencies do not apply here; all tests use in-process synthetic fixtures.

## Defects / observations for Qwen

None confirmed. Non-blocking observations:

- `DocumentScanner.scan` batch-level `document_too_large` check raises before per-item assessment, so oversized batches return `documents == ()` with `unavailable` — consistent fail-closed, but per-item granularity is lost for mixed batches (by design; documented).
- `_detect_format` returns `("docx", ...)` for any `PK` ZIP lacking `word/document.xml` — flagged `not_docx` downstream → explicit reject. Behavior verified; note the intermediate mislabel is internal only.
