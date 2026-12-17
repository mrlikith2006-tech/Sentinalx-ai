"""Defensive image validation for Phase 4 multimodal ingress.

Validates untrusted images before OCR/embedding/downstream use: format sniffing
from bytes (never trusting extensions), size/dimension limits, decode safety,
metadata extraction with minimization, provenance, consistency, privacy risk,
OCR and extracted-text handoff, review routing, events and batch support.

Hard rules:
- No embedded/untrusted content is executed; Pillow decoding runs under hard
  resource ceilings (compressed bytes, pixels, frames).
- No facial identification, attribute inference or surveillance features.
- OCR is an optional injected port; absent OCR means text-bearing images are
  flagged for review rather than silently passed.
- Reports/events carry hashes, counts, codes and versions — never pixels or
  extracted text.
"""
import asyncio
import io
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID, uuid4

from PIL import Image, UnidentifiedImageError
from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Check, Evidence, Identity
from backend.contracts.security_events import Event, Kind

APPROVED_FORMATS = {"PNG", "JPEG", "WEBP", "TIFF"}

ImageStatus = Literal["accepted", "review_required", "rejected", "unavailable"]
OcrStatus = Literal["skipped", "completed", "unavailable", "not_requested"]


class ImageItem(Evidence):
    item_ref: UUID
    data: bytes = Field(min_length=1)
    declared_format: str | None = Field(default=None, max_length=16)
    source_ref: UUID | None = None
    document_ref: UUID | None = None
    purpose: str = Field(default="inference", max_length=64)
    run_ocr: bool = False


class ImageAssessment(Evidence):
    item_ref: UUID
    status: ImageStatus
    detected_format: str | None
    format_supported: bool
    declared_format_match: bool | None
    width: int | None = Field(default=None, ge=0)
    height: int | None = Field(default=None, ge=0)
    frames: int | None = Field(default=None, ge=0)
    has_alpha: bool | None = None
    metadata_keys: tuple[str, ...]
    metadata_minimized: bool
    ocr_status: OcrStatus
    extracted_characters: int = Field(default=0, ge=0)
    extracted_entity_count: int = Field(default=0, ge=0)
    consistency_flags: tuple[str, ...]
    risk_signals: tuple[str, ...]
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    pixel_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ImageValidationReport(Evidence):
    assessment_id: UUID
    request_id: UUID
    organization_id: UUID
    assessed_at: AwareDatetime
    validator_version: str
    status: ImageStatus
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    items: tuple[ImageAssessment, ...]
    warnings: tuple[str, ...]
    summary: str

    def report_metadata(self) -> dict:
        return {
            "assessment_id": str(self.assessment_id),
            "request_id": str(self.request_id),
            "organization_id": str(self.organization_id),
            "status": self.status, "confidence": self.confidence,
            "validator_version": self.validator_version,
            "item_count": len(self.items), "warnings": list(self.warnings),
            "items": {str(i.item_ref): {"status": i.status, "format": i.detected_format,
                                        "size": [i.width, i.height], "ocr": i.ocr_status,
                                        "sha256": i.image_sha256} for i in self.items},
        }


class ValidatorConfig(Evidence):
    version: str = Field(min_length=1, max_length=64)
    max_bytes: int = Field(default=8 * 1024 * 1024, ge=1, le=64 * 1024 * 1024)
    max_pixels: int = Field(default=40_000_000, ge=1, le=200_000_000)
    max_frames: int = Field(default=1, ge=1, le=16)
    min_dimension: int = Field(default=8, ge=1, le=1024)
    max_dimension: int = Field(default=12000, ge=1, le=100000)
    max_metadata_bytes: int = Field(default=65536, ge=0, le=1048576)
    strip_metadata: bool = True
    ocr_max_characters: int = Field(default=65536, ge=1, le=1048576)
    timeout_seconds: float = Field(default=10.0, gt=0, le=60, allow_inf_nan=False)
    batch_limit: int = Field(default=16, ge=1, le=64)


class OcrPort(Protocol):
    """Injected OCR engine. Receives raw bytes + format; returns text.
    Implementations must be provisioned/licensed by the deployment."""
    name: str
    version: str

    async def extract(self, data: bytes, image_format: str) -> str: ...


@dataclass(frozen=True)
class ImagePorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, str, UUID], Awaitable[Check]]
    publish: Callable[[Event], Awaitable[None]] | None = None


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class ImageValidator:
    def __init__(self, ports: ImagePorts, *, ocr: OcrPort | None = None,
                 detector=None, config: ValidatorConfig | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports = ports
        self.ocr = ocr
        self.detector = detector  # optional PiiDetector for extracted text
        self.config = ValidatorConfig.model_validate(config or ValidatorConfig(version="imgval-v1"))
        self.clock = clock
        self._history: OrderedDict[tuple[UUID, UUID], ImageValidationReport] = OrderedDict()
        self._failures = 0
        self._assessments = 0

    # ---------- decoding (resource-limited, no execution) ----------

    def _open(self, data: bytes):
        """Decode with ceilings; returns (image, metadata_keys, frames, pixel_hash)."""
        cfg = self.config
        if len(data) > cfg.max_bytes:
            raise ValueError("image_too_large")
        try:
            img = Image.open(io.BytesIO(data))
        except UnidentifiedImageError:
            raise ValueError("unidentified_image")
        fmt = (img.format or "").upper()
        if fmt not in APPROVED_FORMATS:
            raise ValueError("unsupported_format")
        frames = getattr(img, "n_frames", 1)
        if frames > cfg.max_frames:
            raise ValueError("too_many_frames")
        width, height = img.size
        if width < cfg.min_dimension or height < cfg.min_dimension \
                or width > cfg.max_dimension or height > cfg.max_dimension:
            raise ValueError("dimension_out_of_bounds")
        if width * height > cfg.max_pixels:
            raise ValueError("pixel_limit")
        # Metadata: key names only, values never retained.
        meta_keys = tuple(sorted(str(k) for k in img.getexif().keys()))
        info_keys = tuple(sorted(img.info.keys()))[:64]
        all_keys = tuple(sorted(set(meta_keys) | set(info_keys)))
        if sum(len(k) for k in all_keys) > cfg.max_metadata_bytes:
            raise ValueError("metadata_limit")
        # Decode a bounded thumbnail to force full parse and compute pixel hash
        # without retaining pixel data.
        thumb = img.copy()
        thumb.thumbnail((256, 256))
        thumb.load()  # full parse under pixel ceiling; pixel data discarded
        pixel_hash = sha256(thumb.tobytes()).hexdigest()
        return img, fmt, frames, all_keys, (width, height), pixel_hash

    # ---------- per-item ----------

    async def _assess_item(self, item: ImageItem, request_id: UUID,
                           org: UUID) -> ImageAssessment:
        cfg = self.config
        flags: list[str] = []
        risks: list[str] = []
        status: ImageStatus = "accepted"
        confidence = 0.9
        detected = declared_match = None
        width = height = frames = None
        has_alpha = None
        meta_keys: tuple[str, ...] = ()
        ocr_status: OcrStatus = "not_requested"
        ocr_chars = ocr_entities = 0
        pixel_hash = None
        try:
            img, fmt, n_frames, meta_keys, (width, height), pixel_hash = self._open(item.data)
            detected = fmt
            declared = (item.declared_format or "").upper() or None
            declared_match = (declared == fmt) if declared else None
            if declared and declared_match is False:
                flags.append("declared_format_mismatch")
                status = "review_required"
                confidence -= 0.2
            has_alpha = img.mode in {"RGBA", "LA", "PA"} or (img.mode == "P" and "transparency" in img.info)
            if meta_keys:
                flags.append("metadata_present")
                risks.append("exif_metadata")
                if not cfg.strip_metadata:
                    confidence -= 0.1
            # Re-open for OCR (verify() may have closed the stream).
            if item.run_ocr:
                if self.ocr is None:
                    ocr_status = "unavailable"
                    status = "review_required"
                    flags.append("ocr_unavailable")
                else:
                    try:
                        text = await self.ocr.extract(item.data, fmt)
                        ocr_status = "completed"
                        ocr_chars = len(text[: cfg.ocr_max_characters])
                        if self.detector is not None and text.strip():
                            det = self.detector.detect(text[:65536], language="en")
                            ocr_entities = det.signals.entity_count
                            if ocr_entities:
                                risks.append("ocr_sensitive_content")
                                status = "review_required"
                    except Exception:
                        ocr_status = "unavailable"
                        status = "review_required"
                        flags.append("ocr_failed")
            elif fmt in {"TIFF"}:
                ocr_status = "skipped"
        except ValueError as exc:
            code = str(exc)
            detected = None
            if code == "unidentified_image":
                status = "rejected"
                flags.append("unidentified_image")
                confidence = 0.95
            elif code == "unsupported_format":
                status = "rejected"
                flags.append("unsupported_format")
                risks.append("unsupported_format")
                confidence = 0.95
            elif code in {"image_too_large", "too_many_frames", "pixel_limit",
                          "dimension_out_of_bounds", "metadata_limit"}:
                status = "rejected"
                flags.append(code)
                risks.append("resource_limit")
                confidence = 0.9
            else:
                status = "review_required"
                flags.append("decode_failed")
                confidence = 0.5
        except Exception:
            status = "unavailable"
            flags.append("validator_error")
            confidence = 0.0
        return ImageAssessment(
            item_ref=item.item_ref, status=status, detected_format=detected,
            format_supported=detected in APPROVED_FORMATS if detected else False,
            declared_format_match=declared_match, width=width, height=height,
            frames=frames, has_alpha=has_alpha, metadata_keys=meta_keys[:32],
            metadata_minimized=cfg.strip_metadata, ocr_status=ocr_status,
            extracted_characters=ocr_chars, extracted_entity_count=ocr_entities,
            consistency_flags=tuple(flags), risk_signals=tuple(risks),
            confidence=max(0.0, min(1.0, confidence)),
            image_sha256=sha256(item.data).hexdigest(), pixel_sha256=pixel_hash)

    # ---------- orchestration ----------

    async def validate(self, request_id: UUID, agent_ref: UUID, credential: str,
                       items: tuple[ImageItem, ...]) -> ImageValidationReport:
        config = self.config
        assessment_id = uuid4()
        identity = None
        results: list[ImageAssessment] = []
        warnings: list[str] = []
        try:
            async with asyncio.timeout(config.timeout_seconds):
                identity = Identity.model_validate(await self.ports.identify(credential))
                if identity.agent_ref != agent_ref:
                    raise PermissionError("imageval_identity_mismatch")
                if len(items) > config.batch_limit or not items:
                    raise ValueError("invalid_batch")
                for item in items:
                    if len(item.data) > config.max_bytes:
                        raise ValueError("image_too_large")
                    await self._authorize(identity, "images.validate", item.item_ref)
                    results.append(await self._assess_item(item, request_id, identity.organization_id))
                self._failures = 0
        except TimeoutError:
            warnings.append("timeout")
        except asyncio.CancelledError:
            raise
        except PermissionError:
            warnings.append("denied")
        except Exception:
            warnings.append("unavailable")
            self._failures += 1
        self._assessments += 1
        status = self._aggregate(results)
        conf = sum(i.confidence for i in results) / len(results) if results else 0.0
        report = ImageValidationReport(
            assessment_id=assessment_id, request_id=request_id,
            organization_id=identity.organization_id if identity else uuid4(),
            assessed_at=self.clock(), validator_version=config.version, status=status,
            confidence=conf, items=tuple(results), warnings=tuple(sorted(set(warnings))),
            summary=self._summary(status, results, conf))
        if identity is not None and results:
            self._history[(identity.organization_id, assessment_id)] = report
            while len(self._history) > 256:
                self._history.popitem(last=False)
            if self.ports.publish is not None:
                try:
                    async with asyncio.timeout(config.timeout_seconds):
                        await self.ports.publish(Event(
                            organization_id=identity.organization_id,
                            correlation_id=request_id, subject_ref=assessment_id,
                            occurred_at=self.clock(), producer="security",
                            kind=Kind.SECURITY_ASSESSED if status == "accepted"
                            else Kind.SECURITY_BLOCKED))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
        return report

    async def assess_item(self, item: ImageItem) -> ImageAssessment:
        """Public single-item assessment for document-scanner composition."""
        return await self._assess_item(item, uuid4(), uuid4())

    async def validate_batch(self, request_id: UUID, agent_ref: UUID, credential: str,
                             batches: list[tuple[ImageItem, ...]]) -> tuple[ImageValidationReport, ...]:
        if not batches or len(batches) > 8:
            raise ValueError("invalid_batch")
        return tuple([await self.validate(request_id, agent_ref, credential, b) for b in batches])

    async def history(self, credential: str, assessment_id: UUID) -> ImageValidationReport | None:
        async with asyncio.timeout(self.config.timeout_seconds):
            try:
                identity = Identity.model_validate(await self.ports.identify(credential))
            except Exception:
                return None
            return self._history.get((identity.organization_id, assessment_id))

    def health(self) -> dict:
        status = "unavailable" if self._failures >= 3 else "degraded" if self._failures else "healthy"
        return {"status": status, "consecutive_failures": self._failures,
                "assessments": self._assessments, "version": self.config.version}

    # ---------- internals ----------

    @staticmethod
    def _aggregate(items: list[ImageAssessment]) -> ImageStatus:
        if not items:
            return "unavailable"
        s = {i.status for i in items}
        if "rejected" in s:
            return "rejected"
        if "unavailable" in s:
            return "unavailable"
        if "review_required" in s:
            return "review_required"
        return "accepted"

    @staticmethod
    def _summary(status: ImageStatus, items: list[ImageAssessment], conf: float) -> str:
        flagged = sum(1 for i in items if i.status != "accepted")
        return (f"{len(items)} image(s) assessed; status {status}; confidence "
                f"{conf:.2f}; {flagged} require attention. Validation does not "
                "guarantee absence of all security issues.")

    async def _authorize(self, identity: Identity, action: str, ref: UUID) -> None:
        grant = Check.model_validate(await self.ports.authorize(identity, action, ref))
        if not grant.permitted:
            raise PermissionError("imageval_access_denied")
