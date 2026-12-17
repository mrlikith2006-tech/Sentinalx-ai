import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import Enum
from hashlib import sha256
from hmac import compare_digest
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Check, Evidence, Identity

from .contracts import Document
from .document_validator import ParserLimits, ValidationReport, validate_document


class DocumentState(str, Enum):
    REGISTERED = "REGISTERED"
    PENDING_VALIDATION = "PENDING_VALIDATION"
    VERIFIED = "VERIFIED"
    QUARANTINED = "QUARANTINED"
    REJECTED = "REJECTED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class Registration(Evidence):
    source_ref: UUID
    document_ref: UUID
    filename: str = Field(min_length=1, max_length=128)
    provenance_ref: UUID
    expires_at: AwareDatetime
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class DocumentRecord(Evidence):
    organization_id: UUID
    document_ref: UUID
    source_ref: UUID
    provenance_ref: UUID
    version: int
    state: DocumentState
    registered_by: UUID
    registered_at: AwareDatetime
    expires_at: AwareDatetime
    raw_sha256: str
    previous_sha256: str | None = None
    changed: bool = False
    duplicate_of: UUID | None = None
    report: ValidationReport | None = None
    reviewer_ref: UUID | None = None
    reviewed_at: AwareDatetime | None = None
    trust_basis: str = "unreviewed"


class IntegrityEvent(Evidence):
    event_id: UUID
    correlation_id: UUID
    organization_id: UUID
    document_ref: UUID
    version: int
    state: DocumentState
    occurred_at: AwareDatetime
    code: str


class IntegrityError(Exception):
    """Stable code only; never expose parser exception text or document bytes."""


class DocumentIntegrityService:
    """In-memory owner service. Trusted injected ports verify identity/human review.

    Events use an internal contract: no new frozen backend event kinds are added.
    A transition is committed only after its event sink acknowledges publication.
    """
    def __init__(self, *, identify: Callable[[str], Awaitable[Identity]],
                 authorize: Callable[[Identity, str, UUID], Awaitable[Check]],
                 verify_human: Callable[[str], Awaitable[Identity]],
                 publish: Callable[[IntegrityEvent], Awaitable[None]],
                 limits: ParserLimits | None = None, timeout: float = 3.0,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        if not 0 < timeout <= 30:
            raise ValueError("invalid_timeout")
        self.identify, self.authorize, self.verify_human, self.publish = identify, authorize, verify_human, publish
        self.limits, self.timeout, self.clock = limits or ParserLimits(), timeout, clock
        self._records: dict[tuple[UUID, UUID], list[DocumentRecord]] = {}
        self._registrations: dict[tuple[UUID, UUID, int], Registration] = {}
        self._lock = asyncio.Lock()

    async def _call(self, callback, *args):
        try:
            async with asyncio.timeout(self.timeout):
                return await callback(*args)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise IntegrityError("service_unavailable") from None

    async def _actor(self, credential, action, reference, human=False):
        actor = Identity.model_validate(await self._call(self.verify_human if human else self.identify, credential))
        check = Check.model_validate(await self._call(self.authorize, actor, action, reference))
        if not check.permitted:
            raise IntegrityError("access_denied")
        return actor

    def _current(self, actor, reference):
        versions = self._records.get((actor.organization_id, reference))
        if not versions:
            raise IntegrityError("not_found")
        return versions[-1]

    async def _commit(self, record, correlation_id, code, new=False):
        event = IntegrityEvent(event_id=uuid4(), correlation_id=correlation_id, organization_id=record.organization_id,
                               document_ref=record.document_ref, version=record.version, state=record.state,
                               occurred_at=self.clock(), code=code)
        await self._call(self.publish, event)
        key = (record.organization_id, record.document_ref)
        if new:
            self._records.setdefault(key, []).append(record)
        else:
            self._records[key][-1] = record
        return record

    async def register(self, credential: str, registration: Registration, data: bytes, correlation_id: UUID) -> DocumentRecord:
        registration = Registration.model_validate(registration)
        if not isinstance(data, bytes) or not 0 < len(data) <= self.limits.max_bytes:
            raise IntegrityError("size_limit")
        actor = await self._actor(credential, "documents.register", registration.source_ref)
        grant = Check.model_validate(await self._call(self.authorize, actor, "documents.write", registration.document_ref))
        if not grant.permitted:
            raise IntegrityError("access_denied")
        async with self._lock:
            now = self.clock()
            if registration.expires_at <= now:
                raise IntegrityError("invalid_expiry")
            prior = self._records.get((actor.organization_id, registration.document_ref), [])
            digest = sha256(data).hexdigest()
            duplicate = next((r.document_ref for (org, _), versions in self._records.items() if org == actor.organization_id for r in versions if r.raw_sha256 == digest), None)
            record = DocumentRecord(organization_id=actor.organization_id, document_ref=registration.document_ref,
                source_ref=registration.source_ref, provenance_ref=registration.provenance_ref, version=len(prior)+1,
                state=DocumentState.REGISTERED, registered_by=actor.agent_ref, registered_at=now,
                expires_at=registration.expires_at, raw_sha256=digest,
                previous_sha256=prior[-1].raw_sha256 if prior else None,
                changed=bool(prior and prior[-1].raw_sha256 != digest), duplicate_of=duplicate)
            await self._commit(record, correlation_id, "registered", new=True)
            self._registrations[(actor.organization_id, record.document_ref, record.version)] = registration
            return record

    async def validate(self, credential: str, reference: UUID, data: bytes, correlation_id: UUID) -> DocumentRecord:
        actor = await self._actor(credential, "documents.validate", reference)
        async with self._lock:
            record = self._current(actor, reference)
            if record.state not in {DocumentState.REGISTERED, DocumentState.QUARANTINED}:
                raise IntegrityError("invalid_transition")
            if self.clock() >= record.expires_at:
                return await self._commit(record.model_copy(update={"state": DocumentState.EXPIRED}), correlation_id, "expired")
            registration = self._registrations[(actor.organization_id, reference, record.version)]
            if not isinstance(data, bytes) or len(data) > self.limits.max_bytes:
                raise IntegrityError("size_limit")
            if sha256(data).hexdigest() != record.raw_sha256 or (registration.expected_sha256 and registration.expected_sha256 != record.raw_sha256):
                return await self._commit(record.model_copy(update={"state": DocumentState.QUARANTINED}), correlation_id, "integrity_mismatch")
            record = await self._commit(record.model_copy(update={"state": DocumentState.PENDING_VALIDATION}), correlation_id, "validation_started")
            report, _ = await asyncio.to_thread(validate_document, registration.filename, data, self.limits)
            # Text is deliberately not retained by this metadata service.
            state = DocumentState.PENDING_VALIDATION if report.valid else DocumentState.QUARANTINED
            if self.clock() >= record.expires_at:
                state = DocumentState.EXPIRED
            return await self._commit(record.model_copy(update={"report": report, "state": state}), correlation_id, report.code)

    async def review(self, credential: str, reference: UUID, correlation_id: UUID, *, approve: bool,
                     expected_version: int, expected_sha256: str) -> DocumentRecord:
        if type(approve) is not bool:
            raise IntegrityError("invalid_review")
        actor = await self._actor(credential, "documents.review", reference, human=True)
        async with self._lock:
            record = self._current(actor, reference)
            if record.version != expected_version or record.raw_sha256 != expected_sha256:
                raise IntegrityError("stale_review")
            if actor.agent_ref == record.registered_by:
                raise IntegrityError("self_review_denied")
            if record.state != DocumentState.PENDING_VALIDATION or not record.report or not record.report.valid:
                raise IntegrityError("invalid_transition")
            if self.clock() >= record.expires_at:
                return await self._commit(record.model_copy(update={"state": DocumentState.EXPIRED}), correlation_id, "expired")
            return await self._commit(record.model_copy(update={"state": DocumentState.VERIFIED if approve else DocumentState.REJECTED,
                "reviewer_ref": actor.agent_ref, "reviewed_at": self.clock(), "trust_basis": "human_reviewed" if approve else "rejected"}), correlation_id, "reviewed")

    async def restrict(self, credential: str, reference: UUID, correlation_id: UUID, *, state: DocumentState) -> DocumentRecord:
        if state not in {DocumentState.QUARANTINED, DocumentState.REVOKED}:
            raise IntegrityError("invalid_transition")
        actor = await self._actor(credential, "documents.restrict", reference)
        async with self._lock:
            record = self._current(actor, reference)
            if record.state in {DocumentState.REJECTED, DocumentState.REVOKED, DocumentState.EXPIRED}:
                raise IntegrityError("invalid_transition")
            return await self._commit(record.model_copy(update={"state": state, "reviewer_ref": None, "reviewed_at": None, "trust_basis": "unreviewed", "report": None}), correlation_id, "restricted")

    async def history(self, credential: str, reference: UUID, correlation_id: UUID) -> tuple[DocumentRecord, ...]:
        actor = await self._actor(credential, "documents.read", reference)
        async with self._lock:
            record = self._current(actor, reference)
            if self.clock() >= record.expires_at and record.state not in {DocumentState.REVOKED, DocumentState.REJECTED, DocumentState.EXPIRED}:
                await self._commit(record.model_copy(update={"state": DocumentState.EXPIRED}), correlation_id, "expired")
            return tuple(self._records[(actor.organization_id, reference)])

    async def assess(self, credential: str, reference: UUID, data: bytes, correlation_id: UUID) -> DocumentRecord:
        """Only the current, unexpired, reviewed version can clear integrity."""
        actor = await self._actor(credential, "documents.read", reference)
        async with self._lock:
            record = self._current(actor, reference)
            if record.state != DocumentState.VERIFIED:
                raise IntegrityError("document_not_verified")
            if self.clock() >= record.expires_at:
                return await self._commit(record.model_copy(update={"state": DocumentState.EXPIRED}), correlation_id, "expired")
            if not isinstance(data, bytes) or len(data) > self.limits.max_bytes:
                raise IntegrityError("size_limit")
            if not compare_digest(sha256(data).hexdigest(), record.raw_sha256):
                return await self._commit(record.model_copy(update={"state": DocumentState.QUARANTINED,
                    "trust_basis": "unreviewed", "reviewer_ref": None, "reviewed_at": None}), correlation_id, "content_changed")
            await self._commit(record, correlation_id, "integrity_consistent")
            return record


def intact(document: Document, registered_digest: str | None) -> bool:
    """Digest must match an independently registered manifest, not only the hit."""
    actual = sha256(document.text.encode("utf-8")).hexdigest()
    return registered_digest is not None and compare_digest(actual, registered_digest) and compare_digest(actual, document.digest)
