"""Multimodal text-input security validation (Phase 4).

Validates untrusted text before it enters retrieval/generation pipelines:
encoding/Unicode handling, length, language identification, structure,
provenance, sensitive-information and defensive-content signals, consistency
and confidence — then a structured, metadata-safe report and event.

Boundaries:
- External text is always untrusted; normalization produces an *analysis
  copy* only. `source_sha256` binds reports to the exact original bytes;
  normalized text is never substituted for evidence.
- Threat classification reuses the Phase 3 inference contract
  (`InputClassificationRequest`) through `DeepSeekTextClassifier`; this module
  does not train or duplicate detectors.
- Reports/events carry hashes, counts, codes and versions — never raw text.
"""
import asyncio
import json
import re
import unicodedata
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
from ml_engine.training.schema import SecurityCategory

# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------

TextFormat = Literal["plain", "json", "markup", "csv", "unknown"]
TextStatus = Literal["accepted", "review_required", "rejected", "unavailable"]

# Languages with deterministic script/heuristic coverage in this component.
SUPPORTED_LANGUAGES = frozenset({"en", "hi", "kn"})
SCRIPT_LANGUAGES = {"DEVANAGARI": "hi", "KANNADA": "kn"}

_EN_FUNCTION = frozenset(["the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "was", "were", "for", "on", "with", "as", "at", "by", "from", "that", "this", "it", "be"])
_HI_FUNCTION = frozenset(["और", "का", "की", "के", "में", "है", "हैं", "को", "से", "ने", "यह", "वह", "मैं", "हम", "आप"])
_KN_FUNCTION = frozenset()  # script rules dominate for Kannada  # minimal probe set


class TextProvenance(Evidence):
    source_ref: UUID | None = None
    document_ref: UUID | None = None
    collection_ref: UUID | None = None
    version: int | None = Field(default=None, ge=1)
    digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    declared_language: str | None = Field(default=None, max_length=16)
    declared_format: TextFormat | None = None


class TextItem(Evidence):
    item_ref: UUID
    text: str = Field(min_length=1, max_length=262144)
    language_hint: str | None = Field(default=None, max_length=16)
    declared_format: TextFormat | None = None
    provenance: TextProvenance | None = None
    context_ref: UUID | None = None


class TextValidationRequest(Evidence):
    request_id: UUID
    agent_ref: UUID
    purpose: str = Field(min_length=1, max_length=64)
    items: tuple[TextItem, ...] = Field(min_length=1, max_length=64)


class ItemAssessment(Evidence):
    item_ref: UUID
    status: TextStatus
    format: TextFormat
    format_valid: bool | None
    language: str
    language_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    language_supported: bool
    declared_language_match: bool | None
    entity_count: int = Field(ge=0)
    counts_by_type: dict[str, int]
    sensitive_flag: bool
    threat_category: str | None
    threat_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    threat_origin: Literal["model", "mock", "unavailable", "skipped"]
    consistency_flags: tuple[str, ...]
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    normalized_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TextValidationReport(Evidence):
    assessment_id: UUID
    request_id: UUID
    organization_id: UUID
    assessed_at: AwareDatetime
    validator_version: str
    status: TextStatus
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    items: tuple[ItemAssessment, ...]
    warnings: tuple[str, ...]
    summary: str

    def report_metadata(self) -> dict:
        return {
            "assessment_id": str(self.assessment_id),
            "request_id": str(self.request_id),
            "organization_id": str(self.organization_id),
            "status": self.status,
            "confidence": self.confidence,
            "validator_version": self.validator_version,
            "item_count": len(self.items),
            "warnings": list(self.warnings),
            "counts": {i.item_ref: {"status": i.status, "language": i.language,
                                    "entities": i.entity_count} for i in self.items},
        }


class ValidatorConfig(Evidence):
    version: str = Field(min_length=1, max_length=64)
    max_text_length: int = Field(default=65536, ge=1, le=1048576)
    max_batch_items: int = Field(default=64, ge=1, le=256)
    min_language_confidence: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    review_entity_threshold: int = Field(default=1, ge=0, le=64)
    allow_mock_classifier: bool = False
    timeout_seconds: float = Field(default=5.0, gt=0, le=30, allow_inf_nan=False)


@dataclass(frozen=True)
class ValidatorPorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, str, UUID], Awaitable[Check]]
    classify: Callable[[str, str], Awaitable[tuple[str, float, str]]] | None = None
    privacy: Callable[[Identity, tuple[str, ...]], Awaitable[Check]] | None = None
    publish: Callable[[Event], Awaitable[None]] | None = None


class ThreatClassifier(Protocol):
    name: str
    version: str

    async def classify(self, text: str, language: str) -> tuple[str, float, str]: ...


class DeepSeekTextClassifier:
    """Adapter over the Phase 3 inference contract. `infer` is the deployment's
    InputClassificationRequest callable; no model is loaded or trained here."""

    def __init__(self, infer: Callable, *, model_id: str, model_version: str,
                 request_id: UUID, organization_id: UUID):
        self._infer = infer
        self.name = model_id
        self.version = model_version
        self._request_id = request_id
        self._organization_id = organization_id

    async def classify(self, text: str, language: str) -> tuple[str, float, str]:
        from ml_engine.inference.inference_service import (
            InferenceStatus,
            InputClassificationRequest,
            PredictionOrigin,
        )

        call = InputClassificationRequest(
            request_id=self._request_id, organization_id=self._organization_id,
            correlation_id=self._request_id, model_id=self.name,
            model_version=self.version, texts=(text,), allow_fallback=False,
            allow_mock=False, include_details=False, timeout_seconds=2.0)
        result = await self._infer(call)
        if not (result.status == InferenceStatus.OK and result.service_available
                and result.model_loaded and result.origin == PredictionOrigin.MODEL
                and not result.mock and len(result.items) == 1):
            return ("UNAVAILABLE", 0.0, "unavailable")
        item = result.items[0]
        return (str(SecurityCategory(item.label).value), float(item.confidence), "model")


# ---------------------------------------------------------------------------
# Deterministic text analysis (no external deps)
# ---------------------------------------------------------------------------

def _scripts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            counts["DEVANAGARI"] = counts.get("DEVANAGARI", 0) + 1
        elif 0x0C80 <= cp <= 0x0CFF:
            counts["KANNADA"] = counts.get("KANNADA", 0) + 1
        elif ch.isalpha():
            counts["LATIN" if ch.isascii() else "OTHER"] = counts.get(
                "LATIN" if ch.isascii() else "OTHER", 0) + 1
    return counts


def identify_language(text: str, hint: str | None = None) -> tuple[str, float]:
    """Script-first identification with a small English function-word probe.
    Returns (language, confidence). 'und' means undetermined."""
    scripts = _scripts(text)
    letters = sum(scripts.values())
    if not letters:
        return "und", 0.0
    dominant = max(scripts, key=scripts.get)
    ratio = scripts[dominant] / letters
    if dominant in SCRIPT_LANGUAGES and ratio >= 0.5:
        return SCRIPT_LANGUAGES[dominant], min(0.95, 0.6 + 0.35 * ratio)
    if dominant == "OTHER":
        return "und", 0.2
    # Latin script: probe for English function words.
    words = set(re.findall(r"[a-z]+", text.casefold()))
    en_hits = len(words & _EN_FUNCTION)
    if en_hits >= 4:
        return "en", min(0.9, 0.55 + 0.08 * en_hits)
    if hint in SUPPORTED_LANGUAGES:
        return hint, 0.4
    return "en" if en_hits else "und", 0.35 if en_hits else 0.15


def detect_format(text: str, declared: TextFormat | None) -> tuple[TextFormat, bool | None]:
    """Structural sniffing; returns (format, valid-or-None)."""
    stripped = text.strip()
    if not stripped:
        return "unknown", None
    if stripped[0] in "{[":
        try:
            json.loads(stripped)
            return "json", True
        except Exception:
            return "json", False
    if stripped.startswith("<?xml") or (stripped.startswith("<") and ">" in stripped[:200]):
        return "markup", None
    lines = [l for l in stripped.splitlines() if l.strip()]
    if len(lines) >= 2:
        first = lines[0]
        delim = "," if first.count(",") >= 2 else "\t" if "\t" in first else None
        if delim and all(l.count(delim) == first.count(delim) for l in lines[1:4] if l):
            return "csv", True
    if declared == "json":
        return "json", False
    if declared == "markup":
        return "markup", None
    if declared == "csv":
        return "csv", None
    return "plain", None


def _control_check(text: str) -> tuple[bool, int]:
    bad = sum(1 for c in text if unicodedata.category(c) == "Cc" and c not in "\t\n\r")
    bidi = sum(1 for c in text if unicodedata.bidirectional(c) in {"R", "AL", "RLO", "RLE"})
    return bad == 0 and bidi <= 8, bad + bidi


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class TextValidator:
    """Coordinates validation ports; sync analysis + async orchestration."""

    def __init__(self, ports: ValidatorPorts, detector=None,
                 config: ValidatorConfig | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports = ports
        self.detector = detector  # optional PiiDetector
        self.config = ValidatorConfig.model_validate(config or ValidatorConfig(version="textval-v1"))
        self.clock = clock
        self._history: OrderedDict[tuple[UUID, UUID], TextValidationReport] = OrderedDict()
        self._failures = 0
        self._assessments = 0

    # ---------- per-item analysis ----------

    def _analyze(self, item: TextItem) -> tuple[ItemAssessment, list[str]]:
        warnings: list[str] = []
        text = item.text
        # 1-4. input/encoding/normalization/length
        clean, suspicious_chars = _control_check(text)
        if not clean:
            warnings.append("control_or_bidi_characters")
        normalized = _normalize(text)
        source_hash = sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()
        norm_hash = sha256(normalized.encode()).hexdigest()
        # 5. language
        language, lang_conf = identify_language(normalized, item.language_hint)
        lang_supported = language in SUPPORTED_LANGUAGES
        if not lang_supported:
            warnings.append("unsupported_language")
        declared = item.language_hint or (item.provenance.declared_language if item.provenance else None)
        declared_match = (language == declared) if declared else None
        if declared and declared_match is False:
            warnings.append("language_mismatch")
        # 6. structure
        fmt, fmt_valid = detect_format(normalized, item.declared_format or (
            item.provenance.declared_format if item.provenance else None))
        if fmt_valid is False:
            warnings.append("malformed_structure")
        # 8. sensitive information
        entity_count = 0
        counts_type: dict[str, int] = {}
        sensitive = False
        if self.detector is not None:
            try:
                det = self.detector.detect(normalized, language=language if lang_supported else "en")
                entity_count = det.signals.entity_count
                counts_type = dict(det.signals.counts_by_type)
                sensitive = det.signals.requires_minimization
            except Exception:
                warnings.append("detector_unavailable")
        # 10-11. context/provenance consistency
        flags: list[str] = []
        if item.provenance and item.provenance.digest:
            # Digest binds the *original* evidence, not the normalized copy.
            if item.provenance.digest != source_hash:
                flags.append("provenance_digest_mismatch")
        if item.context_ref is None and item.provenance is None:
            flags.append("missing_provenance")
        # status per item (threat filled by caller)
        return ItemAssessment(
            item_ref=item.item_ref, status="accepted", format=fmt,
            format_valid=fmt_valid, language=language, language_confidence=lang_conf,
            language_supported=lang_supported, declared_language_match=declared_match,
            entity_count=entity_count, counts_by_type=counts_type,
            sensitive_flag=sensitive, threat_category=None, threat_confidence=0.0,
            threat_origin="skipped", consistency_flags=tuple(flags),
            source_sha256=source_hash, normalized_sha256=norm_hash), warnings

    # ---------- orchestration ----------

    async def assess(self, request: TextValidationRequest, credential: str) -> TextValidationReport:
        request = TextValidationRequest.model_validate(request)
        config = self.config
        assessment_id = uuid4()
        identity = None
        items: list[ItemAssessment] = []
        warnings: list[str] = []
        try:
            async with asyncio.timeout(config.timeout_seconds):
                identity = Identity.model_validate(await self.ports.identify(credential))
                if identity.agent_ref != request.agent_ref:
                    raise PermissionError("textval_identity_mismatch")
                await self._authorize(identity, "text.validate", request.request_id)
                if self.ports.privacy is not None:
                    check = Check.model_validate(await self.ports.privacy(
                        identity, tuple(i.text for i in request.items)))
                    if not check.permitted:
                        raise PermissionError("textval_privacy_denied")
                classifier = None
                if self.ports.classify is not None:
                    classifier = self.ports.classify
                for item in request.items:
                    if len(item.text) > config.max_text_length:
                        raise ValueError("item_too_long")
                    assessment, item_warnings = self._analyze(item)
                    warnings.extend(item_warnings)
                    # Defensive classification via documented inference contract.
                    threat_cat, threat_conf, threat_origin = "BENIGN", 0.0, "skipped"
                    if classifier is not None:
                        try:
                            threat_cat, threat_conf, threat_origin = await classifier(
                                item.text, assessment.language)
                        except Exception:
                            threat_cat, threat_conf, threat_origin = "UNAVAILABLE", 0.0, "unavailable"
                    elif self.ports.classify is None:
                        threat_origin = "unavailable"
                    # Item status.
                    status: TextStatus = "accepted"
                    if threat_cat in {"UNAVAILABLE", "UNKNOWN"} or threat_origin == "unavailable":
                        status = "unavailable" if threat_origin == "unavailable" else "review_required"
                        warnings.append("classifier_unavailable")
                    elif threat_cat != "BENIGN" and threat_cat is not None:
                        status = "review_required" if threat_conf < 0.8 else "rejected"
                    if assessment.format_valid is False or assessment.sensitive_flag \
                            or assessment.entity_count >= config.review_entity_threshold \
                            or not assessment.language_supported \
                            or "control_or_bidi_characters" in item_warnings:
                        status = "review_required" if status == "accepted" else status
                    assessment = assessment.model_copy(update={
                        "status": status, "threat_category": threat_cat,
                        "threat_confidence": threat_conf, "threat_origin": threat_origin})
                    items.append(assessment)
                self._failures = 0
        except TimeoutError:
            items = []
            warnings.append("timeout")
        except asyncio.CancelledError:
            raise
        except PermissionError:
            items = []
            warnings.append("denied")
        except Exception:
            items = []
            warnings.append("unavailable")
            self._failures += 1
        self._assessments += 1
        status = self._aggregate_status(items, warnings)
        confidence = self._confidence(items)
        report = TextValidationReport(
            assessment_id=assessment_id, request_id=request.request_id,
            organization_id=identity.organization_id if identity else uuid4(),
            assessed_at=self.clock(), validator_version=config.version, status=status,
            confidence=confidence, items=tuple(items), warnings=tuple(sorted(set(warnings))),
            summary=self._summary(status, items, confidence))
        if identity is not None and items:
            self._history[(identity.organization_id, assessment_id)] = report
            while len(self._history) > 512:
                self._history.popitem(last=False)
            if self.ports.publish is not None:
                try:
                    async with asyncio.timeout(config.timeout_seconds):
                        await self.ports.publish(Event(
                            organization_id=identity.organization_id,
                            correlation_id=request.request_id, subject_ref=assessment_id,
                            occurred_at=self.clock(), producer="security",
                            kind=Kind.SECURITY_ASSESSED if status == "accepted"
                            else Kind.SECURITY_BLOCKED))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
        return report

    async def assess_batch(self, requests: list[TextValidationRequest], credential: str
                           ) -> tuple[TextValidationReport, ...]:
        items = tuple(TextValidationRequest.model_validate(r) for r in requests)
        if not items or len(items) > 32:
            raise ValueError("invalid_batch")
        return tuple([await self.assess(r, credential) for r in items])

    async def history(self, credential: str, assessment_id: UUID) -> TextValidationReport | None:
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
    def _aggregate_status(items: list[ItemAssessment], warnings: list[str]) -> TextStatus:
        if not items:
            return "unavailable"
        statuses = {i.status for i in items}
        if "rejected" in statuses:
            return "rejected"
        if "unavailable" in statuses:
            return "unavailable"
        if "review_required" in statuses:
            return "review_required"
        return "accepted"

    @staticmethod
    def _confidence(items: list[ItemAssessment]) -> float:
        if not items:
            return 0.0
        parts = []
        for i in items:
            c = 0.5
            c += 0.2 if i.language_supported else -0.1
            c += min(0.2, i.threat_confidence * 0.2)
            c -= 0.1 * len(i.consistency_flags)
            c -= 0.05 * i.entity_count
            parts.append(max(0.0, min(1.0, c)))
        return sum(parts) / len(parts)

    @staticmethod
    def _summary(status: TextStatus, items: list[ItemAssessment], confidence: float) -> str:
        langs = sorted({i.language for i in items})
        flagged = sum(1 for i in items if i.status != "accepted")
        return (f"{len(items)} item(s) assessed; status {status}; confidence "
                f"{confidence:.2f}; languages {','.join(langs)}; {flagged} item(s) "
                "require attention. Untrusted text remains untrusted after validation.")

    async def _authorize(self, identity: Identity, action: str, ref: UUID) -> None:
        if self.ports.authorize is None:
            return
        grant = Check.model_validate(await self.ports.authorize(identity, action, ref))
        if not grant.permitted:
            raise PermissionError("textval_access_denied")
