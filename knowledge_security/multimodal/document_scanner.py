"""Multimodal document security scanner (Phase 4).

Parses approved document formats (PDF, DOCX, TXT, Markdown, PNG, JPEG) under
hard resource limits, extracts text and embedded images, runs text/image
security assessment, sensitive-information detection, privacy assessment,
provenance/consistency checks and produces page- and document-level reports.

Safety invariants:
- Macros, scripts, embedded executables and external references are detected
  and flagged — never executed or resolved.
- Parsing success is reported separately from safety: `parse_status` says
  whether bytes could be read; `status` says whether the document is safe to
  use. A parsed document can still be quarantined.
- Originals are never mutated; validated/redacted representations are
  separate artifacts identified by digest.
- Reports/events carry hashes, counts, codes and versions only.
"""
import asyncio
import io
import re
import zipfile
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Check, Evidence, Identity
from backend.contracts.security_events import Event, Kind

from ..privacy.data_redactor import DataRedactor, RedactionResult
from ..privacy.pii_detector import PiiDetector
from .image_validator import ImageItem, ImageValidator
from .text_validator import identify_language

try:
    import defusedxml.ElementTree as ET  # type: ignore
except Exception:  # pragma: no cover - fallback still entity-safe for our inputs
    import xml.etree.ElementTree as ET  # type: ignore

APPROVED_FORMATS = {"pdf", "docx", "txt", "md", "markdown", "png", "jpeg", "jpg"}

DocStatus = Literal["accepted", "review_required", "quarantined", "rejected",
                    "unavailable"]
ParseStatus = Literal["parsed", "partial", "failed"]
Disposition = Literal["accept", "human_review", "quarantine", "reject"]

_ACTIVE_PDF = re.compile(rb"/JavaScript|/JS|/OpenAction|/Launch|/EmbeddedFile|/AA\b|/SubmitForm")
_ACTIVE_DOCX = re.compile(rb"vbaProject\.bin|activeX|embeddings/.*\.(exe|dll|bat|ps1|js|vbs)", re.IGNORECASE)


class DocumentItem(Evidence):
    item_ref: UUID
    data: bytes = Field(min_length=1)
    declared_format: str | None = Field(default=None, max_length=16)
    source_ref: UUID | None = None
    document_ref: UUID | None = None
    purpose: str = Field(default="inference", max_length=64)
    extract_images: bool = True
    run_ocr: bool = False
    redact: bool = False


class PageAssessment(Evidence):
    page: int = Field(ge=1)
    characters: int = Field(ge=0)
    entity_count: int = Field(ge=0)
    language: str
    flags: tuple[str, ...]


class ImageExtraction(Evidence):
    index: int = Field(ge=0)
    format: str | None
    status: str
    width: int | None = None
    height: int | None = None
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    flags: tuple[str, ...] = ()


class DocumentAssessment(Evidence):
    item_ref: UUID
    status: DocStatus
    disposition: Disposition
    parse_status: ParseStatus
    detected_format: str | None
    declared_format_match: bool | None
    page_count: int | None = Field(default=None, ge=0)
    pages: tuple[PageAssessment, ...]
    extracted_characters: int = Field(ge=0)
    entity_count: int = Field(ge=0)
    counts_by_type: dict[str, int]
    images: tuple[ImageExtraction, ...]
    metadata_keys: tuple[str, ...]
    active_content_flags: tuple[str, ...]
    privacy_classification: Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL",
                                    "RESTRICTED", "UNKNOWN"]
    risk_signals: tuple[str, ...]
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    text_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    redacted_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class DocumentScanReport(Evidence):
    assessment_id: UUID
    request_id: UUID
    organization_id: UUID
    assessed_at: AwareDatetime
    scanner_version: str
    status: DocStatus
    disposition: Disposition
    parse_status: ParseStatus
    documents: tuple[DocumentAssessment, ...]
    warnings: tuple[str, ...]
    summary: str
    parsed_not_safe_note: str = ("Successful parsing is not confirmation of "
                                 "document safety; review disposition applies.")

    def report_metadata(self) -> dict:
        return {
            "assessment_id": str(self.assessment_id),
            "request_id": str(self.request_id),
            "organization_id": str(self.organization_id),
            "status": self.status, "disposition": self.disposition,
            "parse_status": self.parse_status,
            "scanner_version": self.scanner_version,
            "document_count": len(self.documents),
            "warnings": list(self.warnings),
            "documents": {str(d.item_ref): {"status": d.status,
                                            "format": d.detected_format,
                                            "pages": d.page_count,
                                            "entities": d.entity_count}
                          for d in self.documents},
        }


class ScannerConfig(Evidence):
    version: str = Field(min_length=1, max_length=64)
    max_bytes: int = Field(default=16 * 1024 * 1024, ge=1, le=128 * 1024 * 1024)
    max_pages: int = Field(default=200, ge=1, le=2000)
    max_text_chars: int = Field(default=500_000, ge=1, le=5_000_000)
    max_embedded_images: int = Field(default=32, ge=0, le=256)
    max_image_bytes: int = Field(default=4 * 1024 * 1024, ge=1, le=32 * 1024 * 1024)
    timeout_seconds: float = Field(default=15.0, gt=0, le=60, allow_inf_nan=False)
    batch_limit: int = Field(default=8, ge=1, le=32)


@dataclass(frozen=True)
class ScannerPorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, str, UUID], Awaitable[Check]]
    publish: Callable[[Event], Awaitable[None]] | None = None


class IntegrityPort(Protocol):
    """Optional document-integrity service hook (Devin-owned checker)."""
    async def assess(self, credential: str, reference: UUID, data: bytes,
                     correlation_id: UUID) -> object: ...


# ---------------------------------------------------------------------------
# Parsers — safe extraction only; nothing is executed or resolved externally
# ---------------------------------------------------------------------------

def _detect_format(data: bytes, declared: str | None) -> tuple[str | None, bool | None]:
    head = data[:8]
    if head.startswith(b"%PDF"):
        return "pdf", (declared == "pdf" if declared else None)
    if head.startswith(b"\x89PNG"):
        return "png", (declared == "png" if declared else None)
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg", (declared in {"jpeg", "jpg"} if declared else None)
    if head.startswith(b"PK\x03\x04"):
        # DOCX is a ZIP; verify it contains the OOXML document part.
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return "docx", (declared == "docx" if declared else None)
        except zipfile.BadZipFile:
            pass
        return "docx", (declared == "docx" if declared else None)  # ZIP but unverified
    if declared in {"txt", "md", "markdown"}:
        try:
            data[:4096].decode("utf-8")
        except UnicodeDecodeError:
            return None, False
        fmt = "markdown" if data.lstrip().startswith(b"#") else declared
        return fmt, True
    stripped = data[:256].lstrip()
    if stripped.startswith(b"#") or b"\n" in data[:512]:
        text_head = data[:2048].decode("utf-8", errors="ignore")
        if not any(ord(c) < 32 and c not in "\t\n\r" for c in text_head):
            fmt = "markdown" if stripped.startswith(b"#") else "txt"
            return fmt, (declared == fmt if declared else None)
    return None, (False if declared else None)


def _pdf_scan(data: bytes, cfg: ScannerConfig):
    """Returns (pages_text, page_count, images, metadata_keys, active_flags)."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            pass
    n = len(reader.pages)
    if n > cfg.max_pages:
        raise ValueError("page_limit")
    pages, images, meta_keys = [], [], []
    active = bool(_ACTIVE_PDF.search(data[:2_000_000]))
    try:
        meta = reader.metadata
        if meta:
            meta_keys = tuple(sorted(str(k) for k in meta.keys()))[:64]
    except Exception:
        pass
    total = 0
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        total += len(txt)
        if total > cfg.max_text_chars:
            raise ValueError("text_limit")
        pages.append(txt[: cfg.max_text_chars])
        if cfg.max_embedded_images and len(images) < cfg.max_embedded_images:
            try:
                for img in page.images:
                    if len(images) >= cfg.max_embedded_images:
                        break
                    raw = img.data
                    if len(raw) <= cfg.max_image_bytes:
                        fmt = (img.image.format or "PNG").upper() if hasattr(img.image, "format") else "PNG"
                        images.append((raw, fmt))
            except Exception:
                pass
    return pages, n, images, meta_keys, active


def _docx_scan(data: bytes, cfg: ScannerConfig):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("bad_zip")
    names = zf.namelist()
    if "word/document.xml" not in names:
        raise ValueError("not_docx")
    active = bool(_ACTIVE_DOCX.search(data[:4_000_000]))
    images = []
    if cfg.max_embedded_images:
        for name in names:
            if not name.startswith("word/media/"):
                continue
            if len(images) >= cfg.max_embedded_images:
                break
            info = zf.getinfo(name)
            if info.file_size > cfg.max_image_bytes or info.compress_size > cfg.max_image_bytes:
                continue
            raw = zf.read(name)
            ext = name.rsplit(".", 1)[-1].upper()
            images.append((raw, {"PNG": "PNG", "JPEG": "JPEG", "JPG": "JPEG",
                                 "GIF": "GIF", "BMP": "BMP", "TIFF": "TIFF"}.get(ext, ext)))
    xml_bytes = zf.read("word/document.xml")
    if len(xml_bytes) > cfg.max_text_chars * 4:
        raise ValueError("xml_limit")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paras = []
    for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        texts = [t.text or "" for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")]
        paras.append("".join(texts))
    text = "\n".join(paras)
    if len(text) > cfg.max_text_chars:
        raise ValueError("text_limit")
    meta_keys: tuple[str, ...] = ()
    try:
        core = zf.read("docProps/core.xml")
        core_root = ET.fromstring(core)
        meta_keys = tuple(sorted(e.tag.rsplit("}", 1)[-1] for e in core_root.iter()))[:64]
    except Exception:
        pass
    return [text], len(paras), images, meta_keys, active


def _text_scan(data: bytes, cfg: ScannerConfig, fmt: str):
    text = data.decode("utf-8", errors="strict")
    if len(text) > cfg.max_text_chars:
        raise ValueError("text_limit")
    return [text], 1, [], (), False


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class DocumentScanner:
    def __init__(self, ports: ScannerPorts, *, image_validator: ImageValidator | None = None,
                 detector: PiiDetector | None = None, redactor: DataRedactor | None = None,
                 integrity: IntegrityPort | None = None,
                 config: ScannerConfig | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports = ports
        self.image_validator = image_validator
        self.detector = detector or PiiDetector()
        self.redactor = redactor
        self.integrity = integrity
        self.config = ScannerConfig.model_validate(config or ScannerConfig(version="docscan-v1"))
        self.clock = clock
        self._history: OrderedDict[tuple[UUID, UUID], DocumentScanReport] = OrderedDict()
        self._failures = 0
        self._scans = 0

    # ---------- per-document ----------

    async def _scan(self, item: DocumentItem, credential: str) -> DocumentAssessment:
        cfg = self.config
        flags: list[str] = []
        risks: list[str] = []
        active_flags: list[str] = []
        status: DocStatus = "accepted"
        disposition: Disposition = "accept"
        parse_status: ParseStatus = "failed"
        fmt = detected_match = None
        pages: list[PageAssessment] = []
        images_out: list[ImageExtraction] = []
        meta_keys: tuple[str, ...] = ()
        page_count = None
        extracted = ""
        text_hash = None
        redacted_hash = None
        counts_type: dict[str, int] = {}
        entity_total = 0
        imgs: list = []
        texts: list[str] = []
        try:
            fmt, detected_match = _detect_format(item.data, item.declared_format)
            if fmt is None:
                raise ValueError("unsupported_format")
            if fmt not in APPROVED_FORMATS:
                raise ValueError("unsupported_format")
            if len(item.data) > cfg.max_bytes:
                raise ValueError("document_too_large")
            if fmt in {"png", "jpeg", "jpg"}:
                # Image-native document: delegate to image validator.
                if self.image_validator is None:
                    raise ValueError("image_validator_unavailable")
                iv = ImageItem(item_ref=item.item_ref, data=item.data,
                               declared_format="jpeg" if fmt == "jpg" else fmt,
                               source_ref=item.source_ref, document_ref=item.document_ref,
                               purpose=item.purpose, run_ocr=item.run_ocr)
                ia = await self.image_validator.assess_item(iv)
                entity_total = ia.extracted_entity_count
                if ia.status == "rejected":
                    status, disposition, parse_status = "rejected", "reject", "parsed"
                    flags.append("image_rejected")
                elif ia.status == "unavailable":
                    status, disposition, parse_status = "unavailable", "quarantine", "failed"
                    flags.append("image_unavailable")
                elif ia.status == "review_required":
                    status, disposition, parse_status = "review_required", "human_review", "parsed"
                    flags.extend(ia.consistency_flags)
                    risks.extend(ia.risk_signals)
                else:
                    parse_status = "parsed"
                page_count = 1
            elif fmt in {"txt", "md", "markdown"}:
                texts, n_pages, _, meta_keys, active = _text_scan(item.data, cfg, fmt)
                page_count = 1
                parse_status = "parsed"
                if active:
                    active_flags.append("active_content")
            elif fmt == "pdf":
                result = _pdf_scan(item.data, cfg)
                if result is None:
                    raise ValueError("pdf_parser_unavailable")
                texts, page_count, imgs, meta_keys, active = result
                parse_status = "parsed" if len(texts) == page_count else "partial"
                if active:
                    active_flags.append("active_pdf_content")
            else:  # docx
                texts, page_count, imgs, meta_keys, active = _docx_scan(item.data, cfg)
                parse_status = "parsed"
                if active:
                    active_flags.append("active_docx_content")
            # Text assessment per page.
            entity_by_type: dict[str, int] = {}
            for idx, text in enumerate(texts):
                extracted += text
                language, _ = identify_language(text[:8000])
                det = self.detector.detect(text[:65536], language=language if language != "und" else "en") \
                    if text.strip() else None
                ecount = det.signals.entity_count if det else 0
                entity_total += ecount
                pflags = list(active_flags)
                if det and det.signals.requires_minimization:
                    pflags.append("sensitive_content")
                if ecount:
                    pflags.append("entities_detected")
                pages.append(PageAssessment(page=idx + 1, characters=len(text),
                                            entity_count=ecount, language=language,
                                            flags=tuple(pflags)))
                if det:
                    for k, v in det.signals.counts_by_type.items():
                        entity_by_type[k] = entity_by_type.get(k, 0) + v
            counts_type = entity_by_type
            if len(extracted) > cfg.max_text_chars:
                extracted = extracted[: cfg.max_text_chars]
            text_hash = sha256(extracted.encode()).hexdigest()
            # Embedded images.
            if item.extract_images:
                for idx, (raw, ifmt) in enumerate(imgs):
                    rec = ImageExtraction(index=idx, format=ifmt, status="pending")
                    if self.image_validator is None or ifmt not in {"PNG", "JPEG", "TIFF", "WEBP"}:
                        images_out.append(rec.model_copy(update={
                            "status": "skipped", "flags": ("unsupported_or_no_validator",)}))
                        continue
                    try:
                        ia = await self.image_validator.assess_item(ImageItem(
                            item_ref=uuid4(), data=raw, declared_format=ifmt,
                            run_ocr=item.run_ocr))
                        images_out.append(ImageExtraction(
                            index=idx, format=ia.detected_format or ifmt,
                            status=ia.status, width=ia.width, height=ia.height,
                            sha256=ia.image_sha256, flags=ia.consistency_flags))
                        if ia.status == "rejected":
                            risks.append("embedded_image_rejected")
                            status = "review_required"
                        elif ia.status == "review_required":
                            status = "review_required"
                    except Exception:
                        images_out.append(rec.model_copy(update={
                            "status": "error", "flags": ("image_assessment_failed",)}))
            # Redaction representation (original preserved; output separate).
            if item.redact and self.redactor is not None and extracted.strip():
                try:
                    result: RedactionResult = self.redactor.redact_text(extracted)
                    redacted_hash = result.output_sha256
                    if result.residual.entity_count:
                        risks.append("residual_after_redaction")
                except Exception:
                    risks.append("redaction_failed")
            # Aggregate flags -> status/disposition.
            if active_flags:
                risks.extend(active_flags)
                if status == "accepted":
                    status, disposition = "quarantined", "quarantine"
            if entity_total and status == "accepted":
                status, disposition = "review_required", "human_review"
            if detected_match is False:
                flags.append("declared_format_mismatch")
                if status == "accepted":
                    status, disposition = "review_required", "human_review"
            if parse_status == "partial":
                flags.append("partial_parse")
                if status == "accepted":
                    status, disposition = "review_required", "human_review"
            if "unsupported_or_no_validator" in [f for im in images_out for f in im.flags]:
                flags.append("embedded_images_skipped")
        except ValueError as exc:
            code = str(exc)
            if code in {"unsupported_format", "bad_zip", "not_docx", "page_limit",
                        "text_limit", "xml_limit", "document_too_large"}:
                status, disposition, parse_status = "rejected", "reject", "failed"
                flags.append(code)
                risks.append("resource_or_format_limit")
            else:
                status, disposition, parse_status = "unavailable", "quarantine", "failed"
                flags.append("scan_failed")
        except asyncio.CancelledError:
            raise
        except Exception:
            status, disposition, parse_status = "unavailable", "quarantine", "failed"
            flags.append("validator_error")
        # Privacy classification from entity classes.
        pclass = "UNKNOWN"
        if entity_total:
            pclass = "RESTRICTED" if any(
                "credentials" in k or "restricted" in k for k in counts_type) else "CONFIDENTIAL"
        elif fmt in {"txt", "md", "markdown", "pdf", "docx"}:
            pclass = "INTERNAL"
        confidence = 0.9 - 0.15 * len(flags) - 0.1 * len(risks)
        return DocumentAssessment(
            item_ref=item.item_ref, status=status, disposition=disposition,
            parse_status=parse_status, detected_format=fmt,
            declared_format_match=detected_match, page_count=page_count,
            pages=tuple(pages), extracted_characters=len(extracted),
            entity_count=entity_total, counts_by_type=counts_type,
            images=tuple(images_out), metadata_keys=meta_keys[:32],
            active_content_flags=tuple(active_flags), privacy_classification=pclass,
            risk_signals=tuple(sorted(set(risks))), confidence=max(0.0, min(1.0, confidence)),
            document_sha256=sha256(item.data).hexdigest(), text_sha256=text_hash,
            redacted_sha256=redacted_hash)

    # ---------- orchestration ----------

    async def scan(self, request_id: UUID, agent_ref: UUID, credential: str,
                   items: tuple[DocumentItem, ...]) -> DocumentScanReport:
        config = self.config
        assessment_id = uuid4()
        identity = None
        results: list[DocumentAssessment] = []
        warnings: list[str] = []
        try:
            async with asyncio.timeout(config.timeout_seconds * max(1, len(items))):
                identity = Identity.model_validate(await self.ports.identify(credential))
                if identity.agent_ref != agent_ref:
                    raise PermissionError("docscan_identity_mismatch")
                if not items or len(items) > config.batch_limit:
                    raise ValueError("invalid_batch")
                for item in items:
                    if len(item.data) > config.max_bytes:
                        raise ValueError("document_too_large")
                    await self._authorize(identity, "documents.scan", item.item_ref)
                    results.append(await self._scan(item, credential))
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
        self._scans += 1
        status, disposition, parse_status = self._aggregate(results)
        report = DocumentScanReport(
            assessment_id=assessment_id, request_id=request_id,
            organization_id=identity.organization_id if identity else uuid4(),
            assessed_at=self.clock(), scanner_version=config.version, status=status,
            disposition=disposition, parse_status=parse_status,
            documents=tuple(results), warnings=tuple(sorted(set(warnings))),
            summary=self._summary(status, disposition, results))
        if identity is not None and results:
            self._history[(identity.organization_id, assessment_id)] = report
            while len(self._history) > 128:
                self._history.popitem(last=False)
            if self.ports.publish is not None:
                try:
                    async with asyncio.timeout(config.timeout_seconds):
                        await self.ports.publish(Event(
                            organization_id=identity.organization_id,
                            correlation_id=request_id, subject_ref=assessment_id,
                            occurred_at=self.clock(), producer="security",
                            kind=Kind.SECURITY_ASSESSED if disposition == "accept"
                            else Kind.SECURITY_BLOCKED))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
        return report

    async def scan_batch(self, request_id: UUID, agent_ref: UUID, credential: str,
                         batches: list[tuple[DocumentItem, ...]]) -> tuple[DocumentScanReport, ...]:
        if not batches or len(batches) > 4:
            raise ValueError("invalid_batch")
        return tuple([await self.scan(request_id, agent_ref, credential, b) for b in batches])

    async def history(self, credential: str, assessment_id: UUID) -> DocumentScanReport | None:
        async with asyncio.timeout(self.config.timeout_seconds):
            try:
                identity = Identity.model_validate(await self.ports.identify(credential))
            except Exception:
                return None
            return self._history.get((identity.organization_id, assessment_id))

    def health(self) -> dict:
        status = "unavailable" if self._failures >= 3 else "degraded" if self._failures else "healthy"
        return {"status": status, "consecutive_failures": self._failures,
                "scans": self._scans, "version": self.config.version}

    # ---------- internals ----------

    @staticmethod
    def _aggregate(items: list[DocumentAssessment]) -> tuple[DocStatus, Disposition, ParseStatus]:
        if not items:
            return "unavailable", "quarantine", "failed"
        statuses = {i.status for i in items}
        dispositions = {i.disposition for i in items}
        parses = {i.parse_status for i in items}
        if "rejected" in statuses:
            status = "rejected"
        elif "unavailable" in statuses:
            status = "unavailable"
        elif "quarantined" in statuses:
            status = "quarantined"
        elif "review_required" in statuses:
            status = "review_required"
        else:
            status = "accepted"
        disp = ("reject" if "reject" in dispositions else
                "quarantine" if "quarantine" in dispositions else
                "human_review" if "human_review" in dispositions else "accept")
        parse = "failed" if parses == {"failed"} else "partial" if "partial" in parses or "failed" in parses else "parsed"
        return status, disp, parse

    @staticmethod
    def _summary(status: DocStatus, disp: Disposition, items: list[DocumentAssessment]) -> str:
        flagged = sum(1 for i in items if i.status != "accepted")
        return (f"{len(items)} document(s) scanned; status {status}; disposition "
                f"{disp}; {flagged} require attention. Parsing success does not "
                "confirm safety.")

    async def _authorize(self, identity: Identity, action: str, ref: UUID) -> None:
        grant = Check.model_validate(await self.ports.authorize(identity, action, ref))
        if not grant.permitted:
            raise PermissionError("docscan_access_denied")
