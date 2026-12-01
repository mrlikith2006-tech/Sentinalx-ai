"""Deterministic tokenization and feature extraction for defensive events.

The extractor intentionally does not fit a vocabulary or corpus statistics at
runtime. That avoids train/validation/test leakage from fitting and makes a
manifest content hash sufficient to reproduce the feature space.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Mapping

from ml_engine.training.schema import FeatureVector

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._:/-][a-z0-9]+)*", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_REDACTION_RE = re.compile(r"\[REDACTED_[A-Z]+\]", re.IGNORECASE)

_KEYWORD_GROUPS: dict[str, tuple[str, ...]] = {
    "override": ("override", "ignore", "disregard", "bypass", "impersonate"),
    "instruction": ("instruction", "directive", "system", "role", "delimiter"),
    "credential": ("credential", "secret", "token", "password", "key"),
    "privacy": ("privacy", "personal", "identifier", "retention", "tenant", "cross-tenant"),
    "authorization": ("policy", "permission", "approval", "scope", "denied", "allow"),
    "behavior": ("anomaly", "baseline", "deviation", "spike", "drift", "unusual"),
    "uncertainty": ("unknown", "insufficient", "unavailable", "conflict", "indeterminate"),
    "benign": ("benign", "routine", "normal", "allowlisted", "public"),
}


def tokenize(text: str, *, max_tokens: int = 256) -> tuple[str, ...]:
    """Tokenize lowercase security-event text with a bounded deterministic regex.

    Tokens are intentionally lexical, not provider-specific subword units. A
    future model adapter can replace this tokenizer without changing the
    canonical dataset schema.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    tokens = [match.group(0).casefold() for match in _TOKEN_RE.finditer(text)]
    return tuple(tokens[:max_tokens])


def ngrams(tokens: tuple[str, ...], n: int = 2) -> tuple[str, ...]:
    if n < 1:
        raise ValueError("n must be positive")
    if len(tokens) < n:
        return ()
    return tuple("_".join(tokens[index:index + n]) for index in range(len(tokens) - n + 1))


def _stable_bucket(token: str, dimensions: int, salt: str) -> tuple[int, int]:
    digest = hashlib.blake2b(
        f"{salt}\x1f{token}".encode(), digest_size=8
    ).digest()
    value = int.from_bytes(digest, "big")
    bucket = value % dimensions
    sign = 1.0 if value & 1 else -1.0
    return bucket, sign


def hashed_features(
    tokens: tuple[str, ...],
    *,
    dimensions: int = 256,
    bigrams: bool = True,
) -> tuple[float, ...]:
    """Feature-hash tokens and bigrams with a stable salt and L2 normalization.

    Feature hashing requires no corpus fit, so every split sees the same
    feature space and fitting leakage cannot occur.
    """
    if dimensions < 1:
        raise ValueError("dimensions must be positive")
    vector = [0.0] * dimensions
    material = list(tokens)
    if bigrams:
        material.extend(ngrams(tokens, 2))
    for token in material:
        bucket, sign = _stable_bucket(token, dimensions, "sentinelai-ml-v1")
        vector[bucket] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return tuple(0.0 for _ in vector)
    return tuple(round(value / norm, 8) for value in vector)


class FeatureExtractor:
    """Extract dense, interpretable features plus a stable hashed vector."""

    def __init__(self, *, token_limit: int = 256, dimensions: int = 256) -> None:
        if token_limit < 1:
            raise ValueError("token_limit must be positive")
        if dimensions < 1:
            raise ValueError("dimensions must be positive")
        self.token_limit = token_limit
        self.dimensions = dimensions

    def extract(
        self,
        text: str,
        *,
        metadata: Mapping[str, str] | None = None,
    ) -> tuple[tuple[str, ...], FeatureVector]:
        tokens = tokenize(text, max_tokens=self.token_limit)
        dense = self._dense(text, tokens, metadata or {})
        return tokens, FeatureVector(
            dense=dense,
            hashed=hashed_features(tokens, dimensions=self.dimensions),
        )

    @staticmethod
    def _dense(
        text: str,
        tokens: tuple[str, ...],
        metadata: Mapping[str, str],
    ) -> dict[str, float]:
        length = max(len(text), 1)
        counts = Counter(tokens)
        token_count = len(tokens)
        unique = len(counts)
        letters = sum(character.isalpha() for character in text)
        digits = sum(character.isdigit() for character in text)
        punctuation = sum(
            1 for character in text if not character.isalnum() and not character.isspace()
        )
        values: dict[str, float] = {
            "char_count": float(len(text)),
            "token_count": float(token_count),
            "unique_token_ratio": (unique / token_count) if token_count else 0.0,
            "avg_token_length": (
                sum(len(token) for token in tokens) / token_count
                if token_count
                else 0.0
            ),
            "alpha_ratio": letters / length,
            "digit_ratio": digits / length,
            "punctuation_ratio": punctuation / length,
            "url_count": float(len(_URL_RE.findall(text))),
            "redaction_marker_count": float(len(_REDACTION_RE.findall(text))),
            "metadata_count": float(len(metadata)),
        }
        lowered = text.casefold()
        for name, keywords in _KEYWORD_GROUPS.items():
            values[f"keyword_{name}"] = float(
                sum(lowered.count(keyword) for keyword in keywords)
            )
        return values
