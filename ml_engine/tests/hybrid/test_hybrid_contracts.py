"""Versioned hybrid contracts and advisory-boundary tests."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from ml_engine.threat_detection.hybrid_contracts import (
    DetectorKind,
    DetectorSignal,
    DetectorStatus,
    EnsembleConfig,
    ExecutionMode,
    HybridContractError,
    ThresholdConfig,
    VerifiedContext,
    ground_truth_to_hybrid,
    load_ensemble_config,
    risk_to_label,
)

CONFIG_PATH = (
    Path(__file__).resolve().parents[2] / "configs" / "hybrid_v1.json"
)


def test_canonical_config_loads_and_fingerprints() -> None:
    config = load_ensemble_config(CONFIG_PATH)
    assert config.ensemble_id == "hybrid-security-v1"
    assert config.config_version == "1.0.0"
    assert [detector.detector_id for detector in config.detectors] == [
        "rule_keyword",
        "traditional_ml",
        "transformer",
        "statistical_anomaly",
        "verified_context",
    ]
    assert sum(detector.weight for detector in config.detectors) == pytest.approx(1.0)
    assert config.advisory_only is True
    assert config.authorization_effect == "none"
    assert config.fingerprint().startswith("sha256:")
    assert config.fingerprint() == config.fingerprint()


def test_config_rejects_invalid_threshold_order() -> None:
    payload = load_ensemble_config(CONFIG_PATH).model_dump(mode="json")
    payload["thresholds"] = {
        "benign_max": 0.8,
        "suspicious_min": 0.4,
        "high_risk_min": 0.9,
    }
    with pytest.raises(ValidationError):
        EnsembleConfig.model_validate(payload)


def test_config_rejects_authorization_effect() -> None:
    payload = load_ensemble_config(CONFIG_PATH).model_dump(mode="json")
    payload["authorization_effect"] = "grant"
    with pytest.raises(ValidationError):
        EnsembleConfig.model_validate(payload)


def test_config_rejects_duplicate_detectors() -> None:
    payload = load_ensemble_config(CONFIG_PATH).model_dump(mode="json")
    payload["detectors"] = [
        {
            "detector_id": "rule_keyword",
            "kind": "rule_based",
            "weight": 1.0,
            "timeout_seconds": 1.0,
        },
        {
            "detector_id": "rule_keyword",
            "kind": "rule_based",
            "weight": 0.1,
            "timeout_seconds": 1.0,
        },
    ]
    with pytest.raises(ValidationError):
        EnsembleConfig.model_validate(payload)


def test_config_weights_cannot_exceed_one() -> None:
    payload = load_ensemble_config(CONFIG_PATH).model_dump(mode="json")
    payload["detectors"] = [
        {
            "detector_id": "rule_keyword",
            "kind": "rule_based",
            "weight": 0.9,
            "timeout_seconds": 1.0,
        },
        {
            "detector_id": "transformer",
            "kind": "transformer",
            "weight": 0.2,
            "timeout_seconds": 1.0,
        },
    ]
    with pytest.raises(ValidationError):
        EnsembleConfig.model_validate(payload)


def test_unavailable_signal_cannot_carry_risk_or_benign_label() -> None:
    with pytest.raises(ValidationError):
        DetectorSignal(
            detector_id="rule_keyword",
            kind=DetectorKind.RULE_BASED,
            status=DetectorStatus.UNAVAILABLE,
            execution_mode=ExecutionMode.NONE,
            risk=0.1,
            confidence=0.5,
            label="BENIGN",
        )


def test_usable_signal_requires_execution_mode_and_label() -> None:
    with pytest.raises(ValidationError):
        DetectorSignal(
            detector_id="rule_keyword",
            kind=DetectorKind.RULE_BASED,
            status=DetectorStatus.OK,
            execution_mode=ExecutionMode.NONE,
            risk=0.1,
            confidence=0.5,
            label="BENIGN",
        )
    with pytest.raises(ValidationError):
        DetectorSignal(
            detector_id="rule_keyword",
            kind=DetectorKind.RULE_BASED,
            status=DetectorStatus.OK,
            execution_mode=ExecutionMode.LIVE,
            risk=0.1,
            confidence=0.5,
        )


def test_risk_to_label_boundaries_and_gap() -> None:
    thresholds = ThresholdConfig()
    assert risk_to_label(0.0, thresholds) == "BENIGN"
    assert risk_to_label(0.3499, thresholds) == "BENIGN"
    assert risk_to_label(0.35, thresholds) == "SUSPICIOUS"
    assert risk_to_label(0.7499, thresholds) == "SUSPICIOUS"
    assert risk_to_label(0.75, thresholds) == "HIGH_RISK"
    assert risk_to_label(1.0, thresholds) == "HIGH_RISK"

    gapped = ThresholdConfig(
        benign_max=0.2, suspicious_min=0.5, high_risk_min=0.8
    )
    assert risk_to_label(0.3, gapped) == "UNKNOWN"


def test_ablation_configs_preserve_weights_and_change_fingerprint() -> None:
    config = load_ensemble_config(CONFIG_PATH)
    without_transformer = config.with_excluded("transformer")
    assert without_transformer.fingerprint() != config.fingerprint()
    assert sum(detector.weight for detector in without_transformer.detectors) == (
        pytest.approx(0.65)
    )
    only_rule = config.with_only("rule_keyword")
    assert len(only_rule.detectors) == 1
    assert only_rule.detectors[0].weight == pytest.approx(0.15)
    with pytest.raises(HybridContractError):
        config.with_excluded(*(detector.detector_id for detector in config.detectors))


def test_ground_truth_mapping_is_explicit() -> None:
    assert ground_truth_to_hybrid("BENIGN") == "BENIGN"
    assert ground_truth_to_hybrid("BEHAVIORAL_ANOMALY") == "SUSPICIOUS"
    assert ground_truth_to_hybrid("SUSPICIOUS_INPUT") == "SUSPICIOUS"
    assert ground_truth_to_hybrid("POLICY_VIOLATION") == "HIGH_RISK"
    assert ground_truth_to_hybrid("PRIVACY_RISK") == "HIGH_RISK"
    assert ground_truth_to_hybrid("UNKNOWN") == "UNKNOWN"


def test_verified_context_requires_ordered_window() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        VerifiedContext(
            context_id="ctx-1",
            issuer="test",
            issued_at=now,
            expires_at=now - timedelta(seconds=1),
            signature_verified=True,
        )
