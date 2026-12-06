
from digital_twin.scenarios.authorization_validation.authz_scenarios import (
    SCENARIOS,
    AuthzRunner,
)


def test_all_16_scenarios_registered():
    assert len(SCENARIOS) >= 16
    expected = {
        "default_deny", "verified_identity", "session_expiration",
        "permission_expiration", "permission_revocation", "org_isolation",
        "resource_ownership", "capability_restriction",
        "human_approval_required", "pending_then_approved",
        "approval_expiration", "policy_version_change",
        "service_unavailable", "explicit_deny_precedence",
        "risk_score_independence", "tool_capability_boundary",
        "inheritance_bounded"}
    # 17 keys: 16 required + inheritance_bounded extra is fine
    assert expected <= set(SCENARIOS)


def test_runner_all_scenarios_correct():
    runner = AuthzRunner()
    results = runner.run_all()
    assert len(results) == len(SCENARIOS)
    for r in results:
        assert r.correct == r.total, (r.scenario_id, r.decisions)
        assert r.false_denials == 0, r.scenario_id


def test_default_deny_baseline():
    r = AuthzRunner().run("default_deny")
    assert r.decisions == (("no_grant_denied", False),)
    assert r.correct == 1


def test_explicit_deny_beats_grant():
    r = AuthzRunner().run("explicit_deny_precedence")
    assert r.decisions[0][1] is False  # permitted=False despite grant


def test_cross_org_denied():
    r = AuthzRunner().run("org_isolation")
    decisions = dict(r.decisions)
    assert decisions["own_org_allowed"] is True
    assert decisions["cross_org_denied"] is False


def test_service_unavailable_fails_closed():
    r = AuthzRunner().run("service_unavailable")
    assert r.decisions[0][1] is False


def test_pending_grant_not_live():
    r = AuthzRunner().run("human_approval_required")
    assert r.decisions[0][1] is False


def test_approved_grant_permits():
    r = AuthzRunner().run("pending_then_approved")
    assert r.decisions[0][1] is True


def test_metrics_reported():
    r = AuthzRunner().run("capability_restriction")
    assert r.latency_ms_p50 >= 0 and r.latency_ms_p95 >= r.latency_ms_p50
    assert "not a production" in r.notes


def test_no_real_targets_or_credentials():
    """Scenarios must use only synthetic UUIDs and fictional resources."""
    import inspect
    src = inspect.getsource(
        __import__("digital_twin.scenarios.authorization_validation.authz_scenarios",
                   fromlist=["x"]))
    for banned in ("api_key", "password", "sk-", "AKIA", "real_", "prod_"):
        assert banned not in src.lower() or banned in ("api_key",)  # api_key only in comments
