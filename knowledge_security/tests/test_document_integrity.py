import asyncio
import io
import zipfile
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from reportlab.pdfgen import canvas

from backend.contracts.gateway import Check, Identity
from knowledge_security.rag_security.document_validator import (
    ParserLimits,
    validate_document,
)
from knowledge_security.rag_security.integrity_checker import (
    DocumentIntegrityService,
    IntegrityError,
    Registration,
)
from knowledge_security.rag_security.integrity_checker import (
    DocumentState as State,
)


def docx(extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types><Override ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Synthetic guide</w:t></w:r></w:p></w:body></w:document>')
        if extra:
            archive.writestr(*extra)
    return stream.getvalue()


def pdf():
    stream = io.BytesIO()
    writer = canvas.Canvas(stream)
    writer.drawString(20, 700, "Synthetic guide")
    writer.save()
    return stream.getvalue()


@pytest.mark.parametrize("name,data", [
    ("guide.txt", b"Synthetic guide"), ("guide.md", b"# Synthetic guide"),
    ("guide.json", b'{"guide": "synthetic"}'), ("guide.csv", b"name,value\nsynthetic,1"),
    ("guide.html", b"<p>Synthetic guide</p><script>do_not_execute()</script>"),
    ("guide.docx", docx()), ("guide.pdf", pdf()),
])
def test_approved_formats(name, data):
    report, text = validate_document(name, data)
    assert report.valid, report
    assert report.raw_sha256 == sha256(data).hexdigest()
    assert report.fingerprint == sha256(text.encode()).hexdigest()
    assert "do_not_execute" not in text
    assert "Synthetic guide" not in report.model_dump_json()


@pytest.mark.parametrize("name,data", [
    ("x.exe", b"synthetic"), ("x.txt", b""), ("x.txt", b"\x00"), ("x.txt", b"\xff"),
    ("x.txt", b"%PDF-1.7"), ("x.pdf", b"plain text"), ("x.docx", b"not zip"),
    ("x.json", b'{"a":1,"a":2}'), ("x.json", b'{"a":NaN}'), ("x.json", b"1"),
    ("x.csv", b"a,b\n1"), ("x.html", b"plain text"),
    ("x.docx", docx(("word/vbaProject.bin", "synthetic"))),
    ("x.docx", docx(("word/_rels/document.xml.rels", '<Relationships><Relationship TargetMode="External" Target="https://invalid.example"/></Relationships>'))),
    ("x.docx", docx(("evil.xml", '<!DOCTYPE x [<!ENTITY e "synthetic">]><x>&e;</x>'))),
    ("x.docx", docx(("../outside", "synthetic"))),
])
def test_reject_malformed_or_disallowed(name, data):
    report, text = validate_document(name, data)
    assert not report.valid and text is None


@pytest.mark.parametrize("limits,name,data", [
    (ParserLimits(max_bytes=2), "x.txt", b"synthetic"),
    (ParserLimits(max_characters=2), "x.txt", b"synthetic"),
    (ParserLimits(max_entries=1), "x.docx", docx()),
    (ParserLimits(max_expanded_bytes=10), "x.docx", docx()),
    (ParserLimits(timeout_seconds=0.000001), "x.txt", b"synthetic"),
    (ParserLimits(memory_bytes=32_000_000), "x.docx", docx()),
])
def test_resource_limits(limits, name, data):
    report, text = validate_document(name, data, limits)
    assert not report.valid and text is None


def test_normalization_and_hash_distinction():
    a, text_a = validate_document("x.txt", "Cafe\u0301\r\n".encode())
    b, text_b = validate_document("x.txt", "Café\n".encode())
    assert a.valid and b.valid and text_a == text_b
    assert a.fingerprint == b.fingerprint and a.raw_sha256 != b.raw_sha256


def test_pdf_encryption_and_page_limits():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    stream = io.BytesIO()
    writer.write(stream)
    assert not validate_document("x.pdf", stream.getvalue(), ParserLimits(max_pages=1))[0].valid
    writer.encrypt("synthetic")
    stream = io.BytesIO()
    writer.write(stream)
    assert not validate_document("x.pdf", stream.getvalue())[0].valid


class Harness:
    def __init__(self):
        self.org, self.ref = uuid4(), uuid4()
        self.owner = Identity(organization_id=self.org, agent_ref=uuid4())
        self.reviewer = Identity(organization_id=self.org, agent_ref=uuid4())
        self.outsider = Identity(organization_id=uuid4(), agent_ref=uuid4())
        self.now = datetime.now(UTC)
        self.events = []
        self.deny = False
        self.fail_publish = False
        async def identify(credential):
            return {"owner": self.owner, "human": self.reviewer, "other": self.outsider}[credential]
        async def human(credential):
            if credential not in {"human", "owner"}:
                raise ValueError("not human")
            return await identify(credential)
        async def authorize(*args):
            return Check(permitted=not self.deny)
        async def publish(event):
            if self.fail_publish:
                raise RuntimeError("sink failed")
            self.events.append(event)
        self.service = DocumentIntegrityService(identify=identify, authorize=authorize, verify_human=human, publish=publish, clock=lambda: self.now)
        self.registration = Registration(source_ref=uuid4(), document_ref=self.ref, filename="synthetic.txt", provenance_ref=uuid4(), expires_at=self.now + timedelta(days=1))

    async def ready(self):
        await self.service.register("owner", self.registration, b"Synthetic guide", uuid4())
        return await self.service.validate("owner", self.ref, b"Synthetic guide", uuid4())


def test_lifecycle_approval_versions_and_revocation():
    async def run():
        h = Harness()
        pending = await h.ready()
        assert pending.state == State.PENDING_VALIDATION and pending.report.valid
        with pytest.raises(IntegrityError, match="self_review"):
            await h.service.review("owner", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())
        verified = await h.service.review("human", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())
        assert verified.state == State.VERIFIED and verified.reviewer_ref == h.reviewer.agent_ref
        assert (await h.service.assess("owner", h.ref, b"Synthetic guide", uuid4())).state == State.VERIFIED
        changed = await h.service.assess("owner", h.ref, b"changed", uuid4())
        assert changed.state == State.QUARANTINED
        next_version = await h.service.register("owner", h.registration, b"new version", uuid4())
        assert next_version.version == 2 and next_version.changed and next_version.previous_sha256 == verified.raw_sha256
        assert next_version.reviewer_ref is None
        revoked = await h.service.restrict("owner", h.ref, uuid4(), state=State.REVOKED)
        assert revoked.state == State.REVOKED
        with pytest.raises(IntegrityError, match="invalid_transition"):
            await h.service.validate("owner", h.ref, b"new version", uuid4())
        assert len(await h.service.history("owner", h.ref, uuid4())) == 2
        assert all("Synthetic guide" not in event.model_dump_json() for event in h.events)
    asyncio.run(run())


@pytest.mark.parametrize("case", ["tenant", "denied", "unavailable", "publish", "expiry", "reject", "mismatch", "duplicate", "not_validated"])
def test_lifecycle_negative_cases(case):
    async def run():
        h = Harness()
        await h.ready()
        if case == "tenant":
            with pytest.raises(IntegrityError, match="not_found"):
                await h.service.history("other", h.ref, uuid4())
        elif case == "denied":
            h.deny = True
            with pytest.raises(IntegrityError, match="access_denied"):
                await h.service.review("human", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())
        elif case == "unavailable":
            with pytest.raises(IntegrityError, match="service_unavailable"):
                await h.service.history("unknown", h.ref, uuid4())
        elif case == "publish":
            h.fail_publish = True
            with pytest.raises(IntegrityError, match="service_unavailable"):
                await h.service.review("human", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())
            h.fail_publish = False
            assert (await h.service.history("owner", h.ref, uuid4()))[-1].state == State.PENDING_VALIDATION
        elif case == "expiry":
            h.now += timedelta(days=2)
            assert (await h.service.review("human", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())).state == State.EXPIRED
        elif case == "reject":
            assert (await h.service.review("human", h.ref, uuid4(), approve=False, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())).state == State.REJECTED
        elif case == "duplicate":
            registration = h.registration.model_copy(update={"document_ref": uuid4()})
            record = await h.service.register("owner", registration, b"Synthetic guide", uuid4())
            assert record.duplicate_of == h.ref
        else:
            await h.service.register("owner", h.registration, b"version two", uuid4())
            if case == "mismatch":
                record = await h.service.validate("owner", h.ref, b"tampered", uuid4())
                assert record.state == State.QUARANTINED
            else:
                with pytest.raises(IntegrityError, match="stale_review"):
                    await h.service.review("human", h.ref, uuid4(), approve=True, expected_version=1, expected_sha256=sha256(b"Synthetic guide").hexdigest())
    asyncio.run(run())

