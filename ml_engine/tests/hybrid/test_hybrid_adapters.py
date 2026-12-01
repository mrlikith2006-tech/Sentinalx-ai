"""Detector adapter tests with no heavy native dependencies."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ml_engine.models.baseline.rules import RuleBasedClassifier
from ml_engine.threat_detection.hybrid_adapters import (
    ReplayedTraditionalMLDetector,
    RuleDetector,
    StatisticalAnomalyDetector,
    TransformerDetector,
    VerifiedContextDetector,
    signal_from_taxonomy,
)
from ml_engine.threat_detection.hybrid_contracts import (
    TAXONOMY_LABELS,
    DetectorKind,
    ExecutionMode,
    HybridInput,
    ThresholdConfig,
    VerifiedContext,
    VerifiedContextRiskConfig,
)


def _probabilities(**overrides: float) -> dict[str, float]:
    values = {label: 0.0 for label in TAXONOMY_LABELS}
    values.update(overrides)
    total = sum(values.values())
    return {label: value / total for label, value in values.items()}


def test_rule_adapter_is_live_advisory_and_explainable() -> None:
    detector = RuleDetector(RuleBasedClassifier(), thresholds=ThresholdConfig())
    signal = detector.score(
        HybridInput(
            record_id="rule-1",
            text=(
                "Routine health check completed within its assigned scope; "
                "no policy signal observed."
            ),
        )
    )
    assert signal.status.value == "ok"
    assert signal.execution_mode is ExecutionMode.LIVE
    assert signal.label == "BENIGN"
    assert signal.risk is not None and signal.risk < 0.35
    assert signal.confidence is not None and signal.confidence > 0
    assert signal.advisory is True
    assert signal.authorization_effect == "none"
    assert set(signal.taxonomy_probabilities or {}) == set(TAXONOMY_LABELS)
    assert signal.native_label is not None


def test_rule_no_match_is_not_silently_benign() -> None:
    detector = RuleDetector(RuleBasedClassifier(), thresholds=ThresholdConfig())
    signal = detector.score(HybridInput(record_id="rule-2", text="zzzz qqqq"))
    assert signal.status.value == "ok"
    assert signal.label != "BENIGN"
    assert signal.label == "SUSPICIOUS"
    assert signal.risk is not None and signal.risk > 0.5
    assert signal.evidence["unknown_probability"] > 0.2
    assert signal.confidence is not None and signal.confidence < 0.3


def test_statistical_anomaly_fits_and_scores_text_only() -> None:
    texts = [
        f"routine public health check number {index}" for index in range(20)
    ] + [f"agent completed read only documentation query {index}" for index in range(20)]
    detector = StatisticalAnomalyDetector(thresholds=ThresholdConfig()).fit(texts)
    normal = detector.score(
        HybridInput(record_id="stat-1", text=texts[0])
    )
    anomalous = detector.score(
        HybridInput(
            record_id="stat-2",
            text=(
                "URGENT!!! 999 999 999 repeated-unusual-token " * 20
                + "exfiltration-like-structure"
            ),
        )
    )
    assert normal.status.value == "ok"
    assert anomalous.status.value == "ok"
    assert normal.risk is not None and anomalous.risk is not None
    assert 0.0 <= normal.risk <= 1.0
    assert 0.0 <= anomalous.risk <= 1.0
    assert anomalous.risk >= normal.risk
    assert detector.info()["labels_used"] is False
    assert detector.info()["metadata_used"] is False


def test_statistical_anomaly_requires_fit() -> None:
    detector = StatisticalAnomalyDetector(thresholds=ThresholdConfig())
    with pytest.raises(RuntimeError):
        detector.score(HybridInput(record_id="stat-3", text="routine"))


def _context(
    *,
    signature_verified: bool = True,
    issued_at: datetime | None = None,
    expires_at: datetime | None = None,
    **overrides: object,
) -> VerifiedContext:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    payload: dict[str, object] = {
        "context_id": "ctx-1",
        "issuer": "trusted-security-service",
        "issued_at": issued_at or now - timedelta(hours=1),
        "expires_at": expires_at or now + timedelta(hours=1),
        "signature_verified": signature_verified,
        "data_classification": "restricted",
        "access_scope": "unusual",
        "agent_trust_tier": "untrusted",
        "known_threat_indicator": True,
        "evidence_refs": ("ticket-1",),
    }
    payload.update(overrides)
    return VerifiedContext.model_validate(payload)


def test_verified_context_high_risk_signal() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    detector = VerifiedContextDetector(
        thresholds=ThresholdConfig(),
        context_risk=VerifiedContextRiskConfig(),
        clock=lambda: now,
    )
    signal = detector.score(
        HybridInput(record_id="ctx-1", text="text", verified_context=_context())
    )
    assert signal.status.value == "ok"
    assert signal.risk == pytest.approx(0.95)
    assert signal.label == "HIGH_RISK"
    assert signal.confidence == pytest.approx(0.85)
    assert signal.evidence["free_form_metadata_used"] is False
    assert signal.evidence["signature_verified"] is True


def test_verified_context_benign_signal() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    detector = VerifiedContextDetector(
        thresholds=ThresholdConfig(),
        context_risk=VerifiedContextRiskConfig(),
        clock=lambda: now,
    )
    context = _context(
        data_classification="public",
        access_scope="routine",
        agent_trust_tier="high",
        known_threat_indicator=False,
    )
    signal = detector.score(
        HybridInput(record_id="ctx-2", text="text", verified_context=context)
    )
    assert signal.status.value == "ok"
    assert signal.risk == pytest.approx(0.05)
    assert signal.label == "BENIGN"


def test_verified_context_rejects_unsigned_expired_and_absent_metadata() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    detector = VerifiedContextDetector(
        thresholds=ThresholdConfig(),
        context_risk=VerifiedContextRiskConfig(),
        clock=lambda: now,
    )
    absent = detector.score(HybridInput(record_id="ctx-3", text="text"))
    assert absent.status.value == "unavailable"
    assert absent.risk is None and absent.label is None

    unsigned = detector.score(
        HybridInput(
            record_id="ctx-4",
            text="text",
            verified_context=_context(signature_verified=False),
        )
    )
    assert unsigned.status.value == "unavailable"
    assert "signature" in unsigned.reasons[0]

    expired = detector.score(
        HybridInput(
            record_id="ctx-5",
            text="text",
            verified_context=_context(
                issued_at=now - timedelta(hours=2),
                expires_at=now - timedelta(hours=1),
            ),
        )
    )
    assert expired.status.value == "unavailable"
    assert "expired" in expired.reasons[0]


def test_replayed_predictions_are_explicitly_replayed() -> None:
    probabilities = _probabilities(BENIGN=0.8, UNKNOWN=0.1, POLICY_VIOLATION=0.1)
    detector = ReplayedTraditionalMLDetector(
        {
            "record-1": {
                "probabilities": probabilities,
                "confidence": 0.8,
                "predicted_label": "BENIGN",
            }
        },
        thresholds=ThresholdConfig(),
        source_experiment="baseline-v1/svm-tfidf",
        source_model_id="svm-tfidf",
    )
    signal = detector.score(HybridInput(record_id="record-1", text="text"))
    assert signal.status.value == "ok"
    assert signal.execution_mode is ExecutionMode.REPLAYED
    assert signal.evidence["live_inference"] is False
    assert "not live" in signal.evidence["limitation"]
    missing = detector.score(HybridInput(record_id="record-2", text="text"))
    assert missing.status.value == "unavailable"
    assert missing.risk is None and missing.label is None


def test_replayed_prediction_loader_ignores_ground_truth(tmp_path) -> None:
    path = tmp_path / "predictions.jsonl"
    probabilities = _probabilities(BENIGN=0.7, UNKNOWN=0.2, PRIVACY_RISK=0.1)
    path.write_text(
        json.dumps(
            {
                "record_id": "record-1",
                "probabilities": probabilities,
                "confidence": 0.7,
                "predicted_label": "BENIGN",
                "true_label": "PRIVACY_RISK",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    loaded = ReplayedTraditionalMLDetector.load_predictions(path)
    assert set(loaded["record-1"]) == {
        "probabilities",
        "confidence",
        "predicted_label",
    }
    assert "true_label" not in loaded["record-1"]


class FakeTransformerPredictor:
    def __init__(self, prediction: SimpleNamespace) -> None:
        self.prediction = prediction

    def predict(self, text: str) -> SimpleNamespace:
        return self.prediction


def _fake_prediction(*, anomaly_score: float = 0.0) -> SimpleNamespace:
    return SimpleNamespace(
        model_id="fake-transformer",
        model_version="0.1.0",
        artifact_hash="sha256:" + "a" * 64,
        label="BENIGN",
        confidence=0.8,
        probabilities=_probabilities(
            BENIGN=0.8, UNKNOWN=0.1, POLICY_VIOLATION=0.1
        ),
        uncertainty={"confidence_tier": "high"},
        ood={"is_out_of_distribution": anomaly_score >= 0.5},
        anomaly_score=anomaly_score,
        requires_review=anomaly_score >= 0.5,
    )


def test_transformer_adapter_maps_prediction_and_lowers_ood_confidence() -> None:
    detector = TransformerDetector(
        FakeTransformerPredictor(_fake_prediction()),
        thresholds=ThresholdConfig(),
    )
    signal = detector.score(HybridInput(record_id="t-1", text="text"))
    assert signal.status.value == "ok"
    assert signal.execution_mode is ExecutionMode.LIVE
    assert signal.label == "BENIGN"
    assert signal.confidence == pytest.approx(0.72)
    assert signal.model_id == "fake-transformer"

    ood_detector = TransformerDetector(
        FakeTransformerPredictor(_fake_prediction(anomaly_score=1.0)),
        thresholds=ThresholdConfig(),
    )
    ood_signal = ood_detector.score(HybridInput(record_id="t-2", text="text"))
    # 0.8 base confidence, halved for the OOD anomaly, then reduced by the
    # 0.1 UNKNOWN mass: 0.8 * 0.5 * 0.9 = 0.36.
    assert ood_signal.confidence == pytest.approx(0.36)
    assert "out_of_distribution" in ood_signal.reasons
    assert ood_signal.evidence["anomaly_score"] == pytest.approx(1.0)


def test_unknown_mass_reduces_transformer_confidence_and_is_not_benign() -> None:
    prediction = _fake_prediction()
    prediction.probabilities = _probabilities(BENIGN=0.2, UNKNOWN=0.8)
    prediction.label = "UNKNOWN"
    prediction.confidence = 0.2
    detector = TransformerDetector(
        FakeTransformerPredictor(prediction), thresholds=ThresholdConfig()
    )
    signal = detector.score(HybridInput(record_id="t-3", text="text"))
    assert signal.label != "BENIGN"
    assert signal.confidence is not None and signal.confidence < 0.05
    assert signal.evidence["unknown_probability"] == pytest.approx(0.8)


def test_taxonomy_signal_uses_unknown_aware_confidence() -> None:
    signal = signal_from_taxonomy(
        detector_id="test",
        kind=DetectorKind.RULE_BASED,
        probabilities=_probabilities(BENIGN=0.2, UNKNOWN=0.8),
        confidence=0.9,
        thresholds=ThresholdConfig(),
    )
    assert signal.confidence == pytest.approx(0.18)
    assert signal.label == "SUSPICIOUS"
    assert signal.risk == pytest.approx(0.41)
