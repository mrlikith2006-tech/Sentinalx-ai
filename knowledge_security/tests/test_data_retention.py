import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from backend.contracts.security_events import Event, Kind
from knowledge_security.privacy.data_retention import (
    DataGovernance,
    DataRecord,
    DeletionRequest,
    ExceptionRequest,
    IncidentReport,
    InMemoryRecordStore,
    RetentionPolicy,
    default_retention_policy,
)

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG, ORG2, AGENT, HUMAN = UUID(int=1), UUID(int=9), UUID(int=2), UUID(int=3)


class Approver:
    def __init__(self, approve=True):
        self.approve = approve
        self.calls = []

    async def approved(self, request, review_ref):
        self.calls.append(review_ref)
        return self.approve


def make_governance(*, store=None, approver=None, clock=None, allow_all=True,
                    events=None):
    store = store if store is not None else InMemoryRecordStore()
    captured = events if events is not None else []

    async def identify(credential):
        if credential == "synthetic":
            return Identity(organization_id=ORG, agent_ref=AGENT)
        if credential == "other-org":
            return Identity(organization_id=ORG2, agent_ref=AGENT)
        raise PermissionError("bad_credential")

    async def authorize(identity, action, ref):
        return Check(permitted=allow_all or action != "privacy.records.delete")

    async def publish(event):
        captured.append(event)

    ports = type("P", (), {"identify": staticmethod(identify),
                           "authorize": staticmethod(authorize),
                           "publish": staticmethod(publish)})()
    gov = DataGovernance(ports=ports, store=store,
                         policy=default_retention_policy("retention-test-v1"),
                         approver=approver, clock=clock or (lambda: NOW))
    return gov, store, captured


def record(**kwargs):
    base = dict(record_ref=uuid4(), organization_id=ORG, classification="INTERNAL",
                purpose="audit", created_at=NOW - timedelta(days=100))
    base.update(kwargs)
    return DataRecord(**base)


def test_register_record_computes_expiry():
    gov, store, _ = make_governance()
    rec = asyncio.run(gov.register_record("synthetic", record()))
    assert rec.expires_at == rec.created_at + timedelta(days=90)
    assert rec.state == "active"


def test_unknown_class_uses_restricted_retention():
    gov, _, _ = make_governance()
    rec = asyncio.run(gov.register_record("synthetic", record(classification="UNKNOWN")))
    assert rec.expires_at == rec.created_at + timedelta(days=7)


def test_cross_org_registration_denied():
    gov, _, _ = make_governance()
    with pytest.raises(PermissionError):
        asyncio.run(gov.register_record("synthetic", record(organization_id=ORG2)))


def test_sweep_marks_expired_never_deletes():
    store = InMemoryRecordStore()
    clock = lambda: NOW + timedelta(days=100)
    gov, store, events = make_governance(store=store, clock=clock)
    rec = asyncio.run(gov.register_record("synthetic", record()))
    expired = asyncio.run(gov.sweep("synthetic"))
    assert len(expired) == 1 and expired[0].state == "expired"
    assert store.get(rec.record_ref) is not None  # still present
    assert events and events[-1].kind == Kind.PRIVACY_ASSESSED


def test_deletion_requires_authorization():
    gov, store, _ = make_governance(allow_all=False)
    rec = asyncio.run(gov.register_record(
        "synthetic", record(created_at=NOW - timedelta(days=200))))
    # Force expired so notice window doesn't skip.
    store.put(store.get(rec.record_ref).model_copy(update={"state": "expired"}))
    req = DeletionRequest(request_id=uuid4(), record_refs=(rec.record_ref,),
                          requested_by=AGENT)
    report = asyncio.run(gov.request_deletion("synthetic", req))
    assert report.results[0].outcome == "denied"
    assert store.get(rec.record_ref) is not None


def test_deletion_verified_and_scoped():
    gov, store, _ = make_governance()
    rec = asyncio.run(gov.register_record(
        "synthetic", record(created_at=NOW - timedelta(days=200))))
    store.put(store.get(rec.record_ref).model_copy(update={"state": "expired"}))
    req = DeletionRequest(request_id=uuid4(), record_refs=(rec.record_ref,),
                          requested_by=AGENT)
    report = asyncio.run(gov.request_deletion("synthetic", req))
    assert report.results[0].outcome == "deleted" and report.results[0].verified
    assert store.get(rec.record_ref) is None
    assert report.deleted_count == 1


def test_deletion_identity_mismatch():
    gov, _, _ = make_governance()
    req = DeletionRequest(request_id=uuid4(), record_refs=(uuid4(),),
                          requested_by=uuid4())
    with pytest.raises(PermissionError):
        asyncio.run(gov.request_deletion("synthetic", req))


def test_pre_deletion_notice_window_skips_active():
    gov, store, _ = make_governance()
    # Record expiring in 24h (< 48h notice) still active -> skipped.
    rec = asyncio.run(gov.register_record(
        "synthetic", record(created_at=NOW - timedelta(days=89, hours=12))))
    req = DeletionRequest(request_id=uuid4(), record_refs=(rec.record_ref,),
                          requested_by=AGENT)
    report = asyncio.run(gov.request_deletion("synthetic", req))
    assert report.results[0].outcome == "skipped"
    assert store.get(rec.record_ref) is not None


def test_exception_requires_human_approval():
    gov, store, _ = make_governance(approver=Approver(approve=False))
    rec = asyncio.run(gov.register_record("synthetic", record()))
    req = ExceptionRequest(record_refs=(rec.record_ref,),
                           new_expires_at=NOW + timedelta(days=365),
                           reason_code="legal_hold")
    with pytest.raises(PermissionError):
        asyncio.run(gov.request_exception("synthetic", req, uuid4()))


def test_approved_exception_extends_retention():
    approver = Approver(approve=True)
    gov, store, _ = make_governance(approver=approver)
    rec = asyncio.run(gov.register_record("synthetic", record()))
    new_expiry = NOW + timedelta(days=400)
    req = ExceptionRequest(record_refs=(rec.record_ref,),
                           new_expires_at=new_expiry, reason_code="legal_hold")
    exc = asyncio.run(gov.request_exception("synthetic", req, uuid4()))
    assert exc.approved_by == AGENT and exc.review_ref is not None
    updated = store.get(rec.record_ref)
    assert updated.expires_at == new_expiry and updated.state == "active"


def test_no_approver_means_no_exception():
    gov, _, _ = make_governance(approver=None)
    req = ExceptionRequest(record_refs=(uuid4(),),
                           new_expires_at=NOW + timedelta(days=1),
                           reason_code="x")
    with pytest.raises(PermissionError):
        asyncio.run(gov.request_exception("synthetic", req, uuid4()))


def test_export_is_metadata_only():
    gov, _, _ = make_governance()
    asyncio.run(gov.register_record("synthetic", record()))
    manifest = asyncio.run(gov.export_inventory("synthetic"))
    assert manifest.record_count == 1
    assert manifest.records[0].record_ref is not None
    # Export contains inventory metadata; DataRecord has no payload field by design.
    assert "text" not in manifest.records[0].model_dump()


def test_org_isolation_on_reads_and_deletion():
    store = InMemoryRecordStore()
    gov, _, _ = make_governance(store=store)
    rec = asyncio.run(gov.register_record("synthetic", record()))
    # Other org cannot see or delete it.
    gov2, _, _ = make_governance(store=store)
    manifest = asyncio.run(gov2.export_inventory("other-org"))
    assert manifest.record_count == 0
    req = DeletionRequest(request_id=uuid4(), record_refs=(rec.record_ref,),
                          requested_by=AGENT)
    report = asyncio.run(gov2.request_deletion("other-org", req))
    assert report.results[0].outcome == "not_found"
    assert store.get(rec.record_ref) is not None


def test_record_access_appends_history():
    gov, store, _ = make_governance()
    rec = asyncio.run(gov.register_record("synthetic", record()))
    updated = asyncio.run(gov.record_access("synthetic", rec.record_ref, AGENT, "audit"))
    assert len(updated.access_history) == 1
    assert updated.access_history[0].purpose == "audit"


def test_minimization_candidates_lists_expired():
    clock = lambda: NOW + timedelta(days=100)
    gov, store, _ = make_governance(clock=clock)
    asyncio.run(gov.register_record("synthetic", record()))
    candidates = asyncio.run(gov.minimization_candidates("synthetic"))
    assert len(candidates) == 1


def test_incident_reporting_scoped():
    gov, _, events = make_governance()
    inc = IncidentReport(incident_ref=uuid4(), organization_id=ORG,
                         kind="unauthorized_access", severity="high",
                         reported_by=AGENT, reported_at=NOW)
    saved = asyncio.run(gov.report_incident("synthetic", inc))
    assert saved.incident_ref == inc.incident_ref
    bad = inc.model_copy(update={"organization_id": ORG2})
    with pytest.raises(PermissionError):
        asyncio.run(gov.report_incident("synthetic", bad))
    assert events[-1].kind == Kind.PRIVACY_BLOCKED


def test_governance_report_counts():
    clock = lambda: NOW + timedelta(days=100)
    gov, _, _ = make_governance(clock=clock)
    asyncio.run(gov.register_record("synthetic", record(classification="INTERNAL")))
    asyncio.run(gov.register_record("synthetic", record(classification="CONFIDENTIAL")))
    report = asyncio.run(gov.governance_report("synthetic"))
    assert report.records_by_classification["INTERNAL"] == 1
    assert report.policy_version == "retention-test-v1"


def test_policy_activation_requires_approval():
    approver = Approver(approve=True)
    gov, _, _ = make_governance(approver=approver)
    new_policy = RetentionPolicy(version="retention-v2",
                                 retention_days={"PUBLIC": None, "INTERNAL": 30,
                                                 "CONFIDENTIAL": 15, "RESTRICTED": 3,
                                                 "UNKNOWN": 3})
    asyncio.run(gov.activate_policy(new_policy, uuid4()))
    assert gov.policy_version == "retention-v2"
    gov2, _, _ = make_governance(approver=Approver(approve=False))
    with pytest.raises(PermissionError):
        asyncio.run(gov2.activate_policy(new_policy, uuid4()))


def test_events_metadata_only():
    gov, _, events = make_governance()
    asyncio.run(gov.register_record("synthetic", record()))
    asyncio.run(gov.export_inventory("synthetic"))
    for event in events:
        assert isinstance(event, Event)
        assert event.producer == "privacy"
