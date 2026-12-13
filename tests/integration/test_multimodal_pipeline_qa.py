"""Phase 4 multimodal integration QA: compose text/image/document
validators with the privacy detector and redactor into end-to-end
pipelines. Verifies cross-component consistency — hash chains,
privacy classification, quarantine dispositions and fail-closed
behavior when components are missing.
"""
from __future__ import annotations

import asyncio
import io
import zipfile
from hashlib import sha256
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
from knowledge_security.multimodal.image_validator import (
    ValidatorConfig as ImageConfig,
)
from knowledge_security.multimodal.text_validator import (
    TextItem,
    TextValidationRequest,
    TextValidator,
)
from knowledge_security.multimodal.text_validator import (
    ValidatorConfig as TextConfig,
)
from knowledge_security.multimodal.text_validator import (
    ValidatorPorts as TextPorts,
)
from knowledge_security.privacy.data_redactor import (
    DataRedactor,
    default_policy,
)
from knowledge_security.privacy.pii_detector import PiiDetector

pytestmark = [pytest.mark.integration]

ORG_A = UUID(int=21)
AGENT_A = UUID(int=22)
ORG_B = UUID(int=31)
AGENT_B = UUID(int=32)


def _run(coro):
    return asyncio.run(coro)


def ports_for(org=ORG_A, agent=AGENT_A, cred="synthetic", events=None,
              allow=True):
    captured = events if events is not None else []

    async def identify(c):
        if c != cred:
            raise PermissionError("bad")
        if cred == "synthetic-b":
            return Identity(organization_id=ORG_B, agent_ref=AGENT_B)
        return Identity(organization_id=org, agent_ref=agent)

    async def authorize(i, a, r):
        return Check(permitted=allow)

    async def publish(e):
        captured.append(e)

    return identify, authorize, publish, captured


def make_text_validator(cred="synthetic", events=None, classify="benign"):
    identify, authorize, publish, captured = ports_for(events=events)

    async def benign(text, language):
        return ("BENIGN", 0.9, "model")

    async def privacy(identity, texts):
        return Check(permitted=True)

    cls = benign if classify == "benign" else classify
    return TextValidator(
        ports=TextPorts(identify=identify, authorize=authorize,
                        classify=cls, privacy=privacy, publish=publish),
        detector=PiiDetector(),
        config=TextConfig(version="qa-text-v1")), captured


def make_image_validator(cred="synthetic", events=None):
    identify, authorize, publish, captured = ports_for(events=events)
    return ImageValidator(
        ports=ImagePorts(identify=identify, authorize=authorize,
                         publish=publish),
        config=ImageConfig(version="qa-img-v1")), captured


def make_scanner(cred="synthetic", events=None, redact=False, detector=None):
    identify, authorize, publish, captured = ports_for(events=events)
    iv = ImageValidator(
        ports=ImagePorts(identify=identify, authorize=authorize,
                         publish=publish))
    redactor = DataRedactor(detector or PiiDetector(), default_policy()) \
        if redact else None
    return DocumentScanner(
        ScannerPorts(identify=identify, authorize=authorize, publish=publish),
        image_validator=iv, detector=detector or PiiDetector(),
        redactor=redactor,
        config=ScannerConfig(version="qa-scan-v1")), captured


def png_bytes(size=(64, 64)):
    buf = io.BytesIO()
    Image.new("RGB", size, (50, 100, 200)).save(buf, "PNG")
    return buf.getvalue()


def docx_bytes(text="Fixture body"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml",
                    "<?xml version='1.0'?><w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
                    "<w:body><w:p><w:r><w:t>" + text + "</w:t></w:r></w:p></w:body></w:document>")
        zf.writestr("word/media/image1.png", png_bytes())
    return buf.getvalue()


class TestTextPipeline:
    def test_clean_text_end_to_end(self):
        v, _events = make_text_validator()
        req = TextValidationRequest(
            request_id=uuid4(), agent_ref=AGENT_A, purpose="qa",
            items=(TextItem(item_ref=uuid4(),
                            text="The quarterly planning fixture is ready."),))
        rep = _run(v.assess(req, "synthetic"))
        assert rep.status == "accepted"
        item = rep.items[0]
        assert item.threat_origin == "model"
        assert item.source_sha256 == sha256(
            b"The quarterly planning fixture is ready.").hexdigest()

    def test_pii_text_flagged(self):
        v, _ = make_text_validator()
        req = TextValidationRequest(
            request_id=uuid4(), agent_ref=AGENT_A, purpose="qa",
            items=(TextItem(item_ref=uuid4(),
                            text="Email jane.doe@example.com for details."),))
        rep = _run(v.assess(req, "synthetic"))
        assert rep.items[0].sensitive_flag is True
        assert rep.items[0].entity_count >= 1
        assert rep.status in {"review_required", "accepted"}

    def test_text_report_metadata_value_free(self):
        v, _ = make_text_validator()
        secret = "jane.doe@example.com"
        req = TextValidationRequest(
            request_id=uuid4(), agent_ref=AGENT_A, purpose="qa",
            items=(TextItem(item_ref=uuid4(), text=f"Reach {secret} now."),))
        rep = _run(v.assess(req, "synthetic"))
        assert secret not in str(rep.report_metadata())


class TestDocumentPipeline:
    def test_docx_with_embedded_image_end_to_end(self):
        s, _events = make_scanner()
        rep = _run(s.scan(uuid4(), AGENT_A, "synthetic",
                          (DocumentItem(item_ref=uuid4(),
                                        data=docx_bytes(),
                                        declared_format="docx"),)))
        d = rep.documents[0]
        assert d.detected_format == "docx"
        assert d.parse_status == "parsed"
        assert len(d.images) == 1
        assert d.images[0].status == "accepted"
        # Hash chain: document digest is over raw bytes; text hash over text.
        assert d.text_sha256 is not None
        assert d.text_sha256 != d.document_sha256

    def test_pii_document_quarantined_or_reviewed(self):
        s, _ = make_scanner()
        rep = _run(s.scan(
            uuid4(), AGENT_A, "synthetic",
            (DocumentItem(item_ref=uuid4(),
                          data=b"Contact jane.doe@example.com for fixture.",
                          declared_format="txt"),)))
        d = rep.documents[0]
        assert d.entity_count >= 1
        assert d.status in {"review_required", "quarantined"}
        assert d.privacy_classification in {"CONFIDENTIAL", "RESTRICTED"}

    def test_redaction_chain_preserves_original(self):
        s, _ = make_scanner(redact=True)
        raw = b"Email jane.doe@example.com for fixture."
        rep = _run(s.scan(uuid4(), AGENT_A, "synthetic",
                          (DocumentItem(item_ref=uuid4(), data=raw,
                                        declared_format="txt", redact=True),)))
        d = rep.documents[0]
        assert d.document_sha256 == sha256(raw).hexdigest()
        assert d.redacted_sha256 is not None
        assert d.redacted_sha256 != d.document_sha256

    def test_image_document_pipeline(self):
        s, _ = make_scanner()
        rep = _run(s.scan(uuid4(), AGENT_A, "synthetic",
                          (DocumentItem(item_ref=uuid4(), data=png_bytes(),
                                        declared_format="png"),)))
        d = rep.documents[0]
        assert d.detected_format == "png" and d.page_count == 1


class TestCrossOrgIsolation:
    def test_history_scoped_to_organization(self):
        s, _ = make_scanner()
        rep_a = _run(s.scan(uuid4(), AGENT_A, "synthetic",
                            (DocumentItem(item_ref=uuid4(),
                                          data=b"org A fixture", declared_format="txt"),)))
        # Org B credential cannot read org A's assessment.
        fetched = _run(s.history("synthetic-b", rep_a.assessment_id))
        assert fetched is None

    def test_events_carry_org_and_no_content(self):
        s, events = make_scanner()
        secret = "jane.doe@example.com"
        _run(s.scan(uuid4(), AGENT_A, "synthetic",
                    (DocumentItem(item_ref=uuid4(),
                                  data=f"Mail {secret} now.".encode(),
                                  declared_format="txt"),)))
        assert events
        for ev in events:
            assert ev.organization_id == ORG_A
            assert secret not in str(ev)


class TestFailClosedComposition:
    def test_missing_image_validator_blocks_image_docs(self):
        identify, authorize, publish, _ = ports_for()
        s = DocumentScanner(
            ScannerPorts(identify=identify, authorize=authorize,
                         publish=publish),
            image_validator=None,
            config=ScannerConfig(version="qa-noscan"))
        rep = _run(s.scan(uuid4(), AGENT_A, "synthetic",
                          (DocumentItem(item_ref=uuid4(), data=png_bytes(),
                                        declared_format="png"),)))
        d = rep.documents[0]
        assert d.status in {"unavailable", "quarantined", "rejected"}

    def test_text_validator_no_classifier_unavailable(self):
        v, _ = make_text_validator(classify=None)
        req = TextValidationRequest(
            request_id=uuid4(), agent_ref=AGENT_A, purpose="qa",
            items=(TextItem(item_ref=uuid4(), text="clean fixture"),))
        rep = _run(v.assess(req, "synthetic"))
        assert rep.items[0].threat_origin == "unavailable"
        assert rep.items[0].status == "unavailable"
