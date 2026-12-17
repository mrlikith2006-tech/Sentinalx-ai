# Multimodal document security scanner

`multimodal/document_scanner.py` scans approved document formats at Phase 4
ingress, composing the text validator's language detection, the image
validator, the privacy detector/redactor and (optionally) Devin's document
integrity checker via ports.

## Coverage

- **Formats**: PDF (pypdf), DOCX (safe ZIP+XML parse via defusedxml/ElementTree),
  TXT, Markdown, PNG, JPEG — magic-byte detection, declared-format mismatch flags.
- **Safe parsing**: no macro/script/executable execution; `/JavaScript`,
  `/OpenAction`, `/Launch`, `vbaProject.bin`, ActiveX and embedded binary
  parts are detected as `active_content_flags` → quarantine. External
  references are never resolved.
- **Extraction**: per-page text (PDF/DOCX/TXT/MD), embedded images (PDF image
  XObjects, DOCX `word/media/*`) delegated to `ImageValidator.assess_item`.
- **Assessment**: per-page `PageAssessment` (chars, entities, language, flags);
  document-level aggregation of entity counts, privacy classification
  (PUBLIC/INTERNAL/CONFIDENTIAL/RESTRICTED/UNKNOWN), risk signals, confidence.
- **Privacy**: `PiiDetector` on extracted text; optional `DataRedactor`
  produces a *separate* redacted representation (`redacted_sha256`) — the
  original `document_sha256` is never mutated.
- **Parse vs safety**: `parse_status` (parsed/partial/failed) is reported
  separately from `status`/`disposition`; the report carries an explicit
  "parsing is not confirmation of safety" note.
- **Dispositions**: accept / human_review / quarantine / reject.
- **Limits**: bytes, pages, extracted chars, embedded image count/bytes,
  batch size, timeout — all in `ScannerConfig`.
- **Events/history**: SECURITY_ASSESSED/BLOCKED (producer `security`),
  org-scoped bounded history, health monitoring, `scan_batch`.

## Evaluation (synthetic fixtures)

13 tests with generated TXT/MD/DOCX/PDF/PNG fixtures: format detection,
DOCX text+metadata extraction, PDF page extraction, image-native delegation,
unsupported rejection, active-content quarantine (fake `vbaProject.bin`),
PII-in-document → review, redacted representation separation, parse-vs-safety
distinction, batch/history/events, fail-closed identity.

## Limitations

- PDF text extraction depends on pypdf; scanned/image-only PDFs yield no text
  (embedded images are still assessed when present).
- OCR of embedded/document images requires the image validator's OCR port —
  unprovisioned in this environment, so OCR accuracy is unmeasured.
- Active-content detection is signature-based (known markers), not exhaustive;
  novel exploit carriers may pass — quarantine/review paths are the mitigation.
- No macro execution is ever attempted; encrypted PDFs without a password
  degrade to partial/failed parsing.
- DOCX parsing covers `word/document.xml` text runs; headers, footnotes,
  comments and tracked changes are not extracted.
- python-docx is not installed; parsing is hand-rolled ZIP+XML (safe, subset).
