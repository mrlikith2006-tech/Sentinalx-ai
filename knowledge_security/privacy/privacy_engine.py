"""Central privacy protection engine for Phase 4 ingress/egress.

Orchestrates detection (pii_detector), transformation (data_redactor),
classification against security/policies/privacy_policy.yaml, purpose checks,
risk observation for Codex Astra's central risk contracts, review routing,
metadata-only events, bounded history and health monitoring.

Hard boundaries:
- Privacy assessment is evidence for downstream policy; it is NOT an
  authorization decision and never grants processing permission.
- Unavailable detectors/redactors/policy produce UNKNOWN/PROCESSING_RESTRICTED
  outcomes — protected processing is never silently approved.
- No entity values, prompts or payloads appear in reports, events, logs or
  exceptions; only hashes, counts, classes, codes and versions.
"""
import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Evidence, Identity
from backend.contracts.security_events import Event, Kind
from backend.core.risk_engine import Observation, ScoringConfig, Signals
from backend.core.risk_engine import score as risk_score

from .anonymizer import HmacPseudonymizer
from .data_redactor import DataRedactor, RedactionResult
from .pii_detector import DetectionReport, PiiDetector

Classification = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"]
Outcome = Literal[
    "NO_SENSITIVE_DATA_DETECTED", "REDACTION_REQUIRED", "HUMAN_REVIEW_REQUIRED",
    "PROCESSING_RESTRICTED", "UNKNOWN",
]

# RESTRICTED outranks UNKNOWN on ties: detected restricted data is the
# stronger signal; a bare UNKNOWN only wins when nothing more specific exists.
_CLASS_RANK = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2, "UNKNOWN": 3, "RESTRICTED": 4}
_DATA_TO_CLASS = {
    "credentials_secrets": "RESTRICTED",
    "restricted_pii": "RESTRICTED",
    "confidential": "CONFIDENTIAL",
    "internal": "INTERNAL",
    "public": "PUBLIC",
}
# privacy_policy.yaml handling -> effective classification floor.
_HANDLING_TO_CLASS = {
    "allowed": "PUBLIC",
    "allowed_with_minimization": "INTERNAL",
    "requires_purpose_binding": "CONFIDENTIAL",
    "deny_by_default": "RESTRICTED",
    "never_store_never_log": "RESTRICTED",
}


class PrivacyItem(Evidence):
    item_ref: UUID
    text: str = Field(min_length=1, max_length=65536)
    language: str = Field(default="en", min_length=2, max_length=16)
    declared_class: Classification | None = None
    purpose: str | None = Field(default=None, max_length=64)


class PrivacyRequest(Evidence):
    request_id: UUID
    agent_ref: UUID
    purpose: str = Field(min_length=1, max_length=64)
    items: tuple[PrivacyItem, ...] = Field(min_length=1, max_length=32)
    mode: Literal["assess", "redact"] = "assess"


class ItemAssessment(Evidence):
    item_ref: UUID
    classification: Classification
    entity_count: int = Field(ge=0)
    counts_by_type: dict[str, int]
    counts_by_class: dict[str, int]
    residual_entity_count: int = Field(ge=0)
    review_flagged: bool
    purpose_allowed: bool
    redaction: dict | None = None  # report_metadata() only
    text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    output_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class PrivacyRisk(Evidence):
    """Observation-ready privacy risk for the central risk engine."""
    value: float = Field(ge=0, le=1, allow_inf_nan=False)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    factors: dict[str, float]
    explanation: str


class PrivacyAssessment(Evidence):
    assessment_id: UUID
    request_id: UUID
    organization_id: UUID
    assessed_at: AwareDatetime
    config_version: str
    detector_version: str
    outcome: Outcome
    classification: Classification
    purpose: str
    items: tuple[ItemAssessment, ...]
    risk: PrivacyRisk
    recommendations: tuple[str, ...]
    requires_review: bool
    review_reasons: tuple[str, ...]
    explanation: str

    def report_metadata(self) -> dict:
        return {
            "assessment_id": str(self.assessment_id),
            "request_id": str(self.request_id),
            "organization_id": str(self.organization_id),
            "outcome": self.outcome,
            "classification": self.classification,
            "config_version": self.config_version,
            "detector_version": self.detector_version,
            "entity_total": sum(i.entity_count for i in self.items),
            "residual_total": sum(i.residual_entity_count for i in self.items),
            "requires_review": self.requires_review,
            "risk": {"value": self.risk.value, "confidence": self.risk.confidence},
        }


class EngineConfig(Evidence):
    """Versioned privacy-engine configuration."""
    version: str = Field(min_length=1, max_length=64)
    policy_version: str = Field(default="privacy-policy-1.0.0", max_length=64)
    min_entity_confidence: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    review_threshold: float = Field(default=0.75, ge=0, le=1, allow_inf_nan=False)
    fail_on_residual: bool = True
    max_text_length: int = Field(default=65536, ge=1, le=1048576)
    history_limit: int = Field(default=256, ge=1, le=4096)
    timeout_seconds: float = Field(default=5.0, gt=0, le=30, allow_inf_nan=False)


class ConfigReviewer(Protocol):
    async def approved(self, review_ref: UUID, previous: EngineConfig, proposed: EngineConfig) -> bool: ...


@dataclass(frozen=True)
class PrivacyPorts:
    identify: Callable[[str], Awaitable[Identity]]
    publish: Callable[[Event], Awaitable[None]]


class PrivacyPolicyView:
    """Typed view over privacy_policy.yaml; constraints, never grants."""

    def __init__(self, policy: dict):
        self._policy = policy
        self.version = str(policy.get("version", "unknown"))
        self.data_classes = policy.get("data_classes", {})
        self.purposes = policy.get("purposes", {})

    def handling_floor(self, data_class: str) -> str:
        handling = self.data_classes.get(data_class, {}).get("handling", "deny_by_default")
        return _HANDLING_TO_CLASS.get(handling, "RESTRICTED")

    def purpose_allows(self, purpose: str, classification: Classification) -> bool:
        spec = self.purposes.get(purpose)
        if spec is None:
            return False  # unknown purpose -> fail closed
        if classification == "UNKNOWN":
            return False
        return classification in {c.upper() for c in spec.get("allowed_classes", [])}


def _max_class(*classes: str) -> Classification:
    return max(classes, key=lambda c: _CLASS_RANK[c])


class PrivacyEngine:
    """Coordinates detection, classification, redaction and risk evidence."""

    def __init__(self, ports: PrivacyPorts, detector: PiiDetector,
                 redactor: DataRedactor, policy: PrivacyPolicyView,
                 config: EngineConfig | None = None,
                 pseudonymizer: HmacPseudonymizer | None = None,
                 reviewer: ConfigReviewer | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports = ports
        self.detector = detector
        self.redactor = redactor
        self.policy = policy
        self.config = EngineConfig.model_validate(config or EngineConfig(version="privacy-v1"))
        self.pseudonymizer = pseudonymizer
        self.reviewer = reviewer
        self.clock = clock
        self._history: OrderedDict[tuple[UUID, UUID], PrivacyAssessment] = OrderedDict()
        self._active_config = self.config
        self._consecutive_failures = 0
        self._assessments = 0

    # ---------------- configuration lifecycle ----------------

    async def activate(self, proposed: EngineConfig, review_ref: UUID) -> None:
        proposed = EngineConfig.model_validate(proposed.model_dump())
        if proposed.version == self._active_config.version:
            raise ValueError("configuration_version_unchanged")
        if self.reviewer is None or await self.reviewer.approved(
                review_ref, self._active_config, proposed) is not True:
            raise PermissionError("privacy_config_review_required")
        self._active_config = proposed
        self.config = proposed

    # ---------------- health ----------------

    def health(self) -> dict:
        failures = self._consecutive_failures
        status = "unavailable" if failures >= 3 else "degraded" if failures else "healthy"
        return {"status": status, "consecutive_failures": failures,
                "assessments": self._assessments, "config_version": self._active_config.version,
                "detector_version": self.detector.model_version}

    # ---------------- core assessment ----------------

    def _detect_item(self, item: PrivacyItem) -> tuple[DetectionReport | None, str | None]:
        try:
            report = self.detector.detect(item.text, language=item.language)
            return report, None
        except Exception:
            return None, "detector_unavailable"

    def _classify_item(self, item: PrivacyItem, detection: DetectionReport | None) -> Classification:
        floors = []
        if detection is not None:
            for entity in detection.entities:
                floors.append(self.policy.handling_floor(DATA_CLASS_SAFE(entity.data_class)))
        if item.declared_class:
            return _max_class(item.declared_class, *floors)
        return _max_class(*floors) if floors else "UNKNOWN"

    def _recommendations(self, request: PrivacyRequest, items: list[ItemAssessment],
                         classification: Classification) -> tuple[str, ...]:
        recs = []
        if classification in {"CONFIDENTIAL", "RESTRICTED"}:
            recs.append("apply_data_minimization")
        if request.mode == "assess" and any(i.entity_count for i in items):
            recs.append("consider_redact_mode")
        if any(i.residual_entity_count for i in items):
            recs.append("residual_sensitive_information_review")
        if classification == "RESTRICTED":
            recs.append("restricted_handling_review")
        if not recs:
            recs.append("none")
        return tuple(recs)

    def _risk(self, outcome: Outcome, items: list[ItemAssessment],
              classification: Classification) -> PrivacyRisk:
        entity_total = sum(i.entity_count for i in items)
        residual = sum(i.residual_entity_count for i in items)
        restricted = sum(1 for i in items if i.classification == "RESTRICTED")
        review = sum(1 for i in items if i.review_flagged)
        # Heuristic privacy-risk mass; feeds Observation for central scoring.
        value = min(1.0, 0.15 * restricted + 0.08 * review + 0.05 * residual
                    + 0.04 * min(entity_total, 10)
                    + {"PUBLIC": 0.0, "INTERNAL": 0.1, "CONFIDENTIAL": 0.3,
                       "RESTRICTED": 0.6, "UNKNOWN": 0.7}[classification]
                    + {"NO_SENSITIVE_DATA_DETECTED": 0.0, "REDACTION_REQUIRED": 0.2,
                       "HUMAN_REVIEW_REQUIRED": 0.4, "PROCESSING_RESTRICTED": 0.8,
                       "UNKNOWN": 0.9}[outcome])
        confidence = 0.9 if outcome != "UNKNOWN" else 0.2
        factors = {
            "restricted_items": float(restricted), "review_items": float(review),
            "residual_entities": float(residual), "entities": float(entity_total),
            "classification_rank": float(_CLASS_RANK[classification]),
            "outcome_severity": float({"NO_SENSITIVE_DATA_DETECTED": 0.0,
                "REDACTION_REQUIRED": 0.25, "HUMAN_REVIEW_REQUIRED": 0.5,
                "PROCESSING_RESTRICTED": 0.9, "UNKNOWN": 1.0}[outcome]),
        }
        explanation = (f"privacy risk {value:.2f} from {entity_total} entities, "
                       f"{restricted} restricted-class items, outcome {outcome}; "
                       "heuristic estimate, not a calibrated probability")
        return PrivacyRisk(value=value, confidence=confidence, factors=factors,
                           explanation=explanation)

    async def assess(self, request: PrivacyRequest, credential: str) -> PrivacyAssessment:
        request = PrivacyRequest.model_validate(request)
        config = self._active_config
        assessment_id = uuid4()
        identity = None
        outcome: Outcome = "UNKNOWN"
        items: list[ItemAssessment] = []
        try:
            async with asyncio.timeout(config.timeout_seconds):
                identity = Identity.model_validate(await self.ports.identify(credential))
                if identity.agent_ref != request.agent_ref:
                    raise PermissionError("privacy_identity_mismatch")
                # Privacy context validation: bounded, well-formed request.
                if any(len(i.text) > config.max_text_length for i in request.items):
                    raise ValueError("item_too_long")
                processed = []
                for item in request.items:
                    detection, error = self._detect_item(item)
                    if error:
                        processed.append((item, None, "detector_unavailable"))
                        continue
                    processed.append((item, detection, None))
                # Redaction workflow (only in redact mode; assess mode reports only).
                detector_failed = any(error for _, _, error in processed)
                for item, detection, error in processed:
                    classification = ("UNKNOWN" if error else
                                      self._classify_item(item, detection))
                    entity_count = len(detection.entities) if detection else 0
                    counts_type = dict(detection.signals.counts_by_type) if detection else {}
                    counts_class = dict(detection.signals.counts_by_class) if detection else {}
                    purpose = item.purpose or request.purpose
                    purpose_allowed = self.policy.purpose_allows(purpose, classification)
                    residual_count = 0
                    review_flagged = False
                    redaction_meta = None
                    output_sha = None
                    if detection is not None and request.mode == "redact" and entity_count:
                        try:
                            result: RedactionResult = self.redactor.redact_text(
                                item.text, language=item.language)
                            residual_count = result.residual.entity_count
                            review_flagged = result.requires_review
                            redaction_meta = result.report_metadata()
                            output_sha = result.output_sha256
                        except Exception:
                            review_flagged = True
                            redaction_meta = {"status": "redaction_failed"}
                    elif detection is not None and entity_count:
                        review_flagged = any(
                            e.confidence < config.review_threshold for e in detection.entities)
                    items.append(ItemAssessment(
                        item_ref=item.item_ref, classification=classification,
                        entity_count=entity_count, counts_by_type=counts_type,
                        counts_by_class=counts_class, residual_entity_count=residual_count,
                        review_flagged=review_flagged, purpose_allowed=purpose_allowed,
                        redaction=redaction_meta, text_sha256=sha256(item.text.encode()).hexdigest(),
                        output_sha256=output_sha))
                # Outcome resolution — fail closed, never silently approve.
                outcome = "UNKNOWN" if detector_failed else self._resolve_outcome(items, request)
                self._consecutive_failures = self._consecutive_failures + 1 if detector_failed else 0
        except TimeoutError:
            outcome = "UNKNOWN"
        except asyncio.CancelledError:
            raise
        except PermissionError:
            outcome = "PROCESSING_RESTRICTED"
        except Exception:
            outcome = "UNKNOWN"
            self._consecutive_failures += 1
        self._assessments += 1
        risk = self._risk(outcome, items, _max_class(*(i.classification for i in items), "PUBLIC"))
        recommendations = self._recommendations(request, items,
            _max_class(*(i.classification for i in items), "PUBLIC"))
        review_reasons = []
        if outcome == "HUMAN_REVIEW_REQUIRED":
            review_reasons.append("low_confidence_or_residual_entities")
        if outcome == "PROCESSING_RESTRICTED":
            review_reasons.append("restricted_class_or_denied_purpose")
        if outcome == "UNKNOWN":
            review_reasons.append("assessment_incomplete")
        classification = _max_class(*(i.classification for i in items), "PUBLIC") if items else "UNKNOWN"
        assessment = PrivacyAssessment(
            assessment_id=assessment_id, request_id=request.request_id,
            organization_id=identity.organization_id if identity else uuid4(),
            assessed_at=self.clock(), config_version=config.version,
            detector_version=self.detector.model_version, outcome=outcome,
            classification=classification, purpose=request.purpose, items=tuple(items),
            risk=risk, recommendations=recommendations,
            requires_review=outcome in {"HUMAN_REVIEW_REQUIRED", "PROCESSING_RESTRICTED"},
            review_reasons=tuple(review_reasons),
            explanation=self._explain(outcome, classification, items, risk))
        if identity is not None:
            self._history[(identity.organization_id, assessment_id)] = assessment
            while len(self._history) > config.history_limit:
                self._history.popitem(last=False)
            try:
                async with asyncio.timeout(config.timeout_seconds):
                    await self.ports.publish(Event(
                        organization_id=identity.organization_id,
                        correlation_id=request.request_id, subject_ref=assessment_id,
                        occurred_at=self.clock(), producer="privacy",
                        kind=Kind.PRIVACY_ASSESSED if outcome != "UNKNOWN"
                        else Kind.PRIVACY_BLOCKED))
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # event failure must not alter the assessment
        return assessment

    def _resolve_outcome(self, items: list[ItemAssessment], request: PrivacyRequest) -> Outcome:
        if not items:
            return "UNKNOWN"
        classes = [i.classification for i in items]
        if all(c == "UNKNOWN" for c in classes):
            return "UNKNOWN"
        # Credentials/never-store classes restrict processing outright.
        if any(i.counts_by_class.get("credentials_secrets") for i in items):
            return "PROCESSING_RESTRICTED"
        # Purpose binding: any item whose effective class the purpose forbids.
        if any(not i.purpose_allowed for i in items):
            return "PROCESSING_RESTRICTED"
        if any(i.residual_entity_count for i in items):
            return "HUMAN_REVIEW_REQUIRED"
        if any(i.review_flagged for i in items):
            return "HUMAN_REVIEW_REQUIRED"
        if any(i.entity_count for i in items):
            return "REDACTION_REQUIRED"
        return "NO_SENSITIVE_DATA_DETECTED"

    @staticmethod
    def _explain(outcome, classification, items, risk) -> str:
        entities = sum(i.entity_count for i in items)
        return (f"Outcome {outcome}: {entities} sensitive entities across "
                f"{len(items)} item(s), highest classification {classification}, "
                f"heuristic privacy risk {risk.value:.2f}. Assessment is evidence "
                "for independent policy; it does not authorize processing.")

    # ---------------- risk bridge ----------------

    def risk_observation(self, assessment: PrivacyAssessment) -> Observation:
        """Bridge into Codex Astra's central risk contract (Signals.privacy)."""
        return Observation(available=True, value=assessment.risk.value * 100,
                           scale="percent", confidence=assessment.risk.confidence,
                           observed_at=assessment.assessed_at)

    def risk_signals(self, assessment: PrivacyAssessment) -> Signals:
        return Signals(privacy=self.risk_observation(assessment))

    def central_risk(self, assessment: PrivacyAssessment) -> object:
        """Score this assessment through backend.core.risk_engine.score with
        only the privacy factor present; other factors report missing."""
        return risk_score(self.risk_signals(assessment), ScoringConfig(), assessment.assessed_at)

    # ---------------- history ----------------

    async def history(self, credential: str, assessment_id: UUID) -> PrivacyAssessment | None:
        async with asyncio.timeout(self._active_config.timeout_seconds):
            try:
                identity = Identity.model_validate(await self.ports.identify(credential))
            except Exception:
                return None
            return self._history.get((identity.organization_id, assessment_id))

    async def assess_batch(self, requests: list[PrivacyRequest], credential: str
                           ) -> tuple[PrivacyAssessment, ...]:
        items = tuple(PrivacyRequest.model_validate(r) for r in requests)
        if not items or len(items) > 64:
            raise ValueError("invalid_batch")
        return tuple([await self.assess(r, credential) for r in items])


def DATA_CLASS_SAFE(data_class: str) -> str:
    return data_class if data_class in _DATA_TO_CLASS else "restricted_pii"
