"""Phase 4 knowledge-security QA: source trust assessment, missing
evidence handling, and the SourceRegistry catalog used by the gateway.

Trust is evidence about provenance — it must never act as an access
grant. All fixtures are synthetic.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from knowledge_security.rag_security.contracts import Document, Source
from knowledge_security.rag_security.source_trust import (
    FactorEvidence,
    HumanAdjustment,
    SourceMetadata,
    SourceRegistry,
    SourceSnapshot,
    TrustAssessment,
    TrustConfig,
    assess_source,
    review_digest,
)

pytestmark = [pytest.mark.unit]

NOW = datetime(2026, 12, 6, tzinfo=UTC)


def _evidence(value=1.0, age=0, confidence=1.0):
    return FactorEvidence(evidence_ref=UUID(int=10), value=value,
                          confidence=confidence,
                          observed_at=NOW - timedelta(seconds=age))


def _metadata(**kw):
    base = {"source_ref": UUID(int=1), "publisher_ref": UUID(int=2),
                "provenance_ref": UUID(int=3), "display_name": "Synthetic source",
                "revision_ref": UUID(int=4), "content_updated_at": NOW,
                "verification_status": "verified", "verification": _evidence(),
                "provenance": _evidence(), "integrity": _evidence(),
                "consistency": _evidence()}
    base.update(kw)
    return SourceMetadata(**base)


def _snapshot(reviewed=True, **kw):
    base = {"organization_id": UUID(int=7), "version": 1,
                "registered_by": UUID(int=8), "registered_at": NOW,
                "metadata": _metadata(), "adjustment": None}
    if reviewed:
        base["adjustment"] = HumanAdjustment(
            reviewer_ref=UUID(int=5), review_ref=UUID(int=6),
            reviewed_at=NOW, expires_at=NOW + timedelta(days=1),
            reliability=1.0, delta=0.0, source_version=1)
    base.update(kw)
    return SourceSnapshot(**base)


class TestTrustClassification:
    @pytest.mark.parametrize("name,reviewed,expected", [
        ("complete", True, "VERIFIED"),
        ("unreviewed", False, "TRUSTED"),
        ("weak_evidence", True, "LIMITED"),
        ("empty_metadata", True, "UNKNOWN"),
    ])
    def test_classifications(self, name, reviewed, expected):
        if name == "weak_evidence":
            snap = _snapshot(reviewed=reviewed, metadata=_metadata(
                provenance=_evidence(0.3), integrity=_evidence(0.3),
                consistency=_evidence(0.3)))
        elif name == "empty_metadata":
            snap = _snapshot(reviewed=False, metadata=SourceMetadata(
                source_ref=UUID(int=1), publisher_ref=UUID(int=2),
                provenance_ref=UUID(int=3), display_name="Synthetic",
                revision_ref=UUID(int=4)))
        else:
            snap = _snapshot(reviewed=reviewed)
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == expected

    def test_revoked_source_is_restricted(self):
        snap = _snapshot(state="revoked")
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == "RESTRICTED"
        assert result.score is None  # restriction is not a numeric score

    def test_suspended_source_is_restricted(self):
        result = assess_source(_snapshot(state="suspended"), TrustConfig(), NOW)
        assert result.classification == "RESTRICTED"

    def test_zero_integrity_evidence_restricts(self):
        snap = _snapshot(metadata=_metadata(integrity=_evidence(0.0)))
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == "RESTRICTED"

    def test_stale_evidence_drops_to_unknown(self):
        stale = _evidence(age=301)  # beyond default 300s TTL
        snap = _snapshot(reviewed=False, metadata=_metadata(
            verification=stale, provenance=stale, integrity=stale,
            consistency=stale))
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == "UNKNOWN"
        assert result.score is None

    def test_future_evidence_not_counted(self):
        future = FactorEvidence(evidence_ref=UUID(int=10), value=1.0,
                                confidence=1.0,
                                observed_at=NOW + timedelta(hours=1))
        snap = _snapshot(reviewed=False, metadata=_metadata(
            verification=future, provenance=future, integrity=future,
            consistency=future))
        result = assess_source(snap, TrustConfig(), NOW)
        by_name = {f.name: f.status for f in result.factors}
        assert by_name["verification"] == "future"
        assert by_name["provenance"] == "future"
        assert by_name["reliability"] == "missing"  # unreviewed
        assert result.classification == "UNKNOWN"

    def test_zero_confidence_evidence_not_counted(self):
        weak = _evidence(confidence=0.0)
        snap = _snapshot(reviewed=False, metadata=_metadata(
            verification=weak, provenance=weak, integrity=weak,
            consistency=weak))
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == "UNKNOWN"

    def test_naive_datetime_rejected(self):
        with pytest.raises(ValueError):
            assess_source(_snapshot(), TrustConfig(),
                          datetime(2026, 12, 6))

    def test_human_adjustment_bounds(self):
        with pytest.raises(ValidationError):
            HumanAdjustment(reviewer_ref=UUID(int=5), review_ref=UUID(int=6),
                            reviewed_at=NOW, expires_at=NOW + timedelta(days=1),
                            reliability=1.0, delta=0.5, source_version=1)

    def test_unverified_cannot_carry_verification_evidence(self):
        with pytest.raises(ValidationError):
            _metadata(verification_status="unverified",
                      verification=_evidence())


class TestTrustCannotGrantAccess:
    def test_assessment_has_no_permission_fields(self):
        result = assess_source(_snapshot(), TrustConfig(), NOW)
        assert isinstance(result, TrustAssessment)
        dumped = result.model_dump()
        for forbidden in ("permitted", "permissions", "grants",
                          "allowed_actions", "access"):
            assert forbidden not in dumped

    def test_missing_evidence_observation_unavailable(self):
        snap = _snapshot(reviewed=False, metadata=SourceMetadata(
            source_ref=UUID(int=1), publisher_ref=UUID(int=2),
            provenance_ref=UUID(int=3), display_name="Synthetic",
            revision_ref=UUID(int=4)))
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.score is None
        assert result.observation().available is False

    def test_verified_requires_review_and_verification_factor(self):
        # Same evidence but no human review -> at most TRUSTED.
        snap = _snapshot(reviewed=False)
        result = assess_source(snap, TrustConfig(), NOW)
        assert result.classification == "TRUSTED"

    def test_integrity_signals_only_export_real_evidence(self):
        result = assess_source(_snapshot(), TrustConfig(), NOW)
        signals = result.integrity_signals()
        assert signals.rag_integrity.available is True
        # A source without integrity evidence exports unavailable, never 0.
        empty = _snapshot(reviewed=False, metadata=SourceMetadata(
            source_ref=UUID(int=1), publisher_ref=UUID(int=2),
            provenance_ref=UUID(int=3), display_name="Synthetic",
            revision_ref=UUID(int=4)))
        result2 = assess_source(empty, TrustConfig(), NOW)
        assert result2.integrity_signals().rag_integrity.available is False


class TestSourceRegistry:
    def _source(self):
        return Source(organization_id=UUID(int=7),
                      collection_ref=uuid4(), source_ref=UUID(int=1),
                      trust=0.9)

    def _doc(self, source, **kw):
        text = "synthetic doc"
        base = {"organization_id": source.organization_id,
                    "collection_ref": source.collection_ref,
                    "source_ref": source.source_ref, "document_ref": uuid4(),
                    "text": text,
                    "digest": __import__("hashlib").sha256(
                        text.encode()).hexdigest()}
        base.update(kw)
        return Document(**base)

    def test_register_and_lookup(self):
        reg = SourceRegistry()
        source = self._source()
        doc = self._doc(source)
        reg.register(source, (doc,))
        assert reg.source(doc) == source
        assert reg.digest(doc) == doc.digest

    def test_scope_mismatch_rejected(self):
        reg = SourceRegistry()
        source = self._source()
        foreign = self._doc(source, collection_ref=uuid4())
        with pytest.raises(ValueError):
            reg.register(source, (foreign,))

    def test_unknown_document_returns_none(self):
        reg = SourceRegistry()
        assert reg.source(self._doc(self._source())) is None


class TestReviewDigest:
    def test_review_digest_deterministic_and_sensitive_free(self):
        payload = {"action": "activate", "version": 3}
        d1 = review_digest("activate", payload)
        d2 = review_digest("activate", dict(payload))
        assert d1 == d2 and len(d1) == 64
        assert review_digest("activate", payload) != \
            review_digest("suspend", payload)
