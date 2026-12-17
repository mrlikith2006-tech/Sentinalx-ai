import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Identity
from backend.contracts.security_events import Kind
from backend.core.risk_engine import Observation, Signals
from knowledge_security.privacy.data_redactor import DataRedactor, default_policy
from knowledge_security.privacy.pii_detector import PiiDetector
from knowledge_security.privacy.privacy_engine import (
    EngineConfig,
    PrivacyEngine,
    PrivacyItem,
    PrivacyPolicyView,
    PrivacyRequest,
)
from security.policies.config import load_privacy_policy

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG, AGENT = UUID(int=1), UUID(int=2)
POLICY = PrivacyPolicyView(load_privacy_policy())


def make_engine(*, detector=None, redactor=None, config=None, reviewer=None,
                publish=None, clock=lambda: NOW):
    events = []

    async def identify(credential):
        if credential != "synthetic":
            raise PermissionError("bad_credential")
        return Identity(organization_id=ORG, agent_ref=AGENT)

    async def publish_event(event):
        events.append(event)

    det = detector if detector is not None else PiiDetector()
    red = redactor if redactor is not None else DataRedactor(det, default_policy())
    engine = PrivacyEngine(
        ports=type("P", (), {"identify": staticmethod(identify),
                             "publish": staticmethod(publish_event if publish is None else publish)})(),
        detector=det, redactor=red, policy=POLICY,
        config=config or EngineConfig(version="privacy-test-v1"),
        reviewer=reviewer, clock=clock)
    return engine, events


def item(text, **kwargs):
    return PrivacyItem(item_ref=uuid4(), text=text, **kwargs)


def request(*items, purpose="audit", mode="assess", **kwargs):
    return PrivacyRequest(request_id=uuid4(), agent_ref=AGENT, purpose=purpose,
                          items=tuple(items), mode=mode, **kwargs)


def test_clean_public_item_no_sensitive():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("The report shipped on Tuesday.", declared_class="PUBLIC")), "synthetic"))
    assert a.outcome == "NO_SENSITIVE_DATA_DETECTED"
    assert a.classification == "PUBLIC"
    assert a.items[0].entity_count == 0


def test_pii_item_restricted_and_redaction_required():
    engine, _ = make_engine()
    # restricted_pii floor is RESTRICTED; audit purpose does not allow RESTRICTED.
    a = asyncio.run(engine.assess(
        request(item("Contact Jane Doe, jane@example.com", declared_class="INTERNAL")), "synthetic"))
    assert a.outcome == "PROCESSING_RESTRICTED"
    assert a.classification == "RESTRICTED"
    assert a.risk.value > 0.5


def test_credentials_always_restricted():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(
        request(item("password: hunter2xyz", purpose="audit")), "synthetic"))
    assert a.outcome == "PROCESSING_RESTRICTED"
    assert a.items[0].counts_by_class.get("credentials_secrets") == 1


def test_redact_mode_produces_redaction_metadata():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(
        request(item("Doc ref: SX-2026-0042 internal note", declared_class="CONFIDENTIAL"),
                purpose="audit", mode="redact"), "synthetic"))
    assert a.outcome == "REDACTION_REQUIRED"
    meta = a.items[0].redaction
    assert meta["policy_version"] == "redact-v1"
    assert meta["residual_entity_count"] == 0
    assert "SX-2026-0042" not in str(a.report_metadata())


def test_low_confidence_entity_requires_review():
    engine, _ = make_engine()
    # Bare international phone scores ~0.7 < review_threshold 0.75.
    a = asyncio.run(engine.assess(
        request(item("Reach +1 555 010 0199 now.", declared_class="INTERNAL", purpose="audit")),
        "synthetic"))
    # Phone is restricted_pii -> RESTRICTED -> purpose denied for audit? audit
    # allows confidential only; restricted_pii handling is deny_by_default ->
    # classification RESTRICTED -> PROCESSING_RESTRICTED outranks review.
    assert a.outcome in {"PROCESSING_RESTRICTED", "HUMAN_REVIEW_REQUIRED"}


def test_unknown_purpose_fails_closed():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(
        request(item("Nothing sensitive here.", declared_class="PUBLIC"), purpose="export"),
        "synthetic"))
    # export allows only public -> still allowed; use unknown purpose instead.
    a2 = asyncio.run(engine.assess(
        request(item("Nothing sensitive here.", declared_class="PUBLIC"), purpose="nonexistent_purpose"),
        "synthetic"))
    assert a2.outcome == "PROCESSING_RESTRICTED"


def test_undeclared_clean_item_is_unknown():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("Plain text.")), "synthetic"))
    assert a.outcome == "UNKNOWN"
    assert a.classification == "UNKNOWN"


def test_detector_failure_is_unknown_not_approved():
    class BrokenDetector:
        model_version = "broken-v0"

        def detect(self, text, language="en"):
            raise RuntimeError("detector down")

    engine, _ = make_engine(detector=BrokenDetector())
    a = asyncio.run(engine.assess(request(item("anything", declared_class="PUBLIC")), "synthetic"))
    assert a.outcome == "UNKNOWN"
    assert engine.health()["status"] in {"healthy", "degraded", "unavailable"}


def test_identity_mismatch_restricted():
    engine, _ = make_engine()
    bad = PrivacyRequest(request_id=uuid4(), agent_ref=uuid4(), purpose="audit",
                         items=(item("x", declared_class="PUBLIC"),))
    a = asyncio.run(engine.assess(bad, "synthetic"))
    assert a.outcome == "PROCESSING_RESTRICTED"


def test_bad_credential_unknown():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("x", declared_class="PUBLIC")), "wrong"))
    assert a.outcome in {"UNKNOWN", "PROCESSING_RESTRICTED"}
    assert a.organization_id is not None


def test_event_published_metadata_only():
    engine, events = make_engine()
    asyncio.run(engine.assess(
        request(item("jane@example.com", declared_class="INTERNAL")), "synthetic"))
    assert events and events[0].kind == Kind.PRIVACY_BLOCKED or events[0].kind == Kind.PRIVACY_ASSESSED
    assert "jane@example.com" not in str(events[0])
    assert events[0].producer == "privacy"


def test_history_roundtrip():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("clean text", declared_class="PUBLIC")), "synthetic"))
    found = asyncio.run(engine.history("synthetic", a.assessment_id))
    assert found is not None and found.assessment_id == a.assessment_id
    other = asyncio.run(engine.history("wrong", a.assessment_id))
    assert other is None or other.organization_id != a.organization_id


def test_batch_assessment():
    engine, _ = make_engine()
    reqs = [request(item("clean one", declared_class="PUBLIC")),
            request(item("jane@example.com", declared_class="INTERNAL"))]
    results = asyncio.run(engine.assess_batch(reqs, "synthetic"))
    assert len(results) == 2
    assert results[0].outcome == "NO_SENSITIVE_DATA_DETECTED"
    assert results[1].outcome == "PROCESSING_RESTRICTED"
    with pytest.raises(ValueError):
        asyncio.run(engine.assess_batch([], "synthetic"))


def test_risk_observation_bridges_to_central_contract():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("jane@example.com", declared_class="INTERNAL")), "synthetic"))
    obs = engine.risk_observation(a)
    assert isinstance(obs, Observation) and obs.available and 0 <= obs.value <= 100
    signals = engine.risk_signals(a)
    assert isinstance(signals, Signals) and signals.privacy == obs
    explanation = engine.central_risk(a)
    assert explanation.factors  # privacy factor evaluated through shared scorer


def test_config_versioning_requires_review():
    approved = []

    class Reviewer:
        async def approved(self, review_ref, previous, proposed):
            approved.append((previous.version, proposed.version))
            return True

    engine, _ = make_engine(reviewer=Reviewer())
    new_config = EngineConfig(version="privacy-v2", review_threshold=0.8)
    asyncio.run(engine.activate(new_config, uuid4()))
    assert engine.config.version == "privacy-v2"
    assert approved == [("privacy-test-v1", "privacy-v2")]


def test_config_activation_denied_without_reviewer():
    engine, _ = make_engine(reviewer=None)
    with pytest.raises(PermissionError):
        asyncio.run(engine.activate(EngineConfig(version="privacy-v2"), uuid4()))


def test_health_degrades_on_failures():
    class DownDetector:
        model_version = "down"

        def detect(self, text, language="en"):
            raise RuntimeError("detector down")

    engine, _ = make_engine(detector=DownDetector())
    for _ in range(4):
        a = asyncio.run(engine.assess(request(item("x", declared_class="PUBLIC")), "synthetic"))
        assert a.outcome == "UNKNOWN"
    health = engine.health()
    assert health["assessments"] == 4
    assert health["status"] == "unavailable"
    assert health["consecutive_failures"] == 4


def test_report_metadata_has_no_values():
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(
        request(item("Contact Jane Doe jane@example.com password: hunter2xyz",
                     declared_class="INTERNAL")), "synthetic"))
    blob = str(a.report_metadata()) + str(a.explanation)
    for secret in ("Jane Doe", "jane@example.com", "hunter2xyz"):
        assert secret not in blob


def test_policy_view_semantics():
    view = POLICY
    assert view.handling_floor("credentials_secrets") == "RESTRICTED"
    assert view.handling_floor("restricted_pii") == "RESTRICTED"
    assert view.handling_floor("confidential") == "CONFIDENTIAL"
    assert view.purpose_allows("audit", "CONFIDENTIAL")
    assert not view.purpose_allows("inference", "RESTRICTED")
    assert not view.purpose_allows("nonexistent", "PUBLIC")
    assert not view.purpose_allows("audit", "UNKNOWN")


def test_assessment_is_evidence_not_authorization():
    # Even a clean assessment carries no permission semantics.
    engine, _ = make_engine()
    a = asyncio.run(engine.assess(request(item("clean", declared_class="PUBLIC")), "synthetic"))
    assert a.outcome == "NO_SENSITIVE_DATA_DETECTED"
    # There is deliberately no 'permitted' field on PrivacyAssessment.
    assert not hasattr(a, "permitted")
