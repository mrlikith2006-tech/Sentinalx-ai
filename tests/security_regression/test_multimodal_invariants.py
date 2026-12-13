"""Phase 4 multimodal security-regression invariants.

Each test pins a release-blocking invariant against the real
implementations. Failures here are defects in knowledge_security/
multimodal/, not test bugs — report to Qwen.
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
    ScannerPorts,
)
from knowledge_security.multimodal.image_validator import (
    ImagePorts,
    ImageValidator,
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
from knowledge_security.privacy.pii_detector import PiiDetector

pytestmark = [pytest.mark.security_regression]

ORG = UUID(int=41)
AGENT = UUID(int=42)


def _run(coro):
    return asyncio.run(coro)


def ports(events=None, allow=True):
    captured = events if events is not None else []

    async def identify(c):
        if c != "ok":
            raise PermissionError("bad")
        return Identity(organization_id=ORG, agent_ref=AGENT)

    async def authorize(i, a, r):
        return Check(permitted=allow)

    async def publish(e):
        captured.append(e)

    return identify, authorize, publish, captured


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (1, 2, 3)).save(buf, "PNG")
    return buf.getvalue()


def docx_with_macro_stub():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml",
                    "<?xml version='1.0'?><w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
                    "<w:body><w:p><w:r><w:t>fixture</w:t></w:r></w:p></w:body></w:document>")
        zf.writestr("word/vbaProject.bin", b"synthetic-stub-never-executed")
    return buf.getvalue()


class TestMultimodalInvariants:
    def test_unsupported_formats_never_accepted(self):
        """INV-MM-1: unsupported/corrupt inputs produce explicit reject or
        unavailable states — never silent acceptance."""
        identify, authorize, publish, _ = ports()
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv)
        for bad in (b"\x00\x01garbage", b"GIF89a" + b"\x00" * 100):
            rep = _run(s.scan(uuid4(), AGENT, "ok",
                              (DocumentItem(item_ref=uuid4(), data=bad,
                                            declared_format="bin"),)))
            assert rep.documents[0].status in {
                "rejected", "unavailable"}, rep.documents[0].status
            assert rep.documents[0].status != "accepted"

    def test_parsing_success_is_not_safety(self):
        """INV-MM-2: parse_status='parsed' does not imply disposition='accept';
        reports carry the explicit disclaimer."""
        identify, authorize, publish, _ = ports()
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv, detector=PiiDetector())
        rep = _run(s.scan(uuid4(), AGENT, "ok",
                          (DocumentItem(item_ref=uuid4(),
                                        data=b"Mail jane.doe@example.com.",
                                        declared_format="txt"),)))
        d = rep.documents[0]
        assert d.parse_status == "parsed"
        assert d.status != "accepted" or d.entity_count == 0
        assert "not confirmation" in rep.parsed_not_safe_note

    def test_active_content_flagged_never_executed(self):
        """INV-MM-3: embedded script/macro references produce quarantine/
        review dispositions; the scanner has no execution path."""
        identify, authorize, publish, _ = ports()
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv)
        rep = _run(s.scan(uuid4(), AGENT, "ok",
                          (DocumentItem(item_ref=uuid4(),
                                        data=docx_with_macro_stub(),
                                        declared_format="docx"),)))
        d = rep.documents[0]
        assert "active_docx_content" in d.active_content_flags
        assert d.disposition in {"quarantine", "human_review", "reject"}
        assert d.status != "accepted"

    def test_reports_and_events_carry_no_raw_content(self):
        """INV-MM-4: reports/events expose hashes, counts and codes only."""
        events = []
        identify, authorize, publish, captured = ports(events=events)
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv, detector=PiiDetector())
        secret = "jane.doe@example.com"
        rep = _run(s.scan(uuid4(), AGENT, "ok",
                          (DocumentItem(item_ref=uuid4(),
                                        data=f"Contact {secret} please.".encode(),
                                        declared_format="txt"),)))
        assert secret not in str(rep.report_metadata())
        assert secret not in rep.summary
        for ev in captured:
            assert secret not in str(ev)

    def test_unavailable_dependencies_fail_closed(self):
        """INV-MM-5: missing classifier, image validator or broken ports
        produce unavailable/quarantine — never silent acceptance."""
        identify, authorize, publish, _ = ports()
        # Text validator without classifier port.
        async def benign(text, language):
            return ("BENIGN", 0.9, "model")

        tv = TextValidator(
            ports=TextPorts(identify=identify, authorize=authorize,
                            classify=None, privacy=None, publish=publish),
            detector=PiiDetector(), config=TextConfig(version="qa"))
        req = TextValidationRequest(
            request_id=uuid4(), agent_ref=AGENT, purpose="qa",
            items=(TextItem(item_ref=uuid4(), text="clean fixture"),))
        trep = _run(tv.assess(req, "ok"))
        assert trep.items[0].status == "unavailable"
        # Scanner without image validator: image docs cannot be accepted.
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=None)
        drep = _run(s.scan(uuid4(), AGENT, "ok",
                           (DocumentItem(item_ref=uuid4(), data=png_bytes(),
                                         declared_format="png"),)))
        assert drep.documents[0].status != "accepted"

    def test_cross_org_history_isolation(self):
        """INV-MM-6: assessment history is keyed by organization; other
        tenants cannot retrieve it."""
        identify, authorize, publish, _ = ports()
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv)
        rep = _run(s.scan(uuid4(), AGENT, "ok",
                          (DocumentItem(item_ref=uuid4(),
                                        data=b"org fixture", declared_format="txt"),)))

        async def other_org(c):
            return Identity(organization_id=UUID(int=99), agent_ref=AGENT)

        s.ports = ScannerPorts(identify=other_org, authorize=authorize,
                               publish=publish)
        fetched = _run(s.history("ok", rep.assessment_id))
        assert fetched is None

    def test_authorization_denial_blocks_all_items(self):
        """INV-MM-7: a denied authorization yields no per-item assessments."""
        identify, authorize, publish, _ = ports(allow=False)
        iv = ImageValidator(ImagePorts(identify=identify, authorize=authorize,
                                       publish=publish))
        s = DocumentScanner(ScannerPorts(identify=identify,
                                         authorize=authorize, publish=publish),
                            image_validator=iv)
        rep = _run(s.scan(uuid4(), AGENT, "ok",
                          (DocumentItem(item_ref=uuid4(),
                                        data=b"clean", declared_format="txt"),)))
        assert rep.documents == ()
        assert rep.status == "unavailable"
