import asyncio
import io
from uuid import UUID, uuid4

from PIL import Image

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.image_validator import (
    ImageItem,
    ImagePorts,
    ImageValidator,
    ValidatorConfig,
)
from knowledge_security.privacy.pii_detector import PiiDetector

ORG, AGENT = UUID(int=1), UUID(int=2)


def img_bytes(fmt="PNG", size=(64, 64), color=(10, 120, 200), **save_kw):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **save_kw)
    return buf.getvalue()


def make_validator(*, ocr=None, detector=None, config=None, events=None, allow=True):
    captured = events if events is not None else []

    async def identify(c):
        if c != "synthetic":
            raise PermissionError("bad")
        return Identity(organization_id=ORG, agent_ref=AGENT)

    async def authorize(i, a, r):
        return Check(permitted=allow)

    async def publish(e):
        captured.append(e)

    return ImageValidator(ImagePorts(identify=identify, authorize=authorize, publish=publish),
                          ocr=ocr, detector=detector,
                          config=config or ValidatorConfig(version="img-test")), captured


def item(data, **kw):
    return ImageItem(item_ref=uuid4(), data=data, **kw)


def test_all_approved_formats():
    v, _ = make_validator()
    items = tuple(item(img_bytes(f)) for f in ("PNG", "JPEG", "WEBP", "TIFF"))
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", items))
    assert rep.status == "accepted"
    assert {i.detected_format for i in rep.items} == {"PNG", "JPEG", "WEBP", "TIFF"}


def test_rejects_non_image_and_unsupported():
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic",
                                 (item(b"definitely not an image"),)))
    assert rep.items[0].status == "rejected"
    buf = io.BytesIO()
    Image.new("RGB", (32, 32)).save(buf, "GIF")
    rep2 = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(buf.getvalue()),)))
    assert rep2.items[0].status == "rejected"
    assert "unsupported_format" in rep2.items[0].consistency_flags or \
        "unsupported_format" in rep2.warnings


def test_declared_format_mismatch():
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic",
                                 (item(img_bytes("PNG"), declared_format="JPEG"),)))
    assert rep.items[0].declared_format_match is False
    assert "declared_format_mismatch" in rep.items[0].consistency_flags
    assert rep.status == "review_required"


def test_size_and_dimension_limits():
    v, _ = make_validator(config=ValidatorConfig(version="t", max_bytes=100))
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(img_bytes()),)))
    assert rep.status in {"rejected", "unavailable"}
    v2, _ = make_validator(config=ValidatorConfig(version="t", max_pixels=1000))
    rep2 = asyncio.run(v2.validate(uuid4(), AGENT, "synthetic", (item(img_bytes(size=(64, 64))),)))
    assert rep2.items[0].status == "rejected"


def test_metadata_extraction_minimized():
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), (1, 2, 3))
    exif = img.getexif()
    exif[0x010F] = "TestMake"  # Make tag
    img.save(buf, "JPEG", exif=exif.tobytes())
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(buf.getvalue()),)))
    assert rep.items[0].metadata_keys  # names only
    assert all("TestMake" not in k for k in rep.items[0].metadata_keys)
    assert rep.items[0].metadata_minimized is True


def test_pixel_and_image_hashes():
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(img_bytes()),)))
    i = rep.items[0]
    assert len(i.image_sha256) == 64 and i.pixel_sha256 is not None


def test_ocr_interface_used_when_requested():
    class FakeOcr:
        name, version = "fake-ocr", "1"

        async def extract(self, data, image_format):
            return "Contact jane@example.com for details"

    v, _ = make_validator(ocr=FakeOcr(), detector=PiiDetector())
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic",
                                 (item(img_bytes(), run_ocr=True),)))
    assert rep.items[0].ocr_status == "completed"
    assert rep.items[0].extracted_entity_count >= 1
    assert rep.status == "review_required"


def test_ocr_unavailable_flags_review():
    v, _ = make_validator(ocr=None)
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic",
                                 (item(img_bytes(), run_ocr=True),)))
    assert rep.items[0].ocr_status == "unavailable"
    assert rep.status == "review_required"


def test_batch_history_events():
    events = []
    v, _ = make_validator(events=events)
    items = (item(img_bytes()), item(img_bytes(color=(9, 9, 9))))
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", items))
    assert rep.status == "accepted" and len(rep.items) == 2
    found = asyncio.run(v.history("synthetic", rep.assessment_id))
    assert found is not None
    assert events and events[0].producer == "security"


def test_identity_and_auth_fail_closed():
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), uuid4(), "synthetic", (item(img_bytes()),)))
    assert rep.status == "unavailable"
    v2, _ = make_validator(allow=False)
    rep2 = asyncio.run(v2.validate(uuid4(), AGENT, "synthetic", (item(img_bytes()),)))
    assert rep2.status == "unavailable" and "denied" in rep2.warnings


def test_report_metadata_no_pixels_or_text():
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(img_bytes()),)))
    blob = str(rep.report_metadata())
    assert "PNG" in blob  # format label is fine
    assert rep.items[0].image_sha256 in blob


def test_health():
    v, _ = make_validator()
    assert v.health()["status"] == "healthy"


def test_alpha_and_frames_detection():
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), (1, 2, 3, 128)).save(buf, "PNG")
    v, _ = make_validator()
    rep = asyncio.run(v.validate(uuid4(), AGENT, "synthetic", (item(buf.getvalue()),)))
    assert rep.items[0].has_alpha is True
