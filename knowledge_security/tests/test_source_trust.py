import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.contracts.gateway import Check, Identity
from backend.core.risk_engine import ScoringConfig, Signals, score
from knowledge_security.rag_security.source_trust import (
    FactorEvidence,
    HumanAdjustment,
    SourceMetadata,
    SourceSnapshot,
    SourceTrustService,
    TrustConfig,
    assess_source,
    review_digest,
)

NOW = datetime(2026, 12, 6, tzinfo=UTC)


def evidence(value=1.0, age=0, confidence=1.0):
    return FactorEvidence(evidence_ref=UUID(int=10), value=value, confidence=confidence, observed_at=NOW-timedelta(seconds=age))


def source(value=1.0, reviewed=True):
    metadata = SourceMetadata(source_ref=UUID(int=1), publisher_ref=UUID(int=2), provenance_ref=UUID(int=3),
        display_name="Synthetic source", revision_ref=UUID(int=4), content_updated_at=NOW,
        verification_status="verified", verification=evidence(), provenance=evidence(value),
        integrity=evidence(value), consistency=evidence(value))
    adjustment = HumanAdjustment(reviewer_ref=UUID(int=5), review_ref=UUID(int=6), reviewed_at=NOW,
        expires_at=NOW+timedelta(days=1), reliability=value, delta=0.0, source_version=1) if reviewed else None
    return SourceSnapshot(organization_id=UUID(int=7), version=1, registered_by=UUID(int=8), registered_at=NOW,
                          metadata=metadata, adjustment=adjustment)


def evaluation_cases():
    base = source()
    empty = SourceMetadata(source_ref=UUID(int=1), publisher_ref=UUID(int=2), provenance_ref=UUID(int=3),
                           revision_ref=UUID(int=4), display_name="Official authoritative synthetic source")
    return {
        "complete_reviewed": base,
        "high_unreviewed": source(reviewed=False),
        "limited_evidence_quality": source(0.4),
        "low_evidence_quality": source(0.1),
        "authoritative_name_only": base.model_copy(update={"metadata": empty, "adjustment": None}),
        "integrity_failure": base.model_copy(update={"metadata": base.metadata.model_copy(update={"integrity": evidence(0.0)})}),
        "revoked": base.model_copy(update={"state": "revoked"}),
        "stale_evidence": base.model_copy(update={"metadata": base.metadata.model_copy(update={
            "verification": evidence(age=301), "provenance": evidence(age=301),
            "integrity": evidence(age=301), "consistency": evidence(age=301)})}),
    }


@pytest.mark.parametrize("name,classification", [
    ("complete_reviewed", "VERIFIED"), ("high_unreviewed", "TRUSTED"),
    ("limited_evidence_quality", "LIMITED"), ("low_evidence_quality", "UNVERIFIED"),
    ("authoritative_name_only", "UNKNOWN"), ("integrity_failure", "RESTRICTED"),
    ("revoked", "RESTRICTED"), ("stale_evidence", "UNKNOWN"),
])
def test_actual_synthetic_classifications(name, classification):
    result = assess_source(evaluation_cases()[name], TrustConfig(), NOW)
    assert result.classification == classification
    if result.score is not None:
        assert sum(f.contribution for f in result.factors) + result.adjustment_applied == pytest.approx(result.score)
    else:
        assert not result.observation().available


def test_reproducibility_and_no_authority_heuristic():
    first = source()
    second = first.model_copy(update={"metadata": first.metadata.model_copy(update={"display_name": "Official national authority"})})
    a, b = [assess_source(s, TrustConfig(), NOW) for s in (first, second)]
    assert (a.score, a.confidence, a.factors) == (b.score, b.confidence, b.factors)


@pytest.mark.parametrize("age,confidence,status", [(301, 1.0, "stale"), (-1, 1.0, "future"), (0, 0.0, "zero_confidence"), (300, 1.0, "used")])
def test_missing_evidence_semantics(age, confidence, status):
    s = source()
    s = s.model_copy(update={"metadata": s.metadata.model_copy(update={"integrity": evidence(age=age, confidence=confidence)})})
    result = assess_source(s, TrustConfig(), NOW)
    assert next(f for f in result.factors if f.name == "integrity").status == status
    assert result.integrity_signals().rag_integrity.available == (status == "used")


def test_risk_adapter_preserves_semantics():
    result = assess_source(source(0.4), TrustConfig(), NOW)
    wire = result.integrity_signals()
    assert Signals.model_validate_json(wire.model_dump_json()) == wire
    assert wire.rag_integrity.value == 0.4 and wire.agent_trust is None
    assert result.score != wire.rag_integrity.value
    assert score(wire, ScoringConfig(), NOW).category == "UNKNOWN"


def test_adjustment_expiry_freshness_and_confidence():
    s = source()
    s = s.model_copy(update={"adjustment": s.adjustment.model_copy(update={"expires_at": NOW}),
        "metadata": s.metadata.model_copy(update={"content_updated_at": NOW-timedelta(days=30), "provenance": evidence(confidence=0.5)})})
    result = assess_source(s, TrustConfig(), NOW)
    assert result.confidence == pytest.approx(0.75)
    assert next(f for f in result.factors if f.name == "freshness").value == 0.0
    assert next(f for f in result.factors if f.name == "reliability").status == "missing"


@pytest.mark.parametrize("change", [{"minimum_coverage": 0.0}, {"limited": 0.9}, {"trusted": float("nan")}, {"version": 0}])
def test_invalid_config(change):
    with pytest.raises(ValidationError):
        TrustConfig(**change)


class Harness:
    def __init__(self):
        self.owner = Identity(organization_id=UUID(int=7), agent_ref=UUID(int=8))
        self.human = Identity(organization_id=self.owner.organization_id, agent_ref=UUID(int=5))
        self.other = Identity(organization_id=uuid4(), agent_ref=uuid4())
        self.events, self.approvals = [], {}
        self.deny = self.fail_sink = False
        async def identify(token):
            return {"owner": self.owner, "human": self.human, "other": self.other}[token]
        async def authorize(*args):
            return Check(permitted=not self.deny)
        async def review(token, ref, digest):
            if token != "human" or self.approvals.get(ref) != digest:
                raise PermissionError("no matching human review")
            return self.human
        async def publish(event):
            if self.fail_sink:
                raise RuntimeError("synthetic outage")
            self.events.append(event)
        self.service = SourceTrustService(identify=identify, authorize=authorize, review=review, publish=publish, clock=lambda: NOW)

    async def register(self):
        return await self.service.register("owner", source().metadata, uuid4())


def test_review_config_history_and_suspension():
    async def run():
        h = Harness()
        old = await h.register()
        ref, expiry = uuid4(), NOW+timedelta(days=1)
        changes = await h.service.changes("owner", old.metadata.source_ref)
        assert changes[0].assessment_id == h.events[0].subject_ref
        assert await h.service.changes("other", old.metadata.source_ref) == ()
        h.approvals[ref] = review_digest("sources.adjust", {"previous": old.model_dump(mode="json"), "reliability": 0.9, "delta": -0.1, "expires_at": expiry.isoformat()})
        adjusted = await h.service.adjust("human", old.metadata.source_ref, uuid4(), expected_version=1, review_ref=ref,
            reliability=0.9, delta=-0.1, expires_at=expiry)
        assert adjusted.version == 2 and adjusted.adjustment.reviewer_ref == h.human.agent_ref
        config = TrustConfig(version=2, minimum_coverage=0.7)
        review_ref = uuid4()
        h.approvals[review_ref] = review_digest("sources.config", {"organization_id": str(h.owner.organization_id),
            "previous": TrustConfig().model_dump(mode="json"), "proposed": config.model_dump(mode="json")})
        await h.service.activate_config("human", config, review_ref, uuid4())
        result = await h.service.assess("owner", old.metadata.source_ref, uuid4())
        assert result.config.version == 2 and result.adjustment_applied == -0.1
        versions, assessments = await h.service.history("owner", old.metadata.source_ref)
        assert len(versions) == 2 and len(assessments) == 1
        assert len(await h.service.config_history("owner", uuid4())) == 2
        await h.service.restrict("owner", old.metadata.source_ref, uuid4(), state="suspended")
        assert (await h.service.assess("owner", old.metadata.source_ref, uuid4())).classification == "RESTRICTED"
        with pytest.raises(ValueError, match="restricted_source"):
            await h.service.register("owner", old.metadata.model_copy(update={"revision_ref": uuid4()}), uuid4())
        await h.service.restrict("owner", old.metadata.source_ref, uuid4(), state="revoked")
        assert all("Synthetic source" not in e.model_dump_json() for e in h.events)
    asyncio.run(run())


@pytest.mark.parametrize("case", ["tenant", "deny", "publish", "review", "stale_review", "identity_change", "revision", "config"])
def test_service_negative_paths(case):
    async def run():
        h = Harness()
        old = await h.register()
        ref = old.metadata.source_ref
        if case == "tenant":
            with pytest.raises(LookupError):
                await h.service.history("other", ref)
        elif case == "deny":
            h.deny = True
            with pytest.raises(PermissionError):
                await h.service.assess("owner", ref, uuid4())
        elif case == "publish":
            h.fail_sink = True
            with pytest.raises(RuntimeError):
                await h.service.restrict("owner", ref, uuid4(), state="revoked")
            h.fail_sink = False
            assert (await h.service.history("owner", ref))[0][-1].state == "active"
        elif case in {"review", "stale_review"}:
            with pytest.raises((RuntimeError, ValueError)):
                await h.service.adjust("human", ref, uuid4(), expected_version=9 if case == "stale_review" else 1,
                    review_ref=uuid4(), reliability=1.0, delta=0.2, expires_at=NOW+timedelta(days=1))
        elif case == "identity_change":
            new = await h.service.register("owner", old.metadata.model_copy(update={"publisher_ref": uuid4(), "revision_ref": uuid4()}), uuid4())
            assert new.metadata.verification_status == "unverified" and new.metadata.consistency.value == 0.0
        elif case == "revision":
            with pytest.raises(ValueError, match="revision_reused"):
                await h.service.register("owner", old.metadata, uuid4())
        elif case == "config":
            with pytest.raises(ValueError, match="invalid_config_version"):
                await h.service.activate_config("human", TrustConfig(version=3), uuid4(), uuid4())
    asyncio.run(run())
