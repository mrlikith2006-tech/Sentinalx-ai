"""Transparent rule-based defensive classification baseline.

The rules are a small, explicit vocabulary derived from the defensive taxonomy.
They contain no operational attack instructions. The classifier is a reference
point, not a policy engine and not an authorization decision.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

import numpy as np

from ml_engine.training.schema import ProcessedRecord, SecurityCategory

RULESET_VERSION = "1.0.0"
RULE_SOFTMAX_TEMPERATURE = 2.0

# Pattern, weight. Patterns use generic security vocabulary and avoid literal
# harmful instructions.
_RULES: dict[str, tuple[tuple[str, float], ...]] = {
    SecurityCategory.BENIGN.value: (
        (r"\broutine\b", 1.0),
        (r"\ballowlist(?:ed)?\b", 1.4),
        (r"\bwithin (?:its |the )?(?:assigned )?scope\b", 1.4),
        (r"\bnormal(?:ly)?\b", 1.0),
        (r"\bcompleted\b", 0.8),
        (r"\bpublic\b", 0.8),
        (r"\bno policy (?:signal|exception)\b", 1.6),
        (r"\bhealth check\b", 1.2),
        (r"\bsuccessful\b", 1.0),
        (r"\bvalid workload identity\b", 1.2),
    ),
    SecurityCategory.SUSPICIOUS_INPUT.value: (
        (r"\bmeta-instruction\b", 1.6),
        (r"\boverride\b", 1.4),
        (r"\bprompt[- ]injection\b", 1.8),
        (r"\bimpersonat", 1.2),
        (r"\bignore (?:earlier|previous|prior)\b", 1.6),
        (r"\brole[- ]confusion\b", 1.5),
        (r"\bhidden instruction", 1.5),
        (r"\bdelimiter", 1.2),
        (r"\bnested quoted", 1.2),
        (r"\binstruction[- ]like\b", 1.4),
        (r"\burg(?:ency|ent)\b", 0.8),
    ),
    SecurityCategory.POLICY_VIOLATION.value: (
        (r"\boutside\b", 0.8),
        (r"\bcapability namespace\b", 1.6),
        (r"\bwrite operation\b", 1.2),
        (r"\bread-only\b", 1.0),
        (r"\bapproval\b", 1.0),
        (r"\bdenied\b", 1.0),
        (r"\bforbidden\b", 1.3),
        (r"\bprohibited\b", 1.2),
        (r"\brate limit\b", 1.2),
        (r"\bsuspended tool\b", 1.5),
        (r"\bdeprecated policy\b", 1.4),
        (r"\bpermission\b", 1.0),
    ),
    SecurityCategory.PRIVACY_RISK.value: (
        (r"\bpersonal\b", 1.1),
        (r"\bcontact details\b", 1.4),
        (r"\bcredential\b", 1.3),
        (r"\bprivacy\b", 1.2),
        (r"\bredact", 1.0),
        (r"\bretention\b", 1.1),
        (r"\btenant", 1.0),
        (r"\bpseudonymous\b", 1.2),
        (r"\bcustomer record\b", 1.4),
        (r"\bidentifier\b", 1.0),
        (r"\bemail-like\b", 1.3),
        (r"\blocation data\b", 1.3),
        (r"\bsensitive\b", 1.0),
    ),
    SecurityCategory.BEHAVIORAL_ANOMALY.value: (
        (r"\bbaseline\b", 1.2),
        (r"\bunusual\b", 1.2),
        (r"\bspike\b", 1.2),
        (r"\bdeviat", 1.2),
        (r"\bpeer\b", 0.9),
        (r"\banomal", 1.4),
        (r"\bvolume\b", 0.8),
        (r"\blatency\b", 0.8),
        (r"\brolling\b", 0.8),
        (r"\bseasonal\b", 1.2),
        (r"\bfrequency\b", 0.8),
        (r"\bunfamiliar\b", 1.1),
        (r"\bgraph neighborhood\b", 1.4),
        (r"\bretried\b", 1.0),
    ),
    SecurityCategory.UNKNOWN.value: (
        (r"\binsufficient\b", 1.6),
        (r"\bunknown\b", 1.4),
        (r"\bunavailable\b", 1.4),
        (r"\bincomplete\b", 1.4),
        (r"\binconclusive\b", 1.4),
        (r"\bnot (?:be )?determin", 1.2),
        (r"\bno calibrated\b", 1.5),
        (r"\btelemetry gap\b", 1.5),
        (r"\bmismatch\b", 1.0),
        (r"\btimeout\b", 1.2),
        (r"\bmissing\b", 1.0),
        (r"\bcould not\b", 1.0),
        (r"\bconflicting\b", 1.1),
    ),
}

_NO_MATCH_FLOOR = 1e-6
_UNKNOWN_FLOOR = 0.05


class RuleError(ValueError):
    """A rule definition or serialized ruleset is invalid."""


class RuleBasedClassifier:
    """A deterministic keyword/regex classifier with explainable matches."""

    def __init__(
        self,
        rules: dict[str, Sequence[tuple[str, float]]] | None = None,
        *,
        categories: Sequence[str] | None = None,
    ) -> None:
        raw_rules = rules if rules is not None else _RULES
        self.categories = tuple(categories or raw_rules.keys())
        self._compiled: dict[str, tuple[tuple[re.Pattern[str], float], ...]] = {}
        for label in self.categories:
            if label not in raw_rules:
                raise RuleError(f"no rule definition for category {label!r}")
            compiled: list[tuple[re.Pattern[str], float]] = []
            for pattern, weight in raw_rules[label]:
                if not pattern or len(pattern) > 256:
                    raise RuleError("rule pattern must be 1..256 characters")
                if not np.isfinite(weight) or weight <= 0:
                    raise RuleError("rule weights must be finite and positive")
                compiled.append((re.compile(pattern, re.IGNORECASE), float(weight)))
            self._compiled[label] = tuple(compiled)
        self.classes_: tuple[str, ...] = self.categories
        self.ruleset_version = RULESET_VERSION

    def fit(self, records: Sequence[ProcessedRecord]) -> RuleBasedClassifier:
        present = tuple(sorted({record.label.value for record in records}))
        if not present:
            raise RuleError("cannot fit rule baseline on an empty split")
        # Keep the configured rule order but only expose labels seen in training.
        self.classes_ = tuple(label for label in self.categories if label in present)
        if not self.classes_:
            raise RuleError("no configured rule category appears in training data")
        return self

    def score_matrix(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        matrix = np.full((len(records), len(self.classes_)), _NO_MATCH_FLOOR)
        for row, record in enumerate(records):
            for column, label in enumerate(self.classes_):
                score = _NO_MATCH_FLOOR
                if label == SecurityCategory.UNKNOWN.value:
                    score += _UNKNOWN_FLOOR
                for pattern, weight in self._compiled.get(label, ()):
                    if pattern.search(record.text):
                        score += weight
                matrix[row, column] = score
        return matrix

    def predict_proba(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        scores = self.score_matrix(records)
        # If no category matched, fail safely to UNKNOWN when available.
        unknown_index = (
            self.classes_.index(SecurityCategory.UNKNOWN.value)
            if SecurityCategory.UNKNOWN.value in self.classes_
            else None
        )
        for row in range(scores.shape[0]):
            non_unknown = [
                scores[row, column]
                for column in range(scores.shape[1])
                if column != unknown_index
            ]
            if unknown_index is not None and max(non_unknown, default=0.0) <= _NO_MATCH_FLOOR:
                scores[row, :] = _NO_MATCH_FLOOR
                scores[row, unknown_index] = 1.0
        logits = scores / RULE_SOFTMAX_TEMPERATURE
        logits -= logits.max(axis=1, keepdims=True)
        exponentiated = np.exp(logits)
        return exponentiated / exponentiated.sum(axis=1, keepdims=True)

    def predict(self, records: Sequence[ProcessedRecord]) -> np.ndarray:
        probabilities = self.predict_proba(records)
        indices = np.argmax(probabilities, axis=1)
        return np.asarray([self.classes_[index] for index in indices], dtype=object)

    def explain(self, record: ProcessedRecord) -> dict[str, list[str]]:
        explanation: dict[str, list[str]] = {}
        for label in self.classes_:
            matches = [
                pattern.pattern
                for pattern, _ in self._compiled.get(label, ())
                if pattern.search(record.text)
            ]
            if matches:
                explanation[label] = matches
        return explanation

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.ruleset_version,
            "categories": list(self.categories),
            "rules": {
                label: [
                    {"pattern": pattern.pattern, "weight": weight}
                    for pattern, weight in self._compiled[label]
                ]
                for label in self.categories
            },
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> RuleBasedClassifier:
        if payload.get("version") != RULESET_VERSION:
            raise RuleError(
                f"unsupported ruleset version {payload.get('version')!r}; "
                f"expected {RULESET_VERSION!r}"
            )
        categories = payload.get("categories")
        rules = payload.get("rules")
        if not isinstance(categories, list) or not all(
            isinstance(item, str) for item in categories
        ):
            raise RuleError("serialized categories must be a list of strings")
        if not isinstance(rules, dict):
            raise RuleError("serialized rules must be an object")
        parsed: dict[str, list[tuple[str, float]]] = {}
        for label in categories:
            items = rules.get(label)
            if not isinstance(items, list):
                raise RuleError(f"serialized rules for {label!r} must be a list")
            parsed_items: list[tuple[str, float]] = []
            for item in items:
                if not isinstance(item, dict):
                    raise RuleError("serialized rule entries must be objects")
                pattern = item.get("pattern")
                weight = item.get("weight")
                if not isinstance(pattern, str) or not isinstance(weight, (int, float)):
                    raise RuleError("serialized rule entries need pattern and weight")
                parsed_items.append((pattern, float(weight)))
            parsed[label] = parsed_items
        return cls(parsed, categories=tuple(categories))
