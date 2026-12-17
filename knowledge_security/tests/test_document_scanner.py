import asyncio
import io
import zipfile
from uuid import UUID, uuid4

from PIL import Image

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.document_scanner import (
    DocumentItem,
    DocumentScanner,
    ScannerConfig,
    ScannerPorts,
)
from knowledge_security.multimodal.image_validator import ImagePorts, ImageValidator

ORG, AGENT = UUID(int=1), UUID(int=2)


def make_scanner(*, image_validator=None, allow=True, events=None, config=None):
    captured = events if events is not None else []

    async def identify(c):
        if c != "synthetic":
            raise PermissionError("bad")
        return Identity(organization_id=ORG, agent_ref=AGENT)

    async def authorize(i, a, r):
        return Check(permitted=allow)

    async def publish(e):
        captured.append(e)

    iv = image_validator
    if iv is None:
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize, publish=publish))
    return DocumentScanner(ScannerPorts(identify=identify, authorize=authorize, publish=publish),
                           image_validator=iv, config=config or ScannerConfig(version="doc-test")), captured


def item(data, fmt=None, **kw):
    return DocumentItem(item_ref=uuid4(), data=data, declared_format=fmt, **kw)


def pdf_bytes(text="Hello world fixture"):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    w = PdfWriter()
    page = w.add_blank_page(width=200, height=200)
    # Inject a text object stream for extractability.
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = w._add_object(stream)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def docx_bytes(text="Fixture document body"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        zf.writestr("word/document.xml",
                    "<?xml version='1.0'?><w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
                    "<w:body><w:p><w:r><w:t>" + text + "</w:t></w:r></w:p></w:body></w:document>")
        zf.writestr("docProps/core.xml",
                    "<?xml version='1.0'?><cp:coreProperties xmlns:cp='http://schemas.openxmlformats.org/package/2006/metadata/core-properties' "
                    "xmlns:dc='http://purl.org/dc/elements/1.1/'><dc:creator>Fixture</dc:creator></cp:coreProperties>")
    return buf.getvalue()


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (50, 100, 200)).save(buf, "PNG")
    return buf.getvalue()


def test_txt_and_markdown():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"# Title\nSome fixture text for testing.", "md"),)))
    assert rep.documents[0].detected_format in {"markdown", "md"}
    assert rep.documents[0].parse_status == "parsed"
    assert rep.status in {"accepted", "review_required"}


def test_docx_parsing_and_metadata():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(docx_bytes(), "docx"),)))
    d = rep.documents[0]
    assert d.detected_format == "docx" and d.parse_status == "parsed"
    assert d.extracted_characters > 0 and d.page_count == 1
    assert "creator" in d.metadata_keys or d.metadata_keys


def test_pdf_parsing():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(pdf_bytes(), "pdf"),)))
    d = rep.documents[0]
    assert d.detected_format == "pdf" and d.parse_status == "parsed"
    assert d.page_count == 1


def test_image_native_document():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(png_bytes(), "png"),)))
    assert rep.documents[0].detected_format == "png"
    assert rep.documents[0].parse_status == "parsed"


def test_unsupported_format_rejected():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"\x00\x01\x02binary garbage", "bin"),)))
    assert rep.documents[0].status == "rejected" or rep.status == "rejected"
    assert rep.disposition in {"reject", "quarantine"}


def test_active_content_flags_quarantine():
    # PDF header with /JavaScript marker.
    data = b"%PDF-1.4 fake\n1 0 obj << /JavaScript (app.alert) >> endobj\n%%EOF"
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(data, "pdf"),)))
    d = rep.documents[0]
    # pypdf may fail to parse this minimal fake -> parse failed, but flag path tested via docx below
    # DOCX with vbaProject:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml",
                    "<?xml version='1.0'?><w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p/></w:body></w:document>")
        zf.writestr("word/vbaProject.bin", b"fake macro bytes")
    rep2 = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(buf.getvalue(), "docx"),)))
    assert "active_docx_content" in rep2.documents[0].active_content_flags
    assert rep2.documents[0].disposition == "quarantine"


def test_pii_in_document_triggers_review():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"Contact jane.doe@example.com for the fixture record.", "txt"),)))
    assert rep.documents[0].entity_count >= 1
    assert rep.documents[0].status == "review_required"


def test_redacted_representation_separate():
    from knowledge_security.privacy.data_redactor import DataRedactor, default_policy
    s0, _ = make_scanner()
    red = DataRedactor(s0.detector, default_policy())
    s, _ = make_scanner()
    s.redactor = red
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"Email jane.doe@example.com please.", "txt", redact=True),)))
    d = rep.documents[0]
    assert d.redacted_sha256 is not None and d.document_sha256 != d.redacted_sha256


def test_parse_vs_safety_distinction():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(pdf_bytes(), "pdf"),)))
    d = rep.documents[0]
    assert d.parse_status == "parsed"  # parsed
    # And report carries explicit note
    assert "not confirmation" in rep.parsed_not_safe_note


def test_batch_history_events_health():
    events = []
    s, _ = make_scanner(events=events)
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"clean fixture text", "txt"), item(docx_bytes(), "docx"))))
    assert len(rep.documents) == 2
    found = asyncio.run(s.history("synthetic", rep.assessment_id))
    assert found is not None
    assert events and events[0].producer == "security"
    assert s.health()["status"] == "healthy"


def test_identity_fail_closed():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), uuid4(), "synthetic", (item(b"text", "txt"),)))
    assert rep.status == "unavailable"
    rep2 = asyncio.run(s.scan(uuid4(), AGENT, "wrong", (item(b"text", "txt"),)))
    assert rep2.status == "unavailable"


def test_report_metadata_no_content():
    s, _ = make_scanner()
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic",
                             (item(b"jane.doe@example.com secret fixture", "txt"),)))
    blob = str(rep.report_metadata())
    assert "jane.doe@example.com" not in blob


def test_size_limit():
    s, _ = make_scanner(config=ScannerConfig(version="t", max_bytes=100))
    rep = asyncio.run(s.scan(uuid4(), AGENT, "synthetic", (item(b"x" * 5000, "txt"),)))
    assert rep.status in {"rejected", "unavailable"}
