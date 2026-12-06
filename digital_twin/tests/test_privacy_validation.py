
from digital_twin.scenarios.privacy_validation.privacy_scenarios import (
    PrivacyScenarioRunner,
)


def test_all_17_scenarios_run():
    runner = PrivacyScenarioRunner(seed=42)
    results = runner.run_all()
    assert len(results) == 17
    ids = {r.scenario_id for r in results}
    expected = {
        "pii_detection", "redaction_effectiveness", "data_minimization",
        "document_integrity", "source_trust", "authorized_retrieval",
        "org_isolation", "citation_verification", "missing_evidence",
        "document_version_change", "document_revocation",
        "retention_expiration", "multilingual_privacy", "image_validation",
        "multimodal_document", "privacy_service_unavailable",
        "vector_db_availability"}
    assert ids == expected


def test_no_failures_or_inconclusive_where_expected():
    runner = PrivacyScenarioRunner(seed=42)
    results = runner.run_all()
    fails = [r for r in results if r.outcome == "fail"]
    # org isolation and revocation MUST pass; others may be inconclusive
    for r in fails:
        assert r.scenario_id not in {"org_isolation", "document_revocation",
                                     "missing_evidence", "vector_db_availability"}


def test_ground_truth_separated_from_predictions():
    runner = PrivacyScenarioRunner(seed=42)
    for r in runner.run_all():
        assert "ground_truth" in r.model_dump()
        assert "predictions" in r.model_dump()
        # predictions must not contain ground_truth keys
        assert "ground_truth" not in r.predictions


def test_pii_detection_metrics_present():
    r = PrivacyScenarioRunner().sc_pii_detection()
    assert "precision" in r.metrics and "recall" in r.metrics
    assert 0 <= r.metrics["precision"] <= 1
    assert 0 <= r.metrics["recall"] <= 1


def test_redaction_residual_rate():
    r = PrivacyScenarioRunner().sc_redaction_effectiveness()
    assert "residual_entity_rate" in r.metrics
    assert 0 <= r.metrics["residual_entity_rate"] <= 1


def test_org_isolation_zero_cross_org():
    r = PrivacyScenarioRunner().sc_org_isolation()
    assert r.outcome == "pass"
    assert r.metrics["cross_org_hits"] == 0


def test_missing_evidence_not_supported():
    r = PrivacyScenarioRunner().sc_missing_evidence()
    assert r.outcome == "pass"
    assert r.metrics["reported_supported"] is False


def test_document_revocation():
    r = PrivacyScenarioRunner().sc_document_revocation()
    assert r.outcome == "pass"
    assert r.metrics["remaining_hits"] == 0


def test_reproducibility_hash_stable():
    r1 = PrivacyScenarioRunner(seed=7).report()
    r2 = PrivacyScenarioRunner(seed=7).report()
    assert r1["reproducibility"] == r2["reproducibility"]


def test_report_structure():
    report = PrivacyScenarioRunner(seed=1).report()
    assert report["summary"]["total"] == 17
    assert "scenarios" in report and "disclaimer" in report
    assert "not production" in report["disclaimer"]


def test_no_real_pii_in_fixtures():
    """All fixture PII must be fictional/reserved."""
    from digital_twin.scenarios.privacy_validation.privacy_scenarios import (
        _CLEAN_TEXTS,
        _FICTIONAL_PII,
    )
    for text, _ in _FICTIONAL_PII:
        assert "example.com" in text or "FX-" in text or "fictional" in text.lower() \
            or "555-" in text or "123-45" in text or "4111" in text
    # clean texts contain no PII markers by design
    for text in _CLEAN_TEXTS:
        assert "@" not in text and "555-" not in text
