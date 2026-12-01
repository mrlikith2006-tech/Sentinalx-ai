"""Hybrid ensemble behavior: coverage, timeout, fallback, disagreement, health."""
from __future__ import annotations

import pytest
from hybrid_test_helpers import (
    FakeDetector,
    ManualClock,
    make_config,
    make_signal,
)

from ml_engine.threat_detection.hybrid_contracts import (
    DetectorKind,
    DetectorStatus,
    HybridInput,
)
from ml_engine.threat_detection.hybrid_detector import (
    HybridDetectorError,
    HybridSecurityDetector,
)

RULE = DetectorKind.RULE_BASED
TRANSFORMER = DetectorKind.TRANSFORMER
TRADITIONAL = DetectorKind.TRADITIONAL_ML


def _item(record_id: str = "record-1") -> HybridInput:
    return HybridInput(record_id=record_id, text="routine request")


def test_unavailable_detectors_do_not_become_benign() -> None:
    config = make_config([("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)])
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal(
                "rule_keyword",
                RULE,
                status=DetectorStatus.UNAVAILABLE,
                reasons=("known_outage",),
            ),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal(
                "transformer",
                TRANSFORMER,
                status=DetectorStatus.UNAVAILABLE,
                reasons=("model_not_loaded",),
            ),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.label == "UNKNOWN"
    assert assessment.risk_score is None
    assert assessment.coverage == 0.0
    assert assessment.evidence_sufficient is False
    assert assessment.to_central_risk_observations() == {}
    assert all(
        signal.status is DetectorStatus.UNAVAILABLE for signal in assessment.signals
    )


def test_insufficient_coverage_forces_unknown_even_for_benign_risk() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        min_coverage=0.65,
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.01, confidence=1.0),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal(
                "transformer",
                TRANSFORMER,
                status=DetectorStatus.UNAVAILABLE,
                reasons=("artifact_missing",),
            ),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.label == "UNKNOWN"
    assert assessment.risk_score == pytest.approx(0.01)
    assert assessment.coverage == pytest.approx(0.5)
    assert assessment.evidence_sufficient is False
    assert any("insufficient_evidence" in reason for reason in assessment.reasons)
    assert assessment.to_central_risk_observations() == {}


def test_full_coverage_benign_exports_advisory_threat_observation() -> None:
    config = make_config([("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)])
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.05, confidence=0.9),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal("transformer", TRANSFORMER, risk=0.05, confidence=0.9),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.label == "BENIGN"
    assert assessment.coverage == pytest.approx(0.9)
    assert assessment.confidence == pytest.approx(0.81)
    observations = assessment.to_central_risk_observations()
    assert set(observations) == {"threat"}
    observation = observations["threat"]
    assert observation["available"] is True
    assert observation["value"] == pytest.approx(0.05)
    assert observation["scale"] == "unit"
    assert observation["confidence"] == pytest.approx(0.81)
    assert observation["observed_at"].tzinfo is not None


def test_confidence_aware_aggregation_lets_reliable_benign_evidence_dominate() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        min_coverage=0.4,
        disagreement_overrides={"unknown_on_severe": False},
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.9, confidence=0.1),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal("transformer", TRANSFORMER, risk=0.1, confidence=0.9),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.risk_score == pytest.approx(0.18)
    assert assessment.label == "BENIGN"
    assert assessment.disagreement.max_pairwise_delta == pytest.approx(0.8)


def test_severe_disagreement_forces_unknown_unless_disabled() -> None:
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.95, confidence=1.0),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal("transformer", TRANSFORMER, risk=0.05, confidence=1.0),
        ),
    }
    config = make_config([("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)])
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.risk_score == pytest.approx(0.5)
    assert assessment.disagreement.severe is True
    assert assessment.disagreement.conflicting_labels is True
    assert assessment.label == "UNKNOWN"
    assert any("severe_disagreement" in reason for reason in assessment.reasons)

    permissive = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        disagreement_overrides={"unknown_on_severe": False},
    )
    assessment = HybridSecurityDetector(permissive, detectors).assess(_item())
    assert assessment.label == "SUSPICIOUS"


def test_timeout_is_explicit_and_reduces_coverage() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        timeout_seconds=0.05,
    )
    slow = FakeDetector(
        "transformer",
        TRANSFORMER,
        result=make_signal("transformer", TRANSFORMER, risk=0.9, confidence=1.0),
        delay=0.2,
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.05, confidence=1.0),
        ),
        "transformer": slow,
    }
    engine = HybridSecurityDetector(config, detectors)
    assessment = engine.assess(_item())
    transformer_signal = next(
        signal for signal in assessment.signals if signal.detector_id == "transformer"
    )
    assert transformer_signal.status is DetectorStatus.TIMEOUT
    assert transformer_signal.risk is None
    assert assessment.coverage == pytest.approx(0.5)
    assert assessment.label == "UNKNOWN"
    health = {item.detector_id: item for item in engine.health()}
    assert health["transformer"].timeouts == 1
    assert health["transformer"].failures == 1


def test_circuit_breaker_opens_skips_and_recovers() -> None:
    clock = ManualClock()
    config = make_config(
        [("transformer", TRANSFORMER, 1.0)],
        failure_threshold=1,
        cooldown_seconds=10.0,
    )

    class FlakyDetector(FakeDetector):
        def score(self, item):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary failure")
            return make_signal("transformer", TRANSFORMER, risk=0.1, confidence=0.9)

    flaky = FlakyDetector("transformer", TRANSFORMER)
    engine = HybridSecurityDetector(
        config, {"transformer": flaky}, clock=clock
    )
    first = engine.assess(_item())
    assert first.label == "UNKNOWN"
    assert engine.health()[0].state == "open"
    second = engine.assess(_item())
    assert second.label == "UNKNOWN"
    assert flaky.calls == 1
    assert second.signals[0].status is DetectorStatus.UNAVAILABLE
    assert second.signals[0].reasons == ("detector_circuit_open",)

    clock.advance(seconds=11)
    third = engine.assess(_item())
    assert flaky.calls == 2
    assert third.label == "BENIGN"
    assert engine.health()[0].state == "closed"
    assert engine.health()[0].successes == 1
    assert engine.health()[0].failures == 1


def test_fallback_is_used_with_penalty_and_traceable() -> None:
    config = make_config(
        [("transformer", TRANSFORMER, 1.0)],
        fallback=("transformer", "rule_keyword", 1.0),
    )
    primary = FakeDetector(
        "transformer", TRANSFORMER, error=RuntimeError("model crashed")
    )
    fallback = FakeDetector(
        "rule_keyword",
        RULE,
        result=make_signal("rule_keyword", RULE, risk=0.9, confidence=0.8),
    )
    engine = HybridSecurityDetector(
        config, {"transformer": primary, "rule_keyword": fallback}
    )
    assessment = engine.assess(_item())
    signal = assessment.signals[0]
    assert signal.status is DetectorStatus.OK
    assert signal.source_detector_id == "rule_keyword"
    assert signal.evidence["fallback_used"] is True
    assert signal.evidence["fallback_from"] == "rule_keyword"
    assert signal.confidence == pytest.approx(0.8)
    assert assessment.label == "HIGH_RISK"
    assert any("fallback_evidence_used" in reason for reason in assessment.reasons)
    health = {item.detector_id: item for item in engine.health()}
    assert health["transformer"].failures == 1
    assert health["rule_keyword"].successes == 1


def test_fallback_penalty_reduces_effective_confidence() -> None:
    config = make_config(
        [("transformer", TRANSFORMER, 1.0)],
        fallback=("transformer", "rule_keyword", 0.5),
        min_coverage=0.3,
    )
    primary = FakeDetector("transformer", TRANSFORMER, error=RuntimeError("boom"))
    fallback = FakeDetector(
        "rule_keyword",
        RULE,
        result=make_signal("rule_keyword", RULE, risk=0.9, confidence=0.8),
    )
    assessment = HybridSecurityDetector(
        config, {"transformer": primary, "rule_keyword": fallback}
    ).assess(_item())
    assert assessment.signals[0].confidence == pytest.approx(0.4)
    assert assessment.coverage == pytest.approx(0.4)


def test_fallback_is_not_reused_when_already_in_the_ensemble() -> None:
    config = make_config(
        [("transformer", TRANSFORMER, 0.5), ("rule_keyword", RULE, 0.5)],
        fallback=("transformer", "rule_keyword", 0.5),
        min_coverage=0.4,
    )
    primary = FakeDetector("transformer", TRANSFORMER, error=RuntimeError("boom"))
    fallback_slot = FakeDetector(
        "rule_keyword",
        RULE,
        result=make_signal("rule_keyword", RULE, risk=0.05, confidence=1.0),
    )
    assessment = HybridSecurityDetector(
        config, {"transformer": primary, "rule_keyword": fallback_slot}
    ).assess(_item())
    transformer_signal = next(
        signal for signal in assessment.signals if signal.detector_id == "transformer"
    )
    assert transformer_signal.status is DetectorStatus.ERROR
    assert "fallback_already_in_ensemble" in transformer_signal.reasons[0]


def test_contributions_are_explainable_and_sum_to_the_aggregate() -> None:
    config = make_config(
        [
            ("rule_keyword", RULE, 0.4),
            ("traditional_ml", TRADITIONAL, 0.3),
            ("transformer", TRANSFORMER, 0.3),
        ],
        min_coverage=0.4,
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.2, confidence=0.9),
        ),
        "traditional_ml": FakeDetector(
            "traditional_ml",
            TRADITIONAL,
            result=make_signal(
                "traditional_ml", TRADITIONAL, risk=0.5, confidence=0.8
            ),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal("transformer", TRANSFORMER, risk=0.8, confidence=0.7),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.risk_score is not None
    assert sum(
        contribution.normalized_share for contribution in assessment.contributions
    ) == pytest.approx(1.0)
    assert sum(
        contribution.contribution or 0.0
        for contribution in assessment.contributions
    ) == pytest.approx(assessment.risk_score)
    assert all(
        contribution.effective_weight
        == pytest.approx(
            contribution.configured_weight * (contribution.confidence or 0.0)
        )
        for contribution in assessment.contributions
    )


def test_unavailable_contribution_has_no_share_or_score() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)]
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.05, confidence=1.0),
        ),
        "transformer": FakeDetector(
            "transformer",
            TRANSFORMER,
            result=make_signal(
                "transformer",
                TRANSFORMER,
                status=DetectorStatus.UNAVAILABLE,
                reasons=("missing",),
            ),
        ),
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    transformer = next(
        contribution
        for contribution in assessment.contributions
        if contribution.detector_id == "transformer"
    )
    assert transformer.effective_weight == 0.0
    assert transformer.normalized_share == 0.0
    assert transformer.contribution is None
    assert transformer.risk is None
    assert transformer.label is None


def test_high_uncertainty_forces_unknown_unless_disabled() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        uncertainty_overrides={
            "moderate_threshold": 0.05,
            "high_threshold": 0.10,
            "unknown_on_high": True,
        },
    )
    detectors = {
        detector_id: FakeDetector(
            detector_id,
            kind,
            result=make_signal(detector_id, kind, risk=0.3, confidence=0.9),
        )
        for detector_id, kind in (("rule_keyword", RULE), ("transformer", TRANSFORMER))
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.uncertainty.tier == "high"
    # coverage 0.9 -> 0.04, ambiguity 0.6 -> 0.12, low disagreement -> 0.16.
    assert assessment.uncertainty.score == pytest.approx(0.16)
    assert assessment.label == "UNKNOWN"
    assert any("high_uncertainty" in reason for reason in assessment.reasons)

    permissive = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)],
        uncertainty_overrides={
            "moderate_threshold": 0.05,
            "high_threshold": 0.10,
            "unknown_on_high": False,
        },
    )
    assessment = HybridSecurityDetector(permissive, detectors).assess(_item())
    assert assessment.label == "BENIGN"


def test_missing_precomputed_signal_is_explicitly_unavailable() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)]
    )
    signal = make_signal("rule_keyword", RULE, risk=0.05, confidence=1.0)
    assessment = HybridSecurityDetector(config, {}).assess_with_signals(
        _item(), [signal]
    )
    assert assessment.label == "UNKNOWN"
    assert assessment.coverage == pytest.approx(0.5)
    missing = next(
        item for item in assessment.signals if item.detector_id == "transformer"
    )
    assert missing.status is DetectorStatus.UNAVAILABLE
    assert missing.reasons == ("signal_not_supplied",)


def test_duplicate_precomputed_signals_are_rejected() -> None:
    config = make_config(
        [("rule_keyword", RULE, 0.5), ("transformer", TRANSFORMER, 0.5)]
    )
    signal = make_signal("rule_keyword", RULE)
    with pytest.raises(HybridDetectorError):
        HybridSecurityDetector(config, {}).assess_with_signals(
            _item(), [signal, signal]
        )


def test_health_and_info_are_monotonic_and_advisory() -> None:
    config = make_config(
        [("rule_keyword", RULE, 1.0)], min_coverage=0.5
    )
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.05, confidence=0.9),
        )
    }
    engine = HybridSecurityDetector(config, detectors)
    engine.assess(_item("r1"))
    engine.assess(_item("r2"))
    health = engine.health()[0]
    assert health.total_calls == 2
    assert health.successes == 2
    assert health.consecutive_failures == 0
    assert health.last_latency_ms is not None
    info = engine.info()
    assert info["advisory"] is True
    assert info["authorization_effect"] == "none"
    assert info["config_fingerprint"].startswith("sha256:")
    assert not hasattr(engine, "authorize")
    assert not hasattr(engine, "deny")
    assert not hasattr(engine, "grant")


def test_assessment_has_no_authorization_surface() -> None:
    config = make_config([("rule_keyword", RULE, 1.0)])
    detectors = {
        "rule_keyword": FakeDetector(
            "rule_keyword",
            RULE,
            result=make_signal("rule_keyword", RULE, risk=0.05, confidence=0.9),
        )
    }
    assessment = HybridSecurityDetector(config, detectors).assess(_item())
    assert assessment.advisory is True
    assert assessment.authorization_effect == "none"
    assert not hasattr(assessment, "authorize")
    assert not hasattr(assessment, "deny")
    assert assessment.advisory_boundary()["advisory_only"] is True
