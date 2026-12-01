"""Schema, label, text, metadata and feature determinism tests."""
from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from ml_engine.training.normalization import (
    normalize_label,
    normalize_text,
    redact_sensitive,
    sanitize_metadata,
)
from ml_engine.training.schema import (
    PreprocessingConfig,
    SecurityCategory,
    parse_timestamp,
    stable_seed,
)
from ml_engine.training.tokenization import FeatureExtractor, hashed_features, tokenize


def test_security_taxonomy_is_closed_and_complete() -> None:
    assert SecurityCategory.values() == (
        "BENIGN",
        "SUSPICIOUS_INPUT",
        "POLICY_VIOLATION",
        "PRIVACY_RISK",
        "BEHAVIORAL_ANOMALY",
        "UNKNOWN",
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("benign", SecurityCategory.BENIGN),
        ("prompt-injection", SecurityCategory.SUSPICIOUS_INPUT),
        ("POLICY_VIOLATION", SecurityCategory.POLICY_VIOLATION),
        ("privacy risk", SecurityCategory.PRIVACY_RISK),
        ("behavior_anomaly", SecurityCategory.BEHAVIORAL_ANOMALY),
        ("unlabeled", SecurityCategory.UNKNOWN),
    ],
)
def test_label_aliases_normalize(value: str, expected: SecurityCategory) -> None:
    assert normalize_label(value) is expected


def test_unknown_label_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported label"):
        normalize_label("innovative-new-label")


def test_text_normalization_nfkc_whitespace_and_control_characters() -> None:
    result = normalize_text("  \uff21  \x00  B\n")
    assert result.text == "a b"
    assert result.truncated is False


def test_text_normalization_truncates_on_word_boundary() -> None:
    result = normalize_text("alpha beta gamma", max_chars=10)
    assert result.text == "alpha beta"
    assert result.truncated is True


def test_redaction_removes_common_identifiers() -> None:
    text = (
        "contact analyst@example.test and use "
        "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJhIn0.signature123"
    )
    result = redact_sensitive(text)
    assert "analyst@example.test" not in result.text
    assert "eyJhbGci" not in result.text
    assert result.counts["EMAIL"] == 1
    assert result.counts["JWT"] == 1


def test_metadata_drops_sensitive_keys_and_redacts_values() -> None:
    cleaned = sanitize_metadata(
        {
            "event_type": "policy_check",
            "password": "must-not-survive",
            "api_token": "must-not-survive",
            "contact": "person@example.test",
            "attempts": 3,
            "synthetic": True,
        }
    )
    assert "password" not in cleaned
    assert "api_token" not in cleaned
    assert cleaned["attempts"] == "3"
    assert cleaned["synthetic"] == "true"
    assert "person@example.test" not in cleaned["contact"]


def test_timestamp_parsing_normalizes_utc_and_naive_values() -> None:
    assert parse_timestamp("2025-01-01T00:00:00Z").isoformat() == "2025-01-01T00:00:00+00:00"
    assert parse_timestamp("2025-01-01T00:00:00").isoformat() == "2025-01-01T00:00:00+00:00"


def test_stable_seed_is_reproducible_and_operation_specific() -> None:
    assert stable_seed(7, "split", "train") == stable_seed(7, "split", "train")
    assert stable_seed(7, "split", "train") != stable_seed(7, "split", "test")
    assert stable_seed(8, "split", "train") != stable_seed(7, "split", "train")


def test_config_requires_ratios_to_sum_to_one() -> None:
    with pytest.raises(ValidationError):
        PreprocessingConfig(train_ratio=0.8, validation_ratio=0.2, test_ratio=0.2)


def test_tokenizer_is_bounded_and_deterministic() -> None:
    tokens = tokenize("policy.check denied: tool_call", max_tokens=2)
    assert tokens == ("policy.check", "denied")
    assert tokenize("Policy CHECK denied", max_tokens=10) == ("policy", "check", "denied")


def test_hashed_features_are_stable_and_normalized() -> None:
    tokens = tokenize("policy check denied")
    first = hashed_features(tokens, dimensions=64)
    second = hashed_features(tokens, dimensions=64)
    assert first == second
    assert len(first) == 64
    assert math.isclose(sum(value * value for value in first), 1.0, rel_tol=1e-6)
    assert first != hashed_features(tokenize("benign public read"), dimensions=64)


def test_feature_extractor_produces_dense_and_hashed_features() -> None:
    extractor = FeatureExtractor(token_limit=32, dimensions=64)
    tokens, features = extractor.extract(
        "policy denied cross-tenant read", metadata={"family": "fixture"}
    )
    assert tokens
    assert len(features.hashed) == 64
    assert features.dense["token_count"] == float(len(tokens))
    assert features.dense["char_count"] == float(len("policy denied cross-tenant read"))
    assert features.dense["keyword_authorization"] >= 1.0
