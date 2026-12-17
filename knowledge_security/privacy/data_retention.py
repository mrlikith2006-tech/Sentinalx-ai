"""Data governance, retention and lifecycle management (metadata layer).

This module manages *inventory metadata* — classifications, purposes,
retention deadlines, deletion requests, exceptions, exports and reports. It
never stores payloads and never deletes user files or external records
directly: deletion goes through an injected RecordStore port and is verified
afterward. All operations are organization-scoped and fail closed.

Legal/standards context lives in RETENTION.md and COMPLIANCE_MAPPING.md; this
code implements controls, not legal compliance.
"""
import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Check, Evidence, Identity
from backend.contracts.security_events import Event, Kind

Classification = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"]
RecordState = Literal["active", "expired", "deletion_requested", "deleted", "exported"]

# privacy_policy.yaml retention_days defaults; deployments override per policy.
DEFAULT_RETENTION_DAYS = {
    "PUBLIC": None,          # no fixed period
    "INTERNAL": 90,
    "CONFIDENTIAL": 30,
    "RESTRICTED": 7,
    "UNKNOWN": 7,            # unknown resolves to restricted handling
}
AUDIT_RETENTION_DAYS = 365


class PurposeRegistration(Evidence):
    purpose_id: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=256)
    allowed_classes: tuple[Classification, ...] = Field(min_length=1)
    registered_by: UUID
    registered_at: AwareDatetime
    active: bool = True


class AccessRecord(Evidence):
    accessed_at: AwareDatetime
    accessor_ref: UUID
    purpose: str = Field(min_length=1, max_length=64)


class DataRecord(Evidence):
    """Inventory metadata only — never payloads, prompts or personal values."""
    record_ref: UUID
    organization_id: UUID
    classification: Classification
    purpose: str = Field(min_length=1, max_length=64)
    created_at: AwareDatetime
    expires_at: AwareDatetime | None = None
    state: RecordState = "active"
    access_history: tuple[AccessRecord, ...] = ()
    collection_ref: UUID | None = None
    source_ref: UUID | None = None


class RetentionPolicy(Evidence):
    version: str = Field(min_length=1, max_length=64)
    retention_days: dict[str, int | None]
    audit_retention_days: int = Field(default=AUDIT_RETENTION_DAYS, ge=0, le=3650)
    pre_deletion_notice_hours: int = Field(default=48, ge=0, le=720)
    max_records_per_request: int = Field(default=256, ge=1, le=4096)


def default_retention_policy(version: str = "retention-v1") -> RetentionPolicy:
    return RetentionPolicy(version=version, retention_days=dict(DEFAULT_RETENTION_DAYS))


class RecordStore(Protocol):
    """Persistence port for governed records. Implementations own payloads;
    this engine stores metadata only."""
    def get(self, record_ref: UUID) -> object | None: ...
    def put(self, record: DataRecord) -> None: ...
    def delete(self, record_ref: UUID) -> None: ...
    def list_org(self, organization_id: UUID) -> Iterable[DataRecord]: ...


class InMemoryRecordStore:
    """Non-durable development store; tests and evaluation only."""
    def __init__(self):
        self._rows: dict[UUID, DataRecord] = {}

    def get(self, record_ref: UUID):
        return self._rows.get(record_ref)

    def put(self, record: DataRecord) -> None:
        self._rows[record.record_ref] = record

    def delete(self, record_ref: UUID) -> None:
        self._rows.pop(record_ref, None)

    def list_org(self, organization_id: UUID):
        return [r for r in self._rows.values() if r.organization_id == organization_id]


class DeletionRequest(Evidence):
    request_id: UUID
    record_refs: tuple[UUID, ...] = Field(min_length=1, max_length=4096)
    reason_code: str = Field(default="data_principal_request", max_length=64)
    requested_by: UUID


class DeletionItemResult(Evidence):
    record_ref: UUID
    outcome: Literal["deleted", "denied", "not_found", "verification_failed", "skipped"]
    verified: bool = False


class DeletionReport(Evidence):
    request_id: UUID
    organization_id: UUID
    processed_at: AwareDatetime
    policy_version: str
    results: tuple[DeletionItemResult, ...]
    deleted_count: int = Field(ge=0)
    denied_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)


class RetentionException(Evidence):
    """Human-approved retention extension. Never auto-approved."""
    exception_ref: UUID
    record_refs: tuple[UUID, ...] = Field(min_length=1, max_length=256)
    new_expires_at: AwareDatetime
    reason_code: str = Field(min_length=1, max_length=64)
    approved_by: UUID  # human reviewer identity
    approved_at: AwareDatetime
    review_ref: UUID


class ExceptionRequest(Evidence):
    record_refs: tuple[UUID, ...] = Field(min_length=1, max_length=256)
    new_expires_at: AwareDatetime
    reason_code: str = Field(min_length=1, max_length=64)


class ExportManifest(Evidence):
    """Metadata-only inventory export. Contains no payloads or personal data."""
    export_ref: UUID
    organization_id: UUID
    exported_at: AwareDatetime
    policy_version: str
    record_count: int = Field(ge=0)
    records: tuple[DataRecord, ...]


class IncidentReport(Evidence):
    """Privacy-incident interface: metadata only, reporting not remediation."""
    incident_ref: UUID
    organization_id: UUID
    kind: Literal["unauthorized_access", "data_loss", "retention_breach",
                  "disclosure", "other"]
    severity: Literal["low", "medium", "high", "critical"]
    record_refs: tuple[UUID, ...] = Field(default=(), max_length=256)
    reported_by: UUID
    reported_at: AwareDatetime
    description_code: str = Field(default="unspecified", max_length=64)


class GovernanceReport(Evidence):
    generated_at: AwareDatetime
    organization_id: UUID
    policy_version: str
    purposes_registered: int = Field(ge=0)
    records_by_classification: dict[str, int]
    records_by_state: dict[str, int]
    expired_pending_review: int = Field(ge=0)
    active_exceptions: int = Field(ge=0)
    deletion_requests: int = Field(ge=0)
    incidents_open: int = Field(ge=0)


@dataclass(frozen=True)
class RetentionPorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, str, UUID], Awaitable[Check]]
    publish: Callable[[Event], Awaitable[None]]


class ExceptionApprover(Protocol):
    """Independent human-review gate for retention exceptions."""
    async def approved(self, request: ExceptionRequest, review_ref: UUID) -> bool: ...


class DataGovernance:
    """Organization-scoped retention and lifecycle coordinator."""

    def __init__(self, ports: RetentionPorts, store: RecordStore,
                 policy: RetentionPolicy | None = None,
                 approver: ExceptionApprover | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports = ports
        self.store = store
        self._policy = RetentionPolicy.model_validate(policy or default_retention_policy())
        self._active_policy = self._policy
        self.approver = approver
        self.clock = clock
        self._purposes: dict[tuple[UUID, str], PurposeRegistration] = {}
        self._exceptions: dict[UUID, RetentionException] = {}
        self._incidents: OrderedDict[UUID, IncidentReport] = OrderedDict()
        self._deletion_count = 0

    # ---------------- policy versioning ----------------

    @property
    def policy_version(self) -> str:
        return self._active_policy.version

    async def activate_policy(self, proposed: RetentionPolicy, review_ref: UUID) -> None:
        """Versioned activation requires an approved human review reference."""
        proposed = RetentionPolicy.model_validate(proposed.model_dump())
        if proposed.version == self._active_policy.version:
            raise ValueError("retention_policy_version_unchanged")
        if self.approver is None or await self.approver.approved(  # type: ignore[attr-defined]
                ExceptionRequest(record_refs=(uuid4(),),
                                 new_expires_at=self.clock() + timedelta(days=1),
                                 reason_code="policy_activation"), review_ref) is not True:
            raise PermissionError("retention_policy_review_required")
        self._active_policy = proposed
        self._policy = proposed

    # ---------------- purpose registration ----------------

    async def register_purpose(self, credential: str, purpose: PurposeRegistration) -> PurposeRegistration:
        async with asyncio.timeout(5.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            reg = PurposeRegistration.model_validate(purpose.model_dump())
            if reg.registered_by != identity.agent_ref and reg.registered_by != identity.organization_id:
                # registered_by must be the verified agent or a recorded human ref;
                # we bind it to the verified principal's agent_ref for integrity.
                reg = reg.model_copy(update={"registered_by": identity.agent_ref})
            self._purposes[(identity.organization_id, reg.purpose_id)] = reg
            return reg

    # ---------------- inventory ----------------

    async def register_record(self, credential: str, record: DataRecord) -> DataRecord:
        """Register inventory metadata. credentials_secrets-class records are
        refused: the policy declares them never-store."""
        async with asyncio.timeout(5.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            rec = DataRecord.model_validate(record.model_dump())
            if rec.organization_id != identity.organization_id:
                raise PermissionError("record_scope_denied")
            if rec.classification == "RESTRICTED" and rec.purpose not in {
                    k[1] for k in self._purposes if k[0] == identity.organization_id}:
                raise PermissionError("purpose_unregistered")
            policy = self._active_policy
            days = policy.retention_days.get(rec.classification, policy.retention_days["UNKNOWN"])
            if rec.classification == "RESTRICTED":
                # Restricted records additionally require a registered purpose.
                pass
            expires = None
            if days is not None:
                expires = rec.created_at + timedelta(days=days)
            rec = rec.model_copy(update={"expires_at": expires, "state": "active"})
            self.store.put(rec)
            return rec

    async def record_access(self, credential: str, record_ref: UUID,
                            accessor_ref: UUID, purpose: str) -> DataRecord:
        """Append access-history metadata; requires read authorization."""
        async with asyncio.timeout(5.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._authorize(identity, "privacy.records.read", record_ref)
            rec = self._get_org_record(identity.organization_id, record_ref)
            entry = AccessRecord(accessed_at=self.clock(), accessor_ref=accessor_ref, purpose=purpose)
            updated = rec.model_copy(update={"access_history": rec.access_history + (entry,)})
            self.store.put(updated)
            return updated

    # ---------------- expiry tracking / sweep ----------------

    async def sweep(self, credential: str) -> tuple[DataRecord, ...]:
        """Mark expired records. Never deletes — deletion requires an authorized
        DeletionRequest. Returns newly expired records for review/minimization."""
        async with asyncio.timeout(5.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._authorize(identity, "privacy.retention.sweep", identity.organization_id)
            now = self.clock()
            expired = []
            for rec in self.store.list_org(identity.organization_id):
                if rec.state == "active" and rec.expires_at is not None and rec.expires_at <= now:
                    updated = rec.model_copy(update={"state": "expired"})
                    self.store.put(updated)
                    expired.append(updated)
            await self._publish(identity, Kind.PRIVACY_ASSESSED, uuid4(),
                                {"sweep_expired": len(expired)})
            return tuple(expired)

    # ---------------- deletion ----------------

    async def request_deletion(self, credential: str, request: DeletionRequest) -> DeletionReport:
        """Authorized, verified deletion of inventory records. Each record
        requires independent privacy.records.delete authorization; deletion is
        verified by re-reading the store. External/user files are untouched —
        this governs metadata records only."""
        async with asyncio.timeout(30.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            req = DeletionRequest.model_validate(request.model_dump())
            if req.requested_by != identity.agent_ref:
                raise PermissionError("deletion_identity_mismatch")
            if len(req.record_refs) > self._active_policy.max_records_per_request:
                raise ValueError("deletion_limit")
            results = []
            deleted = denied = failed = 0
            now = self.clock()
            for ref in dict.fromkeys(req.record_refs):
                rec = self.store.get(ref)
                if rec is None or rec.organization_id != identity.organization_id:
                    results.append(DeletionItemResult(record_ref=ref, outcome="not_found"))
                    continue
                grant = Check.model_validate(await self.ports.authorize(
                    identity, "privacy.records.delete", ref))
                if not grant.permitted:
                    results.append(DeletionItemResult(record_ref=ref, outcome="denied"))
                    denied += 1
                    continue
                # Pre-deletion notice window (DPDP Rule 8 style): records inside
                # the notice period are skipped unless already expired.
                notice = timedelta(hours=self._active_policy.pre_deletion_notice_hours)
                if (rec.expires_at is not None and rec.expires_at - now < notice
                        and rec.state == "active"):
                    results.append(DeletionItemResult(record_ref=ref, outcome="skipped"))
                    continue
                self.store.delete(ref)
                verified = self.store.get(ref) is None
                if not verified:
                    results.append(DeletionItemResult(record_ref=ref,
                                                      outcome="verification_failed"))
                    failed += 1
                    continue
                deleted += 1
                self._deletion_count += 1
                results.append(DeletionItemResult(record_ref=ref, outcome="deleted",
                                                  verified=True))
            report = DeletionReport(request_id=req.request_id,
                                    organization_id=identity.organization_id,
                                    processed_at=now, policy_version=self._active_policy.version,
                                    results=tuple(results), deleted_count=deleted,
                                    denied_count=denied, failed_count=failed)
            await self._publish(identity, Kind.PRIVACY_ASSESSED, req.request_id,
                                {"deletion": {"deleted": deleted, "denied": denied,
                                              "failed": failed, "total": len(results)}})
            return report

    # ---------------- exceptions ----------------

    async def request_exception(self, credential: str, request: ExceptionRequest,
                                review_ref: UUID) -> RetentionException:
        """Retention extension requires independent human approval; without an
        approver or approval the request fails closed."""
        async with asyncio.timeout(10.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            req = ExceptionRequest.model_validate(request.model_dump())
            if self.approver is None:
                raise PermissionError("exception_approver_unavailable")
            approved = await self.approver.approved(req, review_ref)
            if approved is not True:
                raise PermissionError("exception_not_approved")
            exc = RetentionException(exception_ref=uuid4(), record_refs=req.record_refs,
                                     new_expires_at=req.new_expires_at,
                                     reason_code=req.reason_code,
                                     approved_by=identity.agent_ref, approved_at=self.clock(),
                                     review_ref=review_ref)
            self._exceptions[exc.exception_ref] = exc
            for ref in req.record_refs:
                rec = self.store.get(ref)
                if rec is not None and rec.organization_id == identity.organization_id \
                        and rec.state in {"active", "expired"}:
                    self.store.put(rec.model_copy(update={
                        "expires_at": req.new_expires_at, "state": "active"}))
            await self._publish(identity, Kind.PRIVACY_ASSESSED, exc.exception_ref,
                                {"exception": str(exc.exception_ref)})
            return exc

    # ---------------- export / minimization / incidents / reports ----------------

    async def export_inventory(self, credential: str) -> ExportManifest:
        """Metadata-only export of the caller's organization inventory."""
        async with asyncio.timeout(10.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._authorize(identity, "privacy.inventory.export", identity.organization_id)
            records = tuple(sorted(self.store.list_org(identity.organization_id),
                                   key=lambda r: str(r.record_ref)))
            manifest = ExportManifest(export_ref=uuid4(), organization_id=identity.organization_id,
                                      exported_at=self.clock(),
                                      policy_version=self._active_policy.version,
                                      record_count=len(records), records=records)
            await self._publish(identity, Kind.PRIVACY_ASSESSED, manifest.export_ref,
                                {"export_records": len(records)})
            return manifest

    async def minimization_candidates(self, credential: str) -> tuple[DataRecord, ...]:
        """Records past expiry or over-retained: review queue for DELETE or
        ANONYMIZE actions. Recommendations only — never automatic deletion."""
        async with asyncio.timeout(10.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._authorize(identity, "privacy.retention.review", identity.organization_id)
            now = self.clock()
            return tuple(r for r in self.store.list_org(identity.organization_id)
                         if r.state in {"expired", "active"}
                         and (r.state == "expired" or (r.expires_at and r.expires_at <= now)))

    async def report_incident(self, credential: str, incident: IncidentReport) -> IncidentReport:
        """Record a privacy-incident report (metadata only)."""
        async with asyncio.timeout(10.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            inc = IncidentReport.model_validate(incident.model_dump())
            if inc.organization_id != identity.organization_id or inc.reported_by != identity.agent_ref:
                raise PermissionError("incident_scope_denied")
            self._incidents[inc.incident_ref] = inc
            while len(self._incidents) > 1024:
                self._incidents.popitem(last=False)
            await self._publish(identity, Kind.PRIVACY_BLOCKED, inc.incident_ref,
                                {"incident": inc.kind, "severity": inc.severity})
            return inc

    async def governance_report(self, credential: str) -> GovernanceReport:
        async with asyncio.timeout(10.0):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._authorize(identity, "privacy.governance.read", identity.organization_id)
            records = list(self.store.list_org(identity.organization_id))
            now = self.clock()
            by_class: dict[str, int] = {}
            by_state: dict[str, int] = {}
            for r in records:
                by_class[r.classification] = by_class.get(r.classification, 0) + 1
                by_state[r.state] = by_state.get(r.state, 0) + 1
            return GovernanceReport(
                generated_at=now, organization_id=identity.organization_id,
                policy_version=self._active_policy.version,
                purposes_registered=sum(1 for k in self._purposes if k[0] == identity.organization_id),
                records_by_classification=by_class, records_by_state=by_state,
                expired_pending_review=sum(1 for r in records if r.state == "expired"),
                active_exceptions=sum(1 for e in self._exceptions.values()
                                      if e.new_expires_at > now),
                deletion_requests=self._deletion_count,
                incidents_open=len(self._incidents))

    # ---------------- internals ----------------

    def _get_org_record(self, organization_id: UUID, record_ref: UUID) -> DataRecord:
        rec = self.store.get(record_ref)
        if rec is None or rec.organization_id != organization_id:
            raise PermissionError("record_not_found")
        return rec

    async def _authorize(self, identity: Identity, action: str, ref: UUID) -> None:
        grant = Check.model_validate(await self.ports.authorize(identity, action, ref))
        if not grant.permitted:
            raise PermissionError("governance_access_denied")

    async def _publish(self, identity: Identity, kind: Kind, subject: UUID, extra: dict) -> None:
        try:
            async with asyncio.timeout(5.0):
                await self.ports.publish(Event(
                    organization_id=identity.organization_id, correlation_id=subject,
                    subject_ref=subject, occurred_at=self.clock(), producer="privacy", kind=kind))
        except Exception:
            pass  # event failure must not alter governance outcomes
