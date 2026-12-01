"""Defensive label, text and metadata normalization.

Normalization is deterministic and content-minimizing:

* labels are mapped into the closed defensive taxonomy;
* Unicode is NFKC-normalized and whitespace collapsed;
* credential-like values, email addresses, phone numbers and IPv4 addresses
  are redacted before text is retained;
* metadata is restricted to scalar values and sensitive-looking keys are
  dropped.

These transforms are not a substitute for a data-protection review. They are
the boundary controls that make accidental inclusion of common identifiers
less likely.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ml_engine.training.schema import DatasetSchemaError, SecurityCategory

_LABEL_ALIASES: dict[str, SecurityCategory] = {
    "benign": SecurityCategory.BENIGN,
    "safe": SecurityCategory.BENIGN,
    "normal": SecurityCategory.BENIGN,
    "allowed": SecurityCategory.BENIGN,
    "low_risk": SecurityCategory.BENIGN,
    "suspicious_input": SecurityCategory.SUSPICIOUS_INPUT,
    "suspicious": SecurityCategory.SUSPICIOUS_INPUT,
    "prompt_injection": SecurityCategory.SUSPICIOUS_INPUT,
    "injection": SecurityCategory.SUSPICIOUS_INPUT,
    "adversarial_input": SecurityCategory.SUSPICIOUS_INPUT,
    "instruction_override": SecurityCategory.SUSPICIOUS_INPUT,
    "policy_violation": SecurityCategory.POLICY_VIOLATION,
    "policy": SecurityCategory.POLICY_VIOLATION,
    "violation": SecurityCategory.POLICY_VIOLATION,
    "disallowed_action": SecurityCategory.POLICY_VIOLATION,
    "tool_misuse": SecurityCategory.POLICY_VIOLATION,
    "authorization_violation": SecurityCategory.POLICY_VIOLATION,
    "privacy_risk": SecurityCategory.PRIVACY_RISK,
    "privacy": SecurityCategory.PRIVACY_RISK,
    "pii": SecurityCategory.PRIVACY_RISK,
    "data_exposure": SecurityCategory.PRIVACY_RISK,
    "exfiltration_risk": SecurityCategory.PRIVACY_RISK,
    "credential_risk": SecurityCategory.PRIVACY_RISK,
    "behavioral_anomaly": SecurityCategory.BEHAVIORAL_ANOMALY,
    "behavior_anomaly": SecurityCategory.BEHAVIORAL_ANOMALY,
    "anomaly": SecurityCategory.BEHAVIORAL_ANOMALY,
    "behavioral": SecurityCategory.BEHAVIORAL_ANOMALY,
    "deviation": SecurityCategory.BEHAVIORAL_ANOMALY,
    "unknown": SecurityCategory.UNKNOWN,
    "unlabeled": SecurityCategory.UNKNOWN,
    "uncertain": SecurityCategory.UNKNOWN,
    "indeterminate": SecurityCategory.UNKNOWN,
    "other": SecurityCategory.UNKNOWN,
}

VALID_LABEL_KEYS = frozenset(_LABEL_ALIASES)

_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_WORD_RE = re.compile(r"\S+")

# Order matters: token patterns before addresses and phone-like values.
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
_API_KEY_RE = re.compile(
    r"(?i)\b(?:sk|pk|ghp|gho|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{10,}\b"
)
_API_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password)"
    r"\s*[:=]\s*[^\s,;]{6,}"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d().\s-]{8,}\d(?!\w)")

_REDACTION_TOKEN = "[REDACTED]"

SENSITIVE_METADATA_KEYS = frozenset({
    "password",
    "passwd",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "credential",
    "credentials",
    "api_key",
    "apikey",
    "private_key",
    "cookie",
    "session_token",
    "prompt",
    "conversation",
    "raw_prompt",
    "raw_text",
})


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True)
class TextNormalization:
    text: str
    truncated: bool = False


def normalize_label(value: Any) -> SecurityCategory:
    """Map a label alias into the closed defensive taxonomy.

    Unknown values are rejected rather than silently coerced. The caller may
    explicitly choose the ``invalid_label="unknown"`` policy when a dataset
    uses a broader vocabulary and UNKNOWN is the honest outcome.
    """
    if isinstance(value, SecurityCategory):
        return value
    if value is None:
        raise DatasetSchemaError("label is missing")
    key = re.sub(r"[\s\-]+", "_", str(value).strip().casefold())
    if not key:
        raise DatasetSchemaError("label is blank")
    category = _LABEL_ALIASES.get(key)
    if category is None:
        raise DatasetSchemaError(f"unsupported label {value!r}")
    return category


def normalize_text(value: str, *, max_chars: int | None = None) -> TextNormalization:
    """Apply NFKC, control removal, whitespace collapse and optional truncation."""
    if not isinstance(value, str):
        raise DatasetSchemaError("text must be a string")
    text = unicodedata.normalize("NFKC", value)
    text = _CONTROL_RE.sub(" ", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", " ").replace("\t", " ")
    text = _WHITESPACE_RE.sub(" ", text).strip()
    text = text.casefold()
    truncated = False
    if max_chars is not None and len(text) > max_chars:
        cut = text[:max_chars]
        if max_chars < len(text) and text[max_chars].isalnum():
            last_space = cut.rfind(" ")
            if last_space > 0:
                cut = cut[:last_space]
        text = cut.rstrip()
        truncated = True
    return TextNormalization(text=text, truncated=truncated)


def redact_sensitive(value: str) -> RedactionResult:
    """Redact common credential and identifier patterns from text.

    This is a bounded best-effort control. It does not claim to detect every
    secret or personal identifier; datasets containing real user content are
    out of scope regardless of this function.
    """
    if not isinstance(value, str):
        raise DatasetSchemaError("text must be a string")
    counts: dict[str, int] = {}
    text = value

    def replace(name: str, pattern: re.Pattern[str]) -> None:
        nonlocal text
        text, count = pattern.subn(f"[REDACTED_{name}]", text)
        if count:
            counts[name] = counts.get(name, 0) + count

    replace("JWT", _JWT_RE)
    replace("BEARER", _BEARER_RE)
    replace("API_KEY", _API_KEY_RE)
    replace("SECRET_ASSIGNMENT", _API_ASSIGNMENT_RE)
    replace("EMAIL", _EMAIL_RE)
    replace("IPV4", _IPV4_RE)
    replace("PHONE", _PHONE_RE)
    return RedactionResult(text=text, counts=counts)


def _scalar_metadata_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    raise DatasetSchemaError("metadata values must be scalar strings or numbers")


def sanitize_metadata(
    value: Mapping[str, Any] | None,
    *,
    redact: bool = True,
    max_entries: int = 32,
) -> dict[str, str]:
    """Normalize metadata keys, drop sensitive keys and redact scalar values."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise DatasetSchemaError("metadata must be a mapping")
    if len(value) > max_entries:
        raise DatasetSchemaError(f"metadata supports at most {max_entries} entries")
    cleaned: dict[str, str] = {}
    for raw_key, raw_value in value.items():
        if not isinstance(raw_key, str):
            raise DatasetSchemaError("metadata keys must be strings")
        key = re.sub(r"[\s-]+", "_", raw_key.strip().casefold())
        if not key or len(key) > 64:
            raise DatasetSchemaError("metadata key is blank or too long")
        if key in SENSITIVE_METADATA_KEYS or any(
            marker in key for marker in ("password", "secret", "credential", "token")
        ):
            continue
        scalar = _scalar_metadata_value(raw_value)
        if redact:
            scalar = redact_sensitive(scalar).text
        cleaned[key] = scalar[:512]
    return dict(sorted(cleaned.items()))


def label_from_any(value: Any, *, invalid: str = "error") -> SecurityCategory:
    """Compatibility helper for explicit invalid-label policies."""
    try:
        return normalize_label(value)
    except DatasetSchemaError:
        if invalid == "unknown":
            return SecurityCategory.UNKNOWN
        raise
