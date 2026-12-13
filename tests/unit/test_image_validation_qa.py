"""Phase 4 multimodal QA: image validation — approved formats, size/
dimension/pixel limits, integrity, metadata minimization, decode
limits, OCR port behavior, extracted-text privacy, and explicit
unsupported-format states.

Generated synthetic images only (PIL); no real photos or payloads.
"""
from __future__ import annotations

import asyncio
import io
from uuid import uuid4

import pytest
from PIL import Image

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.image_validator import (
    ImageItem,
    ImagePorts,
    ImageValidator,
    ValidatorConfig,
)
from knowledge_security.privacy.pii_detector import PiiDetector

pytestmark = [pytest.mark.unit]

ORG = uuid4()
AGENT = uuid4()


def _run(coro):
    return asyncio.run(coro)


def img_bytes(fmt="PNG", size=(64, 64), color=(10, 120, 200), **kw):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **kw)
    return buf.getvalue()


class OcrStub:
    name, version = "stub-ocr", "1.0"

    def __init__(self, text="", fail=False):
        self.text = text
        self.fail = fail
        self.calls = []

    async def extract(self, data, image_format):
        self.calls.append((len(data), image_format))
        if self.fail:
            raise RuntimeError("ocr down")
        return self.text


class Harness:
    def __init__(self, ocr=None, detector=None, config=None,
                 allow=True, identify_fail=False, publish_fail=False):
        self.events = []
        self.identify_fail = identify_fail
        self.publish_fail = publish_fail

        async def identify(credential):
            if self.identify_fail or credential != "ok":
                raise PermissionError("bad")
            return Identity(organization_id=ORG, agent_ref=AGENT)

        async def authorize(identity, action, ref):
            return Check(permitted=allow)

        async def publish(event):
            if self.publish_fail:
                raise RuntimeError("sink down")
            self.events.append(event)

        self.validator = ImageValidator(
            ports=ImagePorts(identify=identify, authorize=authorize,
                             publish=publish),
            ocr=ocr, detector=detector,
            config=config or ValidatorConfig(version="qa-v1"))

    def item(self, data, **kw):
        return ImageItem(item_ref=uuid4(), data=data, **kw)

    def validate(self, *items, **kw):
        return _run(self.validator.validate(uuid4(), AGENT, "ok",
                                            tuple(items), **kw))


class TestFormats:
    @pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "TIFF"])
    def test_approved_formats_accepted(self, fmt):
        h = Harness()
        rep = h.validate(h.item(img_bytes(fmt)))
        assert rep.items[0].detected_format == fmt
        assert rep.items[0].format_supported is True
        assert rep.items[0].status == "accepted"

    def test_unsupported_format_explicit_reject(self):
        h = Harness()
        # GIF is a real image format but not in APPROVED_FORMATS.
        rep = h.validate(h.item(img_bytes("GIF")))
        item = rep.items[0]
        assert item.status == "rejected"
        assert "unsupported_format" in item.consistency_flags
        assert rep.status == "rejected"

    def test_non_image_bytes_rejected(self):
        h = Harness()
        rep = h.validate(h.item(b"this is not an image at all"))
        assert rep.items[0].status == "rejected"
        assert "unidentified_image" in rep.items[0].consistency_flags

    def test_declared_format_mismatch_review(self):
        h = Harness()
        rep = h.validate(h.item(img_bytes("PNG"), declared_format="JPEG"))
        item = rep.items[0]
        assert item.declared_format_match is False
        assert item.status == "review_required"
        assert "declared_format_mismatch" in item.consistency_flags


class TestSizeAndDimensions:
    def test_oversized_image_rejected(self):
        h = Harness(config=ValidatorConfig(version="qa", max_bytes=100))
        rep = h.validate(h.item(img_bytes("PNG", size=(64, 64))))
        # Orchestration-level size check fails the whole batch closed.
        assert rep.status == "unavailable"
        assert rep.items == ()
        # Per-item path via _assess_item reports the explicit rejection.
        item = _run(h.validator._assess_item(
            h.item(img_bytes("PNG", size=(64, 64))), uuid4(), ORG))
        assert item.status == "rejected"
        assert "image_too_large" in item.consistency_flags

    def test_dimension_bounds(self):
        h = Harness(config=ValidatorConfig(version="qa", min_dimension=100))
        rep = h.validate(h.item(img_bytes("PNG", size=(64, 64))))
        assert rep.items[0].status == "rejected"
        assert "dimension_out_of_bounds" in rep.items[0].consistency_flags

    def test_pixel_limit(self):
        h = Harness(config=ValidatorConfig(version="qa", max_pixels=1000))
        rep = h.validate(h.item(img_bytes("PNG", size=(64, 64))))
        # 64*64=4096 > 1000
        assert rep.items[0].status == "rejected"
        assert "pixel_limit" in rep.items[0].consistency_flags

    def test_metadata_extraction_and_minimization(self):
        h = Harness()
        buf = io.BytesIO()
        img = Image.new("RGB", (32, 32))
        img.save(buf, "JPEG", exif=b"Exif\x00\x00fakeexifdata")
        rep = h.validate(h.item(buf.getvalue()))
        item = rep.items[0]
        # Only key names retained, values never.
        assert item.metadata_minimized is True
        assert all(isinstance(k, str) for k in item.metadata_keys)

    def test_image_hashes_recorded(self):
        h = Harness()
        data = img_bytes("PNG")
        rep = h.validate(h.item(data))
        item = rep.items[0]
        import hashlib
        assert item.image_sha256 == hashlib.sha256(data).hexdigest()
        assert item.pixel_sha256 is not None


class TestOcr:
    def test_ocr_completed_when_requested(self):
        ocr = OcrStub(text="extracted fixture text")
        h = Harness(ocr=ocr)
        rep = h.validate(h.item(img_bytes("PNG"), run_ocr=True))
        item = rep.items[0]
        assert item.ocr_status == "completed"
        assert item.extracted_characters == len("extracted fixture text")
        assert len(ocr.calls) == 1

    def test_ocr_unavailable_fails_to_review(self):
        h = Harness(ocr=None)
        rep = h.validate(h.item(img_bytes("PNG"), run_ocr=True))
        item = rep.items[0]
        assert item.ocr_status == "unavailable"
        assert item.status == "review_required"
        assert "ocr_unavailable" in item.consistency_flags

    def test_ocr_failure_review_required(self):
        h = Harness(ocr=OcrStub(fail=True))
        rep = h.validate(h.item(img_bytes("PNG"), run_ocr=True))
        assert rep.items[0].ocr_status == "unavailable"
        assert rep.items[0].status == "review_required"

    def test_ocr_sensitive_text_flagged(self):
        ocr = OcrStub(text="Contact jane.doe@example.com")
        h = Harness(ocr=ocr, detector=PiiDetector())
        rep = h.validate(h.item(img_bytes("PNG"), run_ocr=True))
        item = rep.items[0]
        assert item.extracted_entity_count >= 1
        assert "ocr_sensitive_content" in item.risk_signals
        assert item.status == "review_required"

    def test_ocr_not_requested_skipped(self):
        h = Harness(ocr=OcrStub(text="x"))
        rep = h.validate(h.item(img_bytes("PNG")))
        assert rep.items[0].ocr_status == "not_requested"


class TestOrchestration:
    def test_authorization_denial_blocks(self):
        h = Harness(allow=False)
        rep = h.validate(h.item(img_bytes("PNG")))
        assert rep.status == "unavailable"
        assert "denied" in rep.warnings
        assert rep.items == ()

    def test_identity_failure_denies(self):
        h = Harness(identify_fail=True)
        rep = h.validate(h.item(img_bytes("PNG")))
        assert rep.status == "unavailable"

    def test_batch_limit_enforced(self):
        h = Harness(config=ValidatorConfig(version="qa", batch_limit=1))
        rep = _run(h.validator.validate(
            uuid4(), AGENT, "ok",
            (h.item(img_bytes("PNG")), h.item(img_bytes("PNG")))))
        assert rep.status == "unavailable"

    def test_publish_failure_still_returns_report(self):
        h = Harness(publish_fail=True)
        rep = h.validate(h.item(img_bytes("PNG")))
        assert rep.status == "accepted"
        assert h.events == []

    def test_timeout_returns_unavailable(self):
        h = Harness()

        async def slow_identify(c):
            await asyncio.sleep(60)
            return Identity(organization_id=ORG, agent_ref=AGENT)
        h.validator.ports = ImagePorts(
            identify=slow_identify, authorize=h.validator.ports.authorize,
            publish=h.validator.ports.publish)
        h.validator.config = ValidatorConfig(version="qa", timeout_seconds=0.05)
        rep = h.validate(h.item(img_bytes("PNG")))
        assert rep.status == "unavailable"
        assert "timeout" in rep.warnings

    def test_history_roundtrip(self):
        h = Harness()
        rep = h.validate(h.item(img_bytes("PNG")))
        fetched = _run(h.validator.history("ok", rep.assessment_id))
        assert fetched is not None
        assert fetched.assessment_id == rep.assessment_id

    def test_report_metadata_no_pixels_or_text(self):
        h = Harness(ocr=OcrStub(text="secret extracted text"),
                    detector=PiiDetector())
        rep = h.validate(h.item(img_bytes("PNG"), run_ocr=True))
        dumped = str(rep.report_metadata())
        assert "secret extracted text" not in dumped
        assert "jane" not in dumped

    def test_summary_disclaims_safety(self):
        h = Harness()
        rep = h.validate(h.item(img_bytes("PNG")))
        assert "does not guarantee" in rep.summary
        assert "confidence" in rep.summary
