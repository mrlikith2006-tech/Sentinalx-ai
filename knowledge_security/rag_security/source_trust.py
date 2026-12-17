import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from fractions import Fraction
from hashlib import sha256
from typing import Annotated, Literal, get_args
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.contracts.gateway import Check, Identity
from backend.contracts.security_events import Event, Kind
from backend.core.risk_engine import Observation, Signals

from .contracts import Document, Source


class TrustSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True,
                              allow_inf_nan=False, revalidate_instances="always")


Unit = Annotated[float, Field(ge=0, le=1)]
FactorName = Literal["provenance", "verification", "integrity", "freshness", "reliability", "consistency"]
TrustClass = Literal["VERIFIED", "TRUSTED", "LIMITED", "UNVERIFIED", "RESTRICTED", "UNKNOWN"]


class FactorEvidence(TrustSchema):
    evidence_ref: UUID
    value: Unit
    confidence: Unit
    observed_at: AwareDatetime


class SourceMetadata(TrustSchema):
    source_ref: UUID
    publisher_ref: UUID
    provenance_ref: UUID
    display_name: str = Field(min_length=1, max_length=128)
    revision_ref: UUID
    content_updated_at: AwareDatetime | None = None
    verification_status: Literal["unverified", "verified", "failed"] = "unverified"
    verification: FactorEvidence | None = None
    provenance: FactorEvidence | None = None
    integrity: FactorEvidence | None = None
    consistency: FactorEvidence | None = None

    @model_validator(mode="after")
    def verification_matches(self):
        if self.verification_status == "unverified":
            if self.verification is not None:
                raise ValueError("unverified source cannot carry verification evidence")
        elif self.verification is None or self.verification.value != (1.0 if self.verification_status == "verified" else 0.0):
            raise ValueError("verification evidence must match status")
        return self


class TrustWeights(TrustSchema):
    provenance: int = Field(default=20, ge=1, le=100)
    verification: int = Field(default=20, ge=1, le=100)
    integrity: int = Field(default=25, ge=1, le=100)
    freshness: int = Field(default=10, ge=1, le=100)
    reliability: int = Field(default=15, ge=1, le=100)
    consistency: int = Field(default=10, ge=1, le=100)


class TrustConfig(TrustSchema):
    version: int = Field(default=1, ge=1)
    weights: TrustWeights = TrustWeights()
    minimum_coverage: Unit = 0.6
    limited: Unit = 0.5
    trusted: Unit = 0.75
    verified: Unit = 0.9
    evidence_ttl_seconds: int = Field(default=300, ge=1, le=86400)
    freshness_seconds: int = Field(default=2_592_000, ge=1, le=31_536_000)

    @model_validator(mode="after")
    def ordered(self):
        if not 0 < self.minimum_coverage <= 1 or not 0 < self.limited < self.trusted < self.verified <= 1:
            raise ValueError("invalid thresholds")
        return self


class HumanAdjustment(TrustSchema):
    reviewer_ref: UUID
    review_ref: UUID
    reviewed_at: AwareDatetime
    expires_at: AwareDatetime
    reliability: Unit
    delta: float = Field(ge=-0.2, le=0.2)
    source_version: int = Field(ge=1)


class SourceSnapshot(TrustSchema):
    organization_id: UUID
    version: int = Field(ge=1)
    registered_by: UUID
    registered_at: AwareDatetime
    metadata: SourceMetadata
    state: Literal["active", "suspended", "revoked"] = "active"
    adjustment: HumanAdjustment | None = None


class TrustFactor(TrustSchema):
    name: FactorName
    status: Literal["used", "missing", "stale", "future", "zero_confidence"]
    value: Unit | None
    effective_weight: float
    contribution: Unit | None = None


class TrustChangeObservation(TrustSchema):
    assessment_id: UUID
    organization_id: UUID
    changed_ref: UUID
    assessed_at: AwareDatetime
    # A change notification is not a numeric trust assessment or permission grant.
    status: Literal["changed"] = "changed"


class TrustAssessment(TrustSchema):
    assessment_id: UUID
    source: SourceSnapshot
    assessed_at: AwareDatetime
    config: TrustConfig
    classification: TrustClass
    score: Unit | None
    confidence: Unit
    factors: tuple[TrustFactor, ...]
    adjustment_applied: float = 0.0

    def observation(self) -> Observation:
        """Standard shape only; no source-trust slot exists in central Signals."""
        if self.score is None or self.confidence == 0:
            return Observation(available=False)
        return Observation(available=True, value=self.score, confidence=self.confidence, observed_at=self.assessed_at)

    def integrity_signals(self) -> Signals:
        """Export genuine integrity evidence only. Never substitute reputation."""
        evidence = self.source.metadata.integrity
        factor = next(f for f in self.factors if f.name == "integrity")
        if self.source.state != "active" or evidence is None or factor.status != "used":
            return Signals(rag_integrity=Observation(available=False))
        return Signals(rag_integrity=Observation(available=True, value=evidence.value,
                       confidence=evidence.confidence, observed_at=evidence.observed_at))


def assess_source(source: SourceSnapshot, config: TrustConfig, as_of: datetime) -> TrustAssessment:
    """Deterministic experimental baseline. Confidence is evidence coverage."""
    source = SourceSnapshot.model_validate(source)
    config = TrustConfig.model_validate(config)
    if as_of.utcoffset() is None:
        raise ValueError("timezone required")
    as_of = as_of.astimezone(UTC)
    metadata = source.metadata
    adjustment = source.adjustment
    reviewed = adjustment is not None and adjustment.source_version == source.version and adjustment.reviewed_at <= as_of < adjustment.expires_at
    weights = config.weights.model_dump()
    effective = Fraction(0)
    numerator = Fraction(0)
    factors = []
    terms = []
    for name in get_args(FactorName):
        evidence = getattr(metadata, name, None)
        if name == "freshness" and metadata.content_updated_at is not None:
            age = (as_of - metadata.content_updated_at).total_seconds()
            evidence = FactorEvidence(evidence_ref=metadata.revision_ref,
                value=max(0.0, 1.0 - max(0.0, age) / config.freshness_seconds), confidence=1.0,
                observed_at=metadata.content_updated_at if age < 0 else as_of)
        if name == "reliability" and reviewed:
            evidence = FactorEvidence(evidence_ref=adjustment.review_ref, value=adjustment.reliability,
                                      confidence=1.0, observed_at=adjustment.reviewed_at)
        status = "missing"
        mass = term = Fraction(0)
        if evidence is not None:
            age = (as_of - evidence.observed_at).total_seconds()
            if age < 0:
                status = "future"
            elif name not in {"freshness", "reliability"} and age > config.evidence_ttl_seconds:
                status = "stale"
            elif evidence.confidence == 0:
                status = "zero_confidence"
            else:
                status = "used"
                mass = weights[name] * Fraction(str(evidence.confidence))
                term = mass * Fraction(str(evidence.value))
        effective += mass
        numerator += term
        terms.append(term)
        factors.append(TrustFactor(name=name, status=status, value=evidence.value if evidence else None, effective_weight=float(mass)))
    coverage = effective / sum(weights.values())
    restricted = source.state != "active" or any(f.name in {"integrity", "verification"} and f.status == "used" and f.value == 0 for f in factors)
    value = None
    applied = 0.0
    classification = "UNKNOWN"
    if restricted:
        classification = "RESTRICTED"
        # Restriction is a lifecycle/evidence status, not an invented score.
    elif coverage >= Fraction(str(config.minimum_coverage)):
        baseline = numerator / effective
        delta = Fraction(str(adjustment.delta)) if reviewed else Fraction(0)
        final = min(Fraction(1), max(Fraction(0), baseline + delta))
        value, applied = float(final), float(final - baseline)
        classification = "UNVERIFIED"
        if final >= Fraction(str(config.limited)):
            classification = "LIMITED"
        if final >= Fraction(str(config.trusted)):
            classification = "TRUSTED"
        if final >= Fraction(str(config.verified)) and reviewed and any(f.name == "verification" and f.status == "used" and f.value == 1 for f in factors):
            classification = "VERIFIED"
        factors = [f.model_copy(update={"contribution": float(t / effective)}) for f, t in zip(factors, terms)]
    return TrustAssessment(assessment_id=uuid4(), source=source, assessed_at=as_of, config=config,
                           classification=classification, score=value, confidence=float(coverage),
                           factors=tuple(factors), adjustment_applied=applied)


def review_digest(action: str, payload: dict) -> str:
    """Exact canonical review binding; no display names enter audit events."""
    return sha256(json.dumps({"action": action, "payload": payload}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class SourceTrustService:
    """In-memory reference service, not deployment wiring or durable audit storage.

    identify/authorize are independent ports. review(credential, review_ref, digest)
    must authenticate a human and verify approval of that exact proposed operation.
    """
    def __init__(self, *, identify: Callable[[str], Awaitable[Identity]],
                 authorize: Callable[[Identity, str, UUID], Awaitable[Check]],
                 review: Callable[[str, UUID, str], Awaitable[Identity]],
                 publish: Callable[[Event], Awaitable[None]], timeout: float = 3.0,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        if not 0 < timeout <= 30:
            raise ValueError("invalid_timeout")
        self.identify, self.authorize, self.review, self.publish = identify, authorize, review, publish
        self.timeout, self.clock = timeout, clock
        self._sources = {}
        self._assessments = {}
        self._configs = {}
        self._reviews = set()
        self._changes = []
        self._lock = asyncio.Lock()

    async def _call(self, callback, *args):
        try:
            async with asyncio.timeout(self.timeout):
                return await callback(*args)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise RuntimeError("trust_service_unavailable") from None

    async def _actor(self, credential, action, reference):
        identity = Identity.model_validate(await self._call(self.identify, credential))
        check = Check.model_validate(await self._call(self.authorize, identity, action, reference))
        if not check.permitted:
            raise PermissionError("trust_access_denied")
        return identity

    def _current(self, identity, source_ref):
        history = self._sources.get((identity.organization_id, source_ref))
        if not history:
            raise LookupError("source_not_found")
        return history[-1]

    async def _event(self, identity, subject, correlation_id, *, assessment=False):
        change = None if assessment else TrustChangeObservation(assessment_id=uuid4(),
            organization_id=identity.organization_id, changed_ref=subject, assessed_at=self.clock())
        await self._call(self.publish, Event(organization_id=identity.organization_id, correlation_id=correlation_id,
            subject_ref=subject if change is None else change.assessment_id,
            occurred_at=self.clock(), kind=Kind.RISK_UPDATED, producer="rag"))
        if change is not None:
            self._changes.append(change)

    async def register(self, credential, metadata: SourceMetadata, correlation_id: UUID):
        metadata = SourceMetadata.model_validate(metadata)
        identity = await self._actor(credential, "sources.register", metadata.source_ref)
        async with self._lock:
            key = (identity.organization_id, metadata.source_ref)
            previous = self._sources.get(key, [])
            if previous and previous[-1].state != "active":
                raise ValueError("restricted_source")
            if previous and previous[-1].metadata.revision_ref == metadata.revision_ref:
                raise ValueError("revision_reused")
            if previous and previous[-1].metadata.publisher_ref != metadata.publisher_ref:
                metadata = metadata.model_copy(update={"verification_status": "unverified", "verification": None,
                    "consistency": FactorEvidence(evidence_ref=metadata.revision_ref, value=0.0, confidence=1.0, observed_at=self.clock())})
            source = SourceSnapshot(organization_id=identity.organization_id, version=len(previous)+1,
                registered_by=identity.agent_ref, registered_at=self.clock(), metadata=metadata)
            await self._event(identity, metadata.source_ref, correlation_id)
            self._sources.setdefault(key, []).append(source)
            return source

    async def restrict(self, credential, source_ref, correlation_id, *, state: Literal["suspended", "revoked"]):
        if state not in {"suspended", "revoked"}:
            raise ValueError("invalid_state")
        identity = await self._actor(credential, "sources.restrict", source_ref)
        async with self._lock:
            old = self._current(identity, source_ref)
            if old.state == "revoked":
                raise ValueError("source_revoked")
            new = old.model_copy(update={"version": old.version+1, "state": state, "adjustment": None})
            await self._event(identity, source_ref, correlation_id)
            self._sources[(identity.organization_id, source_ref)].append(new)
            return new

    async def adjust(self, credential, source_ref, correlation_id, *, expected_version: int,
                     review_ref: UUID, reliability: float, delta: float, expires_at: datetime):
        identity = await self._actor(credential, "sources.adjust", source_ref)
        async with self._lock:
            old = self._current(identity, source_ref)
            if old.version != expected_version or old.state != "active":
                raise ValueError("stale_or_restricted_source")
            proposed = HumanAdjustment(reviewer_ref=identity.agent_ref, review_ref=review_ref, reviewed_at=self.clock(),
                expires_at=expires_at, reliability=reliability, delta=delta, source_version=old.version+1)
            if proposed.expires_at <= proposed.reviewed_at:
                raise ValueError("expired_adjustment")
            payload = {"previous": old.model_dump(mode="json"), "reliability": reliability, "delta": delta, "expires_at": expires_at.isoformat()}
            reviewer = await self._human(credential, identity, review_ref, "sources.adjust", payload)
            if reviewer.agent_ref == old.registered_by:
                raise PermissionError("self_review_denied")
            proposed = proposed.model_copy(update={"reviewer_ref": reviewer.agent_ref})
            new = old.model_copy(update={"version": old.version+1, "adjustment": proposed})
            await self._event(identity, source_ref, correlation_id)
            self._reviews.add((identity.organization_id, review_ref))
            self._sources[(identity.organization_id, source_ref)].append(new)
            return new

    async def _human(self, credential, identity, reference, action, payload):
        if (identity.organization_id, reference) in self._reviews:
            raise ValueError("review_replayed")
        reviewer = Identity.model_validate(await self._call(self.review, credential, reference, review_digest(action, payload)))
        if reviewer != identity:
            raise PermissionError("review_identity_mismatch")
        return reviewer

    async def activate_config(self, credential, proposed: TrustConfig, review_ref: UUID, correlation_id: UUID):
        proposed = TrustConfig.model_validate(proposed)
        identity = await self._actor(credential, "sources.config", review_ref)
        async with self._lock:
            history = self._configs.get(identity.organization_id, [TrustConfig()])
            previous = history[-1]
            if proposed.version != previous.version+1:
                raise ValueError("invalid_config_version")
            await self._human(credential, identity, review_ref, "sources.config", {"organization_id": str(identity.organization_id),
                "previous": previous.model_dump(mode="json"), "proposed": proposed.model_dump(mode="json")})
            await self._event(identity, review_ref, correlation_id)
            self._reviews.add((identity.organization_id, review_ref))
            self._configs[identity.organization_id] = [*history, proposed]

    async def assess(self, credential, source_ref, correlation_id):
        identity = await self._actor(credential, "sources.assess", source_ref)
        async with self._lock:
            source = self._current(identity, source_ref)
            config = self._configs.get(identity.organization_id, [TrustConfig()])[-1]
            assessment = assess_source(source, config, self.clock())
            await self._event(identity, assessment.assessment_id, correlation_id, assessment=True)
            self._assessments.setdefault((identity.organization_id, source_ref), []).append(assessment)
            return assessment

    async def history(self, credential, source_ref):
        identity = await self._actor(credential, "sources.read", source_ref)
        async with self._lock:
            self._current(identity, source_ref)
            key = (identity.organization_id, source_ref)
            return tuple(self._sources[key]), tuple(self._assessments.get(key, []))

    async def config_history(self, credential: str, reference: UUID) -> tuple[TrustConfig, ...]:
        identity = await self._actor(credential, "sources.config.read", reference)
        async with self._lock:
            return tuple(self._configs.get(identity.organization_id, [TrustConfig()]))

    async def changes(self, credential: str, reference: UUID) -> tuple[TrustChangeObservation, ...]:
        identity = await self._actor(credential, "sources.events.read", reference)
        async with self._lock:
            return tuple(c for c in self._changes if c.organization_id == identity.organization_id and c.changed_ref == reference)


class SourceRegistry:
    """Owner-provisioned in-memory catalog. Never expose registration to request callers."""
    def __init__(self) -> None:
        self.sources: dict[tuple[UUID, UUID, UUID], Source] = {}
        self.digests: dict[tuple[UUID, UUID, UUID, UUID], str] = {}

    def register(self, source: Source, documents: tuple[Document, ...]) -> None:
        source = Source.model_validate(source)
        for doc in documents:
            Document.model_validate(doc)
            if (doc.organization_id, doc.collection_ref, doc.source_ref) != (source.organization_id, source.collection_ref, source.source_ref):
                raise ValueError("scope_mismatch")
        self.sources[(source.organization_id, source.collection_ref, source.source_ref)] = source
        for doc in documents:
            self.digests[(doc.organization_id, doc.collection_ref, doc.source_ref, doc.document_ref)] = doc.digest

    def source(self, doc: Document) -> Source | None:
        return self.sources.get((doc.organization_id, doc.collection_ref, doc.source_ref))

    def digest(self, doc: Document) -> str | None:
        return self.digests.get((doc.organization_id, doc.collection_ref, doc.source_ref, doc.document_ref))
