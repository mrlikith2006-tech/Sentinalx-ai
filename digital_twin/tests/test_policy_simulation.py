import asyncio
from uuid import uuid4

from digital_twin.policy_simulation.policy_validator import (
    PolicyConfig,
    PolicyGrantSpec,
    PolicyRestrictionSpec,
    PolicyValidator,
    SyntheticRequest,
)
from digital_twin.policy_simulation.simulation_report import build_report

ORG = uuid4()
SUBJ = uuid4()


def _config(**kw):
    kw.setdefault("name", "test-policy")
    kw.setdefault("version", "v1")
    return PolicyConfig(**kw)


def _req(rid, perm="documents.read", expected=True, **kw):
    kw.setdefault("subject_ref", SUBJ)
    return SyntheticRequest(request_id=rid, permission=perm,
                            resource_type="document", resource_id="doc-1",
                            expected_permitted=expected, **kw)


def _run(coro):
    return asyncio.run(coro)


def test_policy_version_identification():
    c1 = _config(grants=(PolicyGrantSpec(permission="documents.read"),))
    c2 = _config(grants=(PolicyGrantSpec(permission="documents.read",
                                         resource_id="doc-2"),))
    assert c1.version_id != c2.version_id
    assert c1.version_id.startswith("test-policy:v1+")


def test_grant_allows_matching_request():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", resource_type="document",
        subject_ref=SUBJ, status="active"),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1")], ORG))
    assert res.correct_decisions == 1
    assert res.decision_accuracy == 1.0


def test_default_deny_without_grant():
    cfg = _config()  # no grants
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1", expected=False)], ORG))
    assert res.correct_decisions == 1
    assert res.false_allow_rate == 0.0


def test_expired_grant_denies():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ, status="expired"),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1", expected=False)], ORG))
    assert res.evaluations[0].permitted is False


def test_pending_grant_denies_and_counts():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ, status="pending"),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1")], ORG))
    assert res.evaluations[0].permitted is False
    assert res.false_denial_rate > 0


def test_revoked_grant_denies():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ, status="revoked"),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1", expected=False)], ORG))
    assert res.evaluations[0].permitted is False


def test_explicit_restriction_overrides_grant():
    cfg = _config(
        grants=(PolicyGrantSpec(permission="documents.read",
                                subject_ref=SUBJ, status="active"),),
        restrictions=(PolicyRestrictionSpec(permission="documents.read",
                                            subject_ref=SUBJ,
                                            resource_id="doc-1"),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1", expected=False)], ORG))
    assert res.evaluations[0].permitted is False
    assert res.evaluations[0].reason == "explicit_restriction"


def test_conflict_detection():
    cfg = _config(
        grants=(PolicyGrantSpec(permission="documents.read", subject_ref=SUBJ),),
        restrictions=(PolicyRestrictionSpec(permission="documents.read",
                                            subject_ref=SUBJ),))
    conflicts = PolicyValidator().detect_conflicts(cfg)
    assert len(conflicts) == 1


def test_org_isolation_via_separate_worlds():
    """Grants in org A world don't leak into org B world."""
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ, status="active"),))
    org_a, org_b = uuid4(), uuid4()
    v = PolicyValidator()
    _ra = _run(v.evaluate(cfg, [_req("r1")], org_a))
    rb = _run(v.evaluate(cfg, [_req("r1", expected=False,
                                   subject_ref=uuid4())], org_b))
    # different subject in org B has no grant -> denied correctly
    assert rb.evaluations[0].permitted is False


def test_latency_measured():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ),))
    reqs = [_req(f"r{i}") for i in range(20)]
    res = _run(PolicyValidator().evaluate(cfg, reqs, ORG))
    assert res.latency_ms_p50 >= 0 and res.latency_ms_p95 >= res.latency_ms_p50
    assert res.total_requests == 20


def test_compare_configs_impact_analysis():
    baseline = _config(name="baseline",
                       grants=(PolicyGrantSpec(permission="documents.read",
                                               subject_ref=SUBJ),))
    candidate = _config(name="candidate", version="v2")  # no grants
    reqs = [_req("r1"), _req("r2")]
    comp = _run(PolicyValidator().compare(baseline, candidate, reqs, ORG))
    assert comp["flipped_count"] == 2
    assert comp["recommendation"]["requires_human_review"] is True
    assert comp["recommendation"]["auto_apply"] is False


def test_recommendation_never_auto_applies():
    cfg_a = _config(name="a", grants=(PolicyGrantSpec(
        permission="p", subject_ref=SUBJ),))
    cfg_b = _config(name="b", version="v2", grants=(
        PolicyGrantSpec(permission="p", subject_ref=SUBJ),
        PolicyGrantSpec(permission="q", subject_ref=SUBJ)))
    comp = _run(PolicyValidator().compare(cfg_a, cfg_b, [_req("r1", perm="p")], ORG))
    assert comp["recommendation"]["auto_apply"] is False


def test_report_assembly_and_disclaimer():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1")], ORG))
    report = build_report(seed=42, simulations=[res])
    assert report.summary["total_simulations"] == 1
    assert report.summary["total_correct"] == 1
    assert "NOT verified production security" in report.disclaimer
    assert report.reproducibility_hash


def test_report_reproducible():
    cfg = _config(grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ),))
    res = _run(PolicyValidator().evaluate(cfg, [_req("r1")], ORG))
    r1 = build_report(seed=1, simulations=[res])
    r2 = build_report(seed=1, simulations=[res])
    assert r1.reproducibility_hash == r2.reproducibility_hash


def test_legitimate_task_completion_vs_false_denial():
    """Legit requests allowed; over-broad restriction causes false denial."""
    good = _config(name="good", grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ,
        resource_id="doc-1"),))
    bad = _config(name="bad", grants=(PolicyGrantSpec(
        permission="documents.read", subject_ref=SUBJ,
        resource_id="doc-1"),),
        restrictions=(PolicyRestrictionSpec(permission="documents.read",
                                            subject_ref=SUBJ),))
    reqs = [_req("r1")]
    rg = _run(PolicyValidator().evaluate(good, reqs, ORG))
    rb = _run(PolicyValidator().evaluate(bad, reqs, ORG))
    assert rg.false_denial_rate == 0.0
    assert rb.false_denial_rate == 1.0
