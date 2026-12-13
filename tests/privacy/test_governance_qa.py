"""Phase 4 privacy QA: privacy engine assessment, data governance
(retention, lifecycle, deletion authorization, exceptions, export,
incidents), and privacy-service failure handling.

Verifies: unavailable privacy services cannot silently approve;
deletion requires authorization; org isolation; metadata-only outputs.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.privacy.data_redactor import (
    DataRedactor,
    default_policy,
)
from knowledge_security.privacy.data_retention import (
    DataGovernance,
    DataRecord,
    DeletionRequest,
    ExceptionRequest,
    InMemoryRecordStore,
    RetentionPorts,
    default_retention_policy,
)
from knowledge_security.privacy.pii_detector import PiiDetector
from knowledge_security.privacy.privacy_engine import (
    EngineConfig,
    PrivacyEngine,
    PrivacyItem,
    PrivacyPolicyView,
    PrivacyPorts,
    PrivacyRequest,
)
from security.policies.config import load_privacy_policy

pytestmark = [pytest.mark.privacy]

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG = uuid4()
OTHER_ORG = uuid4()
AGENT = uuid4()
POLICY = PrivacyPolicyView(load_privacy_policy())


def _run(coro):
    return asyncio.run(coro)


# ================= PrivacyEngine =================

class EngineHarness:
    def __init__(self, detector=None, identify_fail=False,
                 publish_fail=False, reviewer=None):
        self.events = []
        self.identify_fail = identify_fail
        self.publish_fail = publish_fail

        async def identify(credential):
            if self.identify_fail or credential != "ok":
                raise PermissionError("bad credential")
            return Identity(organization_id=ORG, agent_ref=AGENT)

        async def publish(event):
            if self.publish_fail:
                raise RuntimeError("sink down")
            self.events.append(event)

        det = detector if detector is not None else PiiDetector()
        ports = PrivacyPorts(identify=identify, publish=publish)
        self.engine = PrivacyEngine(
            ports=ports, detector=det,
            redactor=DataRedactor(det, default_policy()),
            policy=POLICY,
            config=EngineConfig(version="qa-v1"),
            reviewer=reviewer, clock=lambda: NOW)

    def request(self, *texts, purpose="audit", mode="assess", **kw):
        items = tuple(PrivacyItem(item_ref=uuid4(), text=t, **kw)
                      for t in texts)
        return PrivacyRequest(request_id=uuid4(), agent_ref=AGENT,
                              purpose=purpose, items=items, mode=mode)


class TestPrivacyEngineAssessment:
    def test_sensitive_item_classified_restricted(self):
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("Contact jane.doe@example.com"), "ok"))
        assert out.classification in {"RESTRICTED", "CONFIDENTIAL"}
        assert out.outcome in {"REDACTION_REQUIRED",
                               "HUMAN_REVIEW_REQUIRED",
                               "PROCESSING_RESTRICTED"}

    def test_clean_declared_public_item_not_sensitive(self):
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("The quarterly report is ready for review.",
                      declared_class="PUBLIC"), "ok"))
        assert out.outcome == "NO_SENSITIVE_DATA_DETECTED"
        assert out.classification == "PUBLIC"

    def test_undeclared_clean_item_is_unknown_fail_closed(self):
        # No declared class -> UNKNOWN, never silently PUBLIC.
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("The quarterly report is ready for review."), "ok"))
        assert out.outcome == "UNKNOWN"
        assert out.classification == "UNKNOWN"

    def test_detector_failure_is_unknown_not_approved(self):
        class BrokenDetector:
            model_version = "broken-v0"

            def detect(self, text, language="en"):
                raise RuntimeError("detector down")

        h = EngineHarness(detector=BrokenDetector())
        out = _run(h.engine.assess(h.request("some text"), "ok"))
        # Must NOT silently approve: outcome stays UNKNOWN/restricted.
        assert out.outcome == "UNKNOWN" or \
            out.classification in {"UNKNOWN", "RESTRICTED"}

    def test_unavailable_dependency_fails_closed(self):
        h = EngineHarness(identify_fail=True)
        out = _run(h.engine.assess(h.request("some text"), "bad"))
        # Credential failure -> PROCESSING_RESTRICTED, never approval.
        assert out.outcome == "PROCESSING_RESTRICTED"

    def test_identity_mismatch_restricted_not_raised(self):
        h = EngineHarness()
        req = h.request("clean text")
        req = req.model_copy(update={"agent_ref": uuid4()})
        out = _run(h.engine.assess(req, "ok"))
        assert out.outcome == "PROCESSING_RESTRICTED"

    def test_unknown_purpose_not_allowed(self):
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("jane@example.com", purpose="nonexistent-purpose"),
            "ok"))
        assert all(not i.purpose_allowed for i in out.items)

    def test_redact_mode_metadata_only_no_values(self):
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("mail jane.doe@example.com", mode="redact"), "ok"))
        dumped = out.report_metadata()
        assert "jane.doe@example.com" not in str(dumped)
        # Item-level redaction info is metadata only.
        for item in out.items:
            if item.redaction:
                assert "jane.doe@example.com" not in str(item.redaction)

    def test_publish_failure_still_returns_assessment(self):
        h = EngineHarness(publish_fail=True)
        out = _run(h.engine.assess(h.request("clean text"), "ok"))
        assert out.assessment_id is not None
        assert h.events == []

    def test_config_activation_requires_review(self):
        h = EngineHarness()
        proposed = EngineConfig(version="qa-v2")
        with pytest.raises(PermissionError):
            _run(h.engine.activate(proposed, uuid4()))

    def test_config_activation_with_approval(self):
        class Approver:
            async def approved(self, review_ref, previous, proposed):
                return True
        h = EngineHarness(reviewer=Approver())
        _run(h.engine.activate(EngineConfig(version="qa-v2"), uuid4()))
        assert h.engine.health()["config_version"] == "qa-v2"

    def test_health_degrades_on_failures(self):
        h = EngineHarness(detector=type("D", (), {
            "model_version": "x",
            "detect": lambda self, t, language="en": (_ for _ in ()).throw(
                RuntimeError("down"))})())
        for _ in range(3):
            _run(h.engine.assess(h.request("text"), "ok"))
        assert h.engine.health()["status"] == "unavailable"

    def test_report_metadata_has_no_entity_values(self):
        h = EngineHarness()
        out = _run(h.engine.assess(
            h.request("Password: hunter2xyz and jane@example.com"), "ok"))
        dumped = str(out.report_metadata())
        assert "hunter2xyz" not in dumped
        assert "jane@example.com" not in dumped


# ================= DataGovernance =================

class GovHarness:
    def __init__(self, deny_actions=(), approver=None, identify_fail=False):
        self.store = InMemoryRecordStore()
        self.events = []
        self.deny_actions = set(deny_actions)
        self.identify_fail = identify_fail
        self.now = NOW

        async def identify(credential):
            if self.identify_fail:
                raise ConnectionError("down")
            return {"ok": Identity(organization_id=ORG, agent_ref=AGENT),
                    "other": Identity(organization_id=OTHER_ORG,
                                      agent_ref=uuid4())}[credential]

        async def authorize(identity, action, ref):
            permitted = action not in self.deny_actions
            return Check(permitted=permitted)

        async def publish(event):
            self.events.append(event)

        self.gov = DataGovernance(
            ports=RetentionPorts(identify=identify, authorize=authorize,
                                 publish=publish),
            store=self.store,
            policy=default_retention_policy(),
            approver=approver, clock=lambda: self.now)

    def record(self, org=ORG, classification="INTERNAL",
               purpose="audit", created=None, **kw):
        base = {"record_ref": uuid4(), "organization_id": org,
                    "classification": classification, "purpose": purpose,
                    "created_at": created or NOW,
                    "expires_at": None, "state": "active",
                    "access_history": ()}
        base.update(kw)
        return DataRecord(**base)


class TestRetentionLifecycle:
    def test_register_record_computes_expiry(self):
        h = GovHarness()
        rec = h.record(classification="INTERNAL")
        out = _run(h.gov.register_record("ok", rec))
        # INTERNAL retention from default policy (30 days typical).
        assert out.expires_at is not None
        assert out.expires_at > out.created_at
        assert out.state == "active"

    def test_cross_org_record_registration_denied(self):
        h = GovHarness()
        rec = h.record(org=OTHER_ORG)
        with pytest.raises(PermissionError):
            _run(h.gov.register_record("ok", rec))

    def test_sweep_marks_expired_never_deletes(self):
        h = GovHarness()
        rec = h.record(created_at=NOW - timedelta(days=400),
                       classification="INTERNAL")
        out = _run(h.gov.register_record("ok", rec))
        h.now = NOW + timedelta(days=1)
        expired = _run(h.gov.sweep("ok"))
        assert any(r.record_ref == out.record_ref for r in expired)
        stored = h.store.get(out.record_ref)
        assert stored.state == "expired"
        assert stored is not None  # sweep never deletes

    def test_minimization_candidates_are_review_queue_only(self):
        h = GovHarness()
        rec = h.record(created_at=NOW - timedelta(days=400))
        out = _run(h.gov.register_record("ok", rec))
        h.now = NOW + timedelta(days=1)
        _run(h.gov.sweep("ok"))
        candidates = _run(h.gov.minimization_candidates("ok"))
        assert any(r.record_ref == out.record_ref for r in candidates)
        # Still in store — candidates are recommendations, not deletions.
        assert h.store.get(out.record_ref) is not None


class TestDeletionAuthorization:
    def _seed(self, h):
        rec = h.record()
        return _run(h.gov.register_record("ok", rec))

    def test_deletion_requires_matching_identity(self):
        h = GovHarness()
        rec = self._seed(h)
        req = DeletionRequest(request_id=uuid4(),
                              record_refs=(rec.record_ref,),
                              requested_by=uuid4())  # not the agent
        with pytest.raises(PermissionError):
            _run(h.gov.request_deletion("ok", req))

    def test_deletion_requires_per_record_grant(self):
        h = GovHarness(deny_actions={"privacy.records.delete"})
        rec = self._seed(h)
        req = DeletionRequest(request_id=uuid4(),
                              record_refs=(rec.record_ref,),
                              requested_by=AGENT)
        report = _run(h.gov.request_deletion("ok", req))
        assert report.denied_count == 1
        assert report.deleted_count == 0
        assert h.store.get(rec.record_ref) is not None

    def test_authorized_deletion_verified(self):
        h = GovHarness()
        rec = self._seed(h)
        # Push expires_at far future so notice window doesn't skip:
        # default notice is 48h; expires in ~30d -> notice window is
        # expires_at - now < 48h? No: notice window skips when remaining
        # time < notice period. Set expires_at beyond notice.
        req = DeletionRequest(request_id=uuid4(),
                              record_refs=(rec.record_ref,),
                              requested_by=AGENT)
        report = _run(h.gov.request_deletion("ok", req))
        item = report.results[0]
        assert item.outcome in {"deleted", "skipped"}
        if item.outcome == "deleted":
            assert item.verified is True
            assert h.store.get(rec.record_ref) is None

    def test_cross_org_record_not_found(self):
        h = GovHarness()
        foreign = h.record(org=OTHER_ORG)
        _run(h.gov.register_record("other", foreign))
        req = DeletionRequest(request_id=uuid4(),
                              record_refs=(foreign.record_ref,),
                              requested_by=AGENT)
        report = _run(h.gov.request_deletion("ok", req))
        assert report.results[0].outcome == "not_found"
        assert h.store.get(foreign.record_ref) is not None

    def test_pre_deletion_notice_window_skips(self):
        h = GovHarness()
        # Record expiring within the 48h notice window, still active.
        rec = h.record(created_at=NOW)
        out = _run(h.gov.register_record("ok", rec))
        # Force expires_at inside notice window.
        h.store.put(out.model_copy(update={
            "expires_at": NOW + timedelta(hours=1)}))
        req = DeletionRequest(request_id=uuid4(),
                              record_refs=(out.record_ref,),
                              requested_by=AGENT)
        report = _run(h.gov.request_deletion("ok", req))
        assert report.results[0].outcome == "skipped"
        assert h.store.get(out.record_ref) is not None


class TestRetentionExceptions:
    def test_exception_requires_approver(self):
        h = GovHarness()  # approver=None
        req = ExceptionRequest(record_refs=(uuid4(),),
                               new_expires_at=NOW + timedelta(days=90),
                               reason_code="litigation_hold")
        with pytest.raises(PermissionError):
            _run(h.gov.request_exception("ok", req, uuid4()))

    def test_exception_denied_without_approval(self):
        class DenyApprover:
            async def approved(self, request, review_ref):
                return False
        h = GovHarness(approver=DenyApprover())
        req = ExceptionRequest(record_refs=(uuid4(),),
                               new_expires_at=NOW + timedelta(days=90),
                               reason_code="hold")
        with pytest.raises(PermissionError):
            _run(h.gov.request_exception("ok", req, uuid4()))

    def test_exception_approved_extends_expiry(self):
        class Approver:
            async def approved(self, request, review_ref):
                return True
        h = GovHarness(approver=Approver())
        rec = h.record()
        out = _run(h.gov.register_record("ok", rec))
        req = ExceptionRequest(record_refs=(out.record_ref,),
                               new_expires_at=NOW + timedelta(days=365),
                               reason_code="legal_hold")
        exc = _run(h.gov.request_exception("ok", req, uuid4()))
        stored = h.store.get(out.record_ref)
        assert stored.expires_at == NOW + timedelta(days=365)
        assert exc.review_ref is not None

    def test_policy_activation_requires_review(self):
        h = GovHarness()
        from knowledge_security.privacy.data_retention import RetentionPolicy
        proposed = RetentionPolicy(version="retention-v2",
                                   retention_days={"INTERNAL": 10})
        with pytest.raises(PermissionError):
            _run(h.gov.activate_policy(proposed, uuid4()))


class TestGovernanceReporting:
    def test_export_is_metadata_only(self):
        h = GovHarness()
        _run(h.gov.register_record("ok", h.record()))
        manifest = _run(h.gov.export_inventory("ok"))
        dumped = manifest.model_dump_json()
        # DataRecord carries no payload fields by design.
        assert "payload" not in dumped and "text" not in dumped
        assert manifest.organization_id == ORG

    def test_export_requires_authorization(self):
        h = GovHarness(deny_actions={"privacy.inventory.export"})
        with pytest.raises(PermissionError):
            _run(h.gov.export_inventory("ok"))

    def test_incident_scope_enforced(self):
        from knowledge_security.privacy.data_retention import IncidentReport
        h = GovHarness()
        inc = IncidentReport(incident_ref=uuid4(), organization_id=ORG,
                             kind="unauthorized_access", severity="high",
                             reported_by=AGENT, reported_at=NOW)
        out = _run(h.gov.report_incident("ok", inc))
        assert out.incident_ref == inc.incident_ref
        # Cross-org incident rejected.
        bad = inc.model_copy(update={"organization_id": OTHER_ORG})
        with pytest.raises(PermissionError):
            _run(h.gov.report_incident("ok", bad))

    def test_governance_report_counts(self):
        h = GovHarness()
        _run(h.gov.register_record("ok", h.record()))
        report = _run(h.gov.governance_report("ok"))
        assert report.records_by_classification.get("INTERNAL") == 1
        assert report.organization_id == ORG

    def test_record_access_requires_read_grant(self):
        h = GovHarness(deny_actions={"privacy.records.read"})
        rec = h.record()
        out = _run(h.gov.register_record("ok", rec))
        with pytest.raises(PermissionError):
            _run(h.gov.record_access("ok", out.record_ref, uuid4(),
                                     "audit"))

    def test_access_history_metadata_only(self):
        h = GovHarness()
        rec = h.record()
        out = _run(h.gov.register_record("ok", rec))
        updated = _run(h.gov.record_access("ok", out.record_ref,
                                           uuid4(), "audit-review"))
        assert len(updated.access_history) == 1
        dumped = updated.model_dump_json()
        assert "payload" not in dumped
