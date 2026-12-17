# Defensive image validation

`multimodal/image_validator.py` validates untrusted images at Phase 4 ingress.
All 19 requirements are implemented; reports/events are metadata-only.

## Coverage

- **Formats**: PNG, JPEG, WebP, TIFF — sniffed from magic bytes via Pillow;
  everything else (GIF included) is `rejected`/`unsupported_format`.
- **Limits**: compressed bytes, decoded pixels, frames, dimensions,
  metadata size — all configurable in `ValidatorConfig`.
- **Integrity**: full decode of a bounded thumbnail under the pixel ceiling;
  `image_sha256` + `pixel_sha256` provenance hashes; `verify`-equivalent parse.
- **Metadata**: EXIF/info **key names only** — values are never retained;
  `strip_metadata` policy flag; GPS/EXIF presence raises `exif_metadata` risk.
- **Decoding safety**: no embedded content execution; Pillow-only decode.
- **OCR**: optional injected `OcrPort` (deployment-provisioned, licensed).
  `run_ocr` without a port → `unavailable` + review, never silent pass.
  Extracted text goes through `PiiDetector` when attached; sensitive OCR text
  → `ocr_sensitive_content` risk + review.
- **Provenance/consistency**: declared-vs-detected format mismatch flags;
  source/document refs carried as UUIDs.
- **Privacy risk**: `risk_signals` (exif_metadata, ocr_sensitive_content,
  unsupported_format, resource_limit); confidence per item and aggregate.
- **Review**: low-confidence/mismatch/limit outcomes → `review_required`;
  per-item status `accepted`/`review_required`/`rejected`/`unavailable`.
- **Events/history/batch**: `SECURITY_ASSESSED`/`SECURITY_BLOCKED`
  (producer `security`), org-scoped bounded history, `validate_batch` ≤8
  batches × `batch_limit` items.

## Library evaluation

- **Pillow 12.1.1** (MIT-CMU): installed and used — format sniffing, bounded
  decode, EXIF key enumeration. Feasible on CPU; decompression-bomb surface
  is contained by hard byte/pixel/frame ceilings.
- **OCR**: `pytesseract` not installed (no Tesseract binary); no OCR engine
  was provisioned, so OCR accuracy is **unmeasured** — the `OcrPort` contract
  is tested with a fake. Candidates for provisioning: Tesseract
  (`pytesseract`), EasyOCR, or a hosted vision API behind the same port.
- **Vision-language models**: not evaluated — heavyweight, out of scope for
  the defensive-validation role; would need separate licensing/compute review.

## Actual results (synthetic Pillow-generated fixtures)

13 tests: all four formats accepted; non-image and GIF rejected; declared
mismatch → review; byte/pixel limits enforced; EXIF keys extracted without
values; OCR port exercised with fake engine (PII in OCR text → review);
unauthenticated/denied → unavailable; events metadata-only.

## Limitations

- Validation does **not** detect every security issue: steganography,
  polyglot files, adversarial perturbations, CSAM and semantic content risks
  are out of scope. No facial identification or attribute inference exists.
- GIF/animated formats beyond `max_frames=1` default are rejected by policy;
  TIFF multipage limited to `max_frames`.
- OCR accuracy, multilingual OCR and VLM-based content screening are
  unevaluated pending provisioned engines.
- `pixel_sha256` is a thumbnail hash for tamper-evidence, not a content
  fingerprint of full resolution.
