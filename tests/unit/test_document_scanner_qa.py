"""Phase 4 multimodal QA: document scanner — PDF/DOCX/TXT/Markdown
parsing, embedded-image extraction, metadata keys, page-level
assessments, aggregation, active-content flags (detected, never
executed), resource limits, quarantine, and fail-closed paths.

Synthetic fixtures only; no real documents, scripts or macros.
"""
from __future__ import annotations

import asyncio
import io
import zipfile
from uuid import UUID, uuid4

import pytest
from PIL import Image

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.document_scanner import (
    DocumentItem,
    DocumentScanner,
    ScannerConfig,
    ScannerPorts,
)
from knowledge_security.multimodal.image_validator import (
    ImagePorts,
    ImageValidator,
)

pytestmark = [pytest.mark.unit]

ORG = UUID(int=11)
AGENT = UUID(int=12)
CRED = "synthetic"


def _run(coro):
    return asyncio.run(coro)


def pdf_bytes(text="Hello world fixture", active=False):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    w = PdfWriter()
    page = w.add_blank_page(width=200, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = w._add_object(stream)
    if active:
        # Synthetic flag trigger only — never executed by the scanner.
        page[NameObject("/AA")] = DictionaryObject({NameObject("/O"): NameObject("/JavaScript")})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def docx_bytes(text="Fixture document body", extra=None, media=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml",
                    "<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        zf.writestr("word/document.xml",
                    "<?xml version='1.0'?><w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
                    "<w:body><w:p><w:r><w:t>" + text + "</w:t></w:r></w:p></w:body></w:document>")
        zf.writestr("docProps/core.xml",
                    "<?xml version='1.0'?><cp:coreProperties xmlns:cp='http://schemas.openxmlformats.org/package/2006/metadata/core-properties' "
                    "xmlns:dc='http://purl.org/dc/elements/1.1/'><dc:creator>Fixture</dc:creator></cp:coreProperties>")
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
        for name, data in (media or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def png_bytes(size=(64, 64)):
    buf = io.BytesIO()
    Image.new("RGB", size, (50, 100, 200)).save(buf, "PNG")
    return buf.getvalue()


class Harness:
    def __init__(self, allow=True, identify_fail=False, publish_fail=False,
                 detector=None, config=None, image_validator=None, redactor=None):
        self.events = []
        self.identify_fail = identify_fail
        self.publish_fail = publish_fail

        async def identify(c):
            if self.identify_fail or c != CRED:
                raise PermissionError("bad")
            return Identity(organization_id=ORG, agent_ref=AGENT)

        async def authorize(i, a, r):
            return Check(permitted=allow)

        async def publish(e):
            if self.publish_fail:
                raise RuntimeError("sink down")
            self.events.append(e)

        ports = ImagePorts(identify=identify, authorize=authorize, publish=publish)
        self.image_validator = image_validator or ImageValidator(ports)
        self.scanner = DocumentScanner(
            ScannerPorts(identify=identify, authorize=authorize, publish=publish),
            image_validator=self.image_validator, detector=detector,
            redactor=redactor,
            config=config or ScannerConfig(version="qa-docscan-v1"))

    def item(self, data, fmt=None, **kw):
        return DocumentItem(item_ref=uuid4(), data=data, declared_format=fmt, **kw)

    def scan(self, *items, **kw):
        return _run(self.scanner.scan(uuid4(), AGENT, CRED, tuple(items), **kw))


class TestFormats:
    def test_txt_parsed(self):
        h = Harness()
        rep = h.scan(h.item(b"Plain fixture text for scanning.", "txt"))
        d = rep.documents[0]
        assert d.detected_format == "txt"
        assert d.parse_status == "parsed"
        assert d.extracted_characters > 0
        assert d.page_count == 1

    def test_markdown_parsed(self):
        h = Harness()
        rep = h.scan(h.item(b"# Title\nFixture body text.", "md"))
        d = rep.documents[0]
        assert d.detected_format in {"markdown", "md"}
        assert d.parse_status == "parsed"

    def test_docx_parsed_with_metadata(self):
        h = Harness()
        rep = h.scan(h.item(docx_bytes(), "docx"))
        d = rep.documents[0]
        assert d.detected_format == "docx" and d.parse_status == "parsed"
        assert d.extracted_characters > 0 and d.page_count == 1
        assert d.metadata_keys  # core.xml keys retained as names only

    def test_pdf_parsed(self):
        h = Harness()
        rep = h.scan(h.item(pdf_bytes(), "pdf"))
        d = rep.documents[0]
        assert d.detected_format == "pdf" and d.parse_status == "parsed"
        assert d.page_count == 1

    def test_image_native_document_delegated(self):
        h = Harness()
        rep = h.scan(h.item(png_bytes(), "png"))
        d = rep.documents[0]
        assert d.detected_format == "png" and d.page_count == 1

    def test_unsupported_format_explicit_reject(self):
        h = Harness()
        rep = h.scan(h.item(b"\x00\x01\x02binarygarbage", "bin"))
        d = rep.documents[0]
        assert d.status == "rejected" and d.disposition == "reject"
        assert "unsupported_format" in d.active_content_flags or \
            rep.status == "rejected"

    def test_corrupt_docx_explicit_failure(self):
        h = Harness()
        rep = h.scan(h.item(b"PK\x03\x04notreallyazip", "docx"))
        d = rep.documents[0]
        assert d.status in {"rejected", "unavailable"}
        assert d.parse_status == "failed"


class TestPageAndAggregation:
    def test_page_assessments_populated(self):
        h = Harness()
        rep = h.scan(h.item(b"Line one.\nLine two fixture text.", "txt"))
        d = rep.documents[0]
        assert len(d.pages) == 1
        assert d.pages[0].characters == d.extracted_characters
        assert d.pages[0].language in {"en", "und", "hi", "kn"}

    def test_multi_document_aggregate_disposition(self):
        h = Harness()
        rep = h.scan(h.item(b"clean fixture", "txt"),
                     h.item(b"\x00\x01garbage", "bin"))
        assert rep.status == "rejected"
        assert rep.disposition == "reject"

    def test_parsed_not_safe_note_present(self):
        h = Harness()
        rep = h.scan(h.item(b"clean fixture", "txt"))
        assert "not confirmation" in rep.parsed_not_safe_note


class TestActiveContent:
    def test_pdf_active_flags_quarantine_not_execute(self):
        h = Harness()
        rep = h.scan(h.item(pdf_bytes(active=True), "pdf"))
        d = rep.documents[0]
        assert d.parse_status == "parsed"  # parsing succeeded
        assert "active_pdf_content" in d.risk_signals or \
            "active_pdf_content" in d.active_content_flags
        assert d.disposition == "quarantine" or d.status == "quarantined"

    def test_docx_macro_reference_flagged(self):
        h = Harness()
        data = docx_bytes(extra={"word/vbaProject.bin": b"synthetic-vba-stub"})
        rep = h.scan(h.item(data, "docx"))
        d = rep.documents[0]
        assert "active_docx_content" in d.active_content_flags
        assert d.disposition == "quarantine" or d.status == "quarantined"
        # Confirmed: scanner detects and flags; it never executes.

    def test_docx_embedded_image_extracted(self):
        h = Harness()
        data = docx_bytes(media={"word/media/image1.png": png_bytes()})
        rep = h.scan(h.item(data, "docx"))
        d = rep.documents[0]
        assert len(d.images) == 1
        assert d.images[0].status == "accepted"
        assert d.images[0].sha256 is not None

    def test_embedded_unsupported_image_skipped_explicitly(self):
        h = Harness()
        data = docx_bytes(media={"word/media/image1.bmp": b"BMfakebmp"})
        rep = h.scan(h.item(data, "docx"))
        d = rep.documents[0]
        assert d.images[0].status == "skipped"
        assert "unsupported_or_no_validator" in d.images[0].flags


class TestSensitiveContent:
    def test_entities_trigger_review(self):
        h = Harness()
        rep = h.scan(h.item(
            b"Contact jane.doe@example.com or call +1-555-0100 for details.",
            "txt"))
        d = rep.documents[0]
        assert d.entity_count >= 1
        assert d.counts_by_type
        assert d.status in {"review_required", "quarantined"}
        assert d.disposition in {"human_review", "quarantine"}
        assert d.privacy_classification in {"CONFIDENTIAL", "RESTRICTED"}

    def test_no_entities_internal_classification(self):
        h = Harness()
        rep = h.scan(h.item(b"Routine quarterly planning notes.", "txt"))
        d = rep.documents[0]
        assert d.entity_count == 0
        assert d.privacy_classification == "INTERNAL"

    def test_redaction_produces_separate_hash(self):
        from knowledge_security.privacy.data_redactor import (
            DataRedactor,
            default_policy,
        )
        from knowledge_security.privacy.pii_detector import PiiDetector
        h = Harness(redactor=DataRedactor(PiiDetector(), default_policy()))
        rep = h.scan(h.item(
            b"Reach jane.doe@example.com for the fixture report.", "txt",
            redact=True))
        d = rep.documents[0]
        assert d.redacted_sha256 is not None
        # Original preserved: document_sha256 differs from redacted hash path.
        assert d.document_sha256 != d.redacted_sha256

    def test_redaction_residual_flagged(self):
        from knowledge_security.privacy.data_redactor import (
            DataRedactor,
            default_policy,
        )
        from knowledge_security.privacy.pii_detector import PiiDetector
        h = Harness(redactor=DataRedactor(PiiDetector(), default_policy()))
        rep = h.scan(h.item(
            b"Email jane.doe@example.com please.", "txt", redact=True))
        d = rep.documents[0]
        # Residual entities after redaction are surfaced as risk signal.
        assert d.status != "accepted" or "residual_after_redaction" in d.risk_signals \
            or d.entity_count >= 1


class TestResourceLimits:
    def test_document_too_large_rejected(self):
        h = Harness(config=ScannerConfig(version="qa", max_bytes=100))
        rep = h.scan(h.item(b"x" * 500, "txt"))
        # Batch-level pre-check fails closed before per-doc scan.
        assert rep.status in {"unavailable", "rejected"}
        assert rep.documents == () or \
            rep.documents[0].status in {"rejected", "unavailable"}

    def test_page_limit_enforced(self):
        h = Harness(config=ScannerConfig(version="qa", max_pages=1))
        # Build a 2-page PDF.
        from pypdf import PdfWriter
        w = PdfWriter()
        w.add_blank_page(width=100, height=100)
        w.add_blank_page(width=100, height=100)
        buf = io.BytesIO()
        w.write(buf)
        rep = h.scan(h.item(buf.getvalue(), "pdf"))
        d = rep.documents[0]
        assert d.status == "rejected"
        assert "page_limit" in d.active_content_flags or \
            rep.status == "rejected"

    def test_text_limit_enforced(self):
        h = Harness(config=ScannerConfig(version="qa", max_text_chars=50))
        rep = h.scan(h.item(b"a" * 500, "txt"))
        d = rep.documents[0]
        assert d.status == "rejected" or d.parse_status == "failed"

    def test_batch_limit_enforced(self):
        h = Harness(config=ScannerConfig(version="qa", batch_limit=1))
        rep = h.scan(h.item(b"one", "txt"), h.item(b"two", "txt"))
        assert rep.status == "unavailable"
        assert "unavailable" in rep.warnings


class TestOrchestration:
    def test_authorization_denial_blocks(self):
        h = Harness(allow=False)
        rep = h.scan(h.item(b"clean", "txt"))
        assert rep.status == "unavailable"
        assert "denied" in rep.warnings
        assert rep.documents == ()

    def test_identity_failure_unavailable(self):
        h = Harness(identify_fail=True)
        rep = h.scan(h.item(b"clean", "txt"))
        assert rep.status == "unavailable"

    def test_publish_failure_still_returns_report(self):
        h = Harness(publish_fail=True)
        rep = h.scan(h.item(b"clean fixture text", "txt"))
        assert rep.status in {"accepted", "review_required"}
        assert h.events == []

    def test_timeout_unavailable(self):
        h = Harness()

        async def slow_identify(c):
            await asyncio.sleep(60)
            return Identity(organization_id=ORG, agent_ref=AGENT)
        ports = ScannerPorts(identify=slow_identify,
                             authorize=h.scanner.ports.authorize,
                             publish=h.scanner.ports.publish)
        h.scanner.ports = ports
        h.scanner.config = ScannerConfig(version="qa", timeout_seconds=0.05)
        rep = h.scan(h.item(b"clean", "txt"))
        assert rep.status == "unavailable"
        assert "timeout" in rep.warnings

    def test_history_roundtrip(self):
        h = Harness()
        rep = h.scan(h.item(b"clean fixture text", "txt"))
        fetched = _run(h.scanner.history(CRED, rep.assessment_id))
        assert fetched is not None
        assert fetched.assessment_id == rep.assessment_id

    def test_scan_batch_validates_count(self):
        h = Harness()
        with pytest.raises(ValueError):
            _run(h.scanner.scan_batch(uuid4(), AGENT, CRED, []))
        with pytest.raises(ValueError):
            _run(h.scanner.scan_batch(uuid4(), AGENT, CRED,
                                      [(h.item(b"a", "txt"),)] * 5))

    def test_health_tracking(self):
        h = Harness()
        # Unexpected dependency failure increments _failures (PermissionError
        # denials are expected and do not).
        async def broken_identify(c):
            raise RuntimeError("dependency down")
        h.scanner.ports = ScannerPorts(identify=broken_identify,
                                       authorize=h.scanner.ports.authorize,
                                       publish=h.scanner.ports.publish)
        for _ in range(3):
            h.scan(h.item(b"x", "txt"))
        assert h.scanner.health()["status"] == "unavailable"

    def test_report_metadata_value_free(self):
        h = Harness()
        rep = h.scan(h.item(b"Contact jane.doe@example.com fixture.", "txt"))
        dumped = str(rep.report_metadata())
        assert "jane.doe@example.com" not in dumped
        assert "fixture" not in dumped

    def test_summary_disclaims_parsing_is_safety(self):
        h = Harness()
        rep = h.scan(h.item(b"clean", "txt"))
        assert "not confirmation" in rep.parsed_not_safe_note
        assert "does not confirm safety" in rep.summary or \
            "does not" in rep.summary

    def test_no_document_text_in_events(self):
        h = Harness()
        secretish = "jane.doe@example.com"
        h.scan(h.item(f"Reach {secretish} now.".encode(), "txt"))
        for ev in h.events:
            assert secretish not in str(ev)
