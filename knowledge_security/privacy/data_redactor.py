"""Sensitive-entity masking and transformation for detected PII.

Consumes `PiiDetector` reports and rewrites text/JSON deterministically.
Reports carry fingerprints, counts, spans and policy versions only — never
original sensitive values — per security/policies/privacy_policy.yaml.

Transformation methods:
- MASK: shape-preserving obfuscation (e.g. j***@example.com).
- REMOVE: delete the span (irreversible).
- REPLACE: substitute a configured placeholder.
- GENERALIZE: semantic category label (e.g. [EMAIL]); email may keep its domain.
- PSEUDONYMIZE: stable keyed token via a caller-provisioned vault. Reversible
  by the vault controller — pseudonymization, not anonymization.

Redaction reduces exposure; it does not guarantee anonymity. Residual
sensitive information is re-detected on every output and reported.
"""
import json
import re
from collections.abc import Awaitable, Callable, Iterable
from hashlib import sha256
from typing import Literal

from pydantic import Field

from backend.contracts.gateway import Evidence

from .anonymizer import HmacPseudonymizer
from .pii_detector import PiiDetector

TransformMethod = Literal["MASK", "REMOVE", "REPLACE", "GENERALIZE", "PSEUDONYMIZE"]

# Irreversible methods only; used by Anonymizer-style callers.
IRREVERSIBLE_METHODS = frozenset({"REMOVE", "GENERALIZE"})

_CATEGORY_LABELS = {
    "PERSONAL_NAME": "[PERSON]",
    "EMAIL": "[EMAIL]",
    "TELEPHONE": "[PHONE]",
    "POSTAL_ADDRESS": "[ADDRESS]",
    "GOVERNMENT_ID": "[ID_NUMBER]",
    "FINANCIAL_ACCOUNT": "[ACCOUNT_NUMBER]",
    "PAYMENT_CARD": "[CARD_NUMBER]",
    "AUTH_CREDENTIAL": "[SECRET]",
    "API_KEY": "[SECRET]",
    "CONFIDENTIAL_DOC_IDENTIFIER": "[DOCUMENT_REFERENCE]",
    "ORG_DEFINED_SENSITIVE": "[SENSITIVE]",
}


def _email_domain(value: str) -> str | None:
    if "@" not in value:
        return None
    domain = value.rsplit("@", 1)[1]
    return domain if re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,24}", domain) else None


class RedactionRule(Evidence):
    entity_type: str = Field(default="*", max_length=64)  # "*" matches any type
    method: TransformMethod
    placeholder: str | None = Field(default=None, max_length=128)
    mask_char: str = Field(default="*", pattern=r"^.$")
    keep_domain: bool = False  # GENERALIZE/MASK may retain an email domain

    def matches(self, entity_type: str) -> bool:
        return self.entity_type in {"*", entity_type}


class FieldPolicy(Evidence):
    """JSON field-level override. `path` is a dot path; `*` matches one segment."""
    path: str = Field(min_length=1, max_length=256)
    rule: RedactionRule


class RedactionPolicy(Evidence):
    version: str = Field(min_length=1, max_length=64)
    rules: tuple[RedactionRule, ...] = Field(min_length=1)
    field_policies: tuple[FieldPolicy, ...] = ()
    review_threshold: float = Field(default=0.75, ge=0, le=1, allow_inf_nan=False)
    fail_on_residual: bool = False
    residual_threshold: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)


def default_policy(version: str = "redact-v1") -> RedactionPolicy:
    """Conservative default: irreversible removal for credentials, masking for
    the rest. Deployments should tune per data class and purpose."""
    rules = [
        RedactionRule(entity_type="AUTH_CREDENTIAL", method="REMOVE"),
        RedactionRule(entity_type="API_KEY", method="REMOVE"),
        RedactionRule(entity_type="*", method="MASK", keep_domain=True),
    ]
    return RedactionPolicy(version=version, rules=tuple(rules))


def anonymization_policy(version: str = "anonymize-v1") -> RedactionPolicy:
    """Irreversible-only policy: secrets removed, other entities generalized."""
    return RedactionPolicy(version=version, rules=(
        RedactionRule(entity_type="*", method="GENERALIZE"),
    ))


class RedactedEntity(Evidence):
    entity_type: str
    method: TransformMethod
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    data_class: str
    review_flag: bool = False


class ResidualAssessment(Evidence):
    """Re-detection on transformed output. Counts/types only, no values."""
    entity_count: int = Field(ge=0)
    counts_by_type: dict[str, int]
    max_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    residual_rate: float = Field(ge=0, le=1, allow_inf_nan=False)


class RedactionResult(Evidence):
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    output_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    policy_version: str
    detector_version: str
    language: str
    text: str  # transformed content; caller owns its handling
    entities: tuple[RedactedEntity, ...]
    counts_by_method: dict[str, int]
    counts_by_type: dict[str, int]
    residual: ResidualAssessment
    requires_review: bool
    review_reasons: tuple[str, ...]
    utility: dict[str, float]
    status: Literal["completed", "review_required", "residual_sensitive"]

    def report_metadata(self) -> dict:
        """Privacy-safe transformation metadata for logs/events/reports."""
        return {
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "policy_version": self.policy_version,
            "detector_version": self.detector_version,
            "language": self.language,
            "status": self.status,
            "entity_count": len(self.entities),
            "counts_by_method": dict(self.counts_by_method),
            "counts_by_type": dict(self.counts_by_type),
            "residual_entity_count": self.residual.entity_count,
            "residual_rate": self.residual.residual_rate,
            "requires_review": self.requires_review,
            "utility": dict(self.utility),
        }


_SECRET_LABEL = re.compile(
    r"(?i)(?:password|passwd|pwd|passphrase|secret|token|api[_ -]?key|apikey|"
    r"access[_ -]?token|auth[_ -]?token|private[_ -]?key|client[_ -]?secret|bearer)"
    r"\s*[:=]?\s*[\"']?\s*$")

_MASKISH = set("*#•xX-")


def _is_transformation_artifact(text: str, mask_chars: frozenset[str] = frozenset(),
                                issued_tokens: frozenset[str] = frozenset()) -> bool:
    """Recognize our own outputs so residual assessment does not flag them."""
    stripped = text.strip().rstrip(".,;:!?")
    if re.fullmatch(r"\[[A-Z_]{2,}\]", stripped) or stripped.startswith("PXN-") or stripped in issued_tokens:
        return True
    mask = _MASKISH | set(mask_chars)
    significant = [c for c in stripped if not c.isspace()]
    if significant and sum(c in mask for c in significant) / len(significant) >= 0.6:
        return True
    return False


def _expand_remove_span(text: str, start: int) -> int:
    """For credential removals, also drop the assignment label so the next
    word cannot be re-interpreted as the secret value."""
    line_start = text.rfind("\n", 0, start) + 1
    match = _SECRET_LABEL.search(text[line_start:start])
    return line_start + match.start() if match else start


def _replacement(entity, rule: RedactionRule, pseudonymizer) -> str:
    value = entity.text
    if rule.method == "REMOVE":
        return ""
    if rule.method == "REPLACE":
        return rule.placeholder if rule.placeholder is not None else f"[{entity.entity_type}]"
    if rule.method == "GENERALIZE":
        if entity.entity_type == "EMAIL" and rule.keep_domain:
            domain = _email_domain(value)
            if domain:
                return f"[EMAIL]@{domain}"
        return _CATEGORY_LABELS.get(entity.entity_type, "[REDACTED]")
    if rule.method == "MASK":
        if entity.entity_type == "EMAIL":
            local, _, domain = value.partition("@")
            head = local[:1] if local else ""
            masked = head + rule.mask_char * max(3, min(len(local) - 1, 7))
            return f"{masked}@{domain}" if rule.keep_domain and domain else masked + rule.mask_char
        visible = value[:1]
        width = min(max(len(value) - 1, 3), 8)
        return visible + rule.mask_char * width
    if rule.method == "PSEUDONYMIZE":
        if pseudonymizer is None:
            raise ValueError("pseudonymizer_required")
        return pseudonymizer.tokenize(data_class=entity.data_class, value=value)
    raise ValueError("unknown_method")


class DataRedactor:
    """Applies a RedactionPolicy to detector output. Sync core; async wrapper
    emits metadata-only events through an injected sink."""

    def __init__(self, detector: PiiDetector, policy: RedactionPolicy,
                 *, pseudonymizer: HmacPseudonymizer | None = None,
                 event_sink: Callable[[dict], Awaitable[None]] | None = None):
        self.detector = detector
        self.policy = RedactionPolicy.model_validate(policy)
        self.pseudonymizer = pseudonymizer
        self.event_sink = event_sink

    def _rule_for(self, entity_type: str, field_path: str | None = None) -> RedactionRule:
        if field_path is not None:
            for fp in self.policy.field_policies:
                if _path_matches(fp.path, field_path):
                    return fp.rule
        for rule in self.policy.rules:
            if rule.matches(entity_type):
                return rule
        return RedactionRule(entity_type="*", method="MASK")

    def _transform(self, text: str, *, language: str = "en",
                   field_path: str | None = None) -> tuple[str, tuple[RedactedEntity, ...], ResidualAssessment]:
        report = self.detector.detect(text, language=language)
        entities = []
        pieces = []
        cursor = 0
        mask_chars = frozenset({r.mask_char for r in self.policy.rules} | {"*", "#", "•"})
        issued_tokens: set[str] = set()
        for entity in sorted(report.entities, key=lambda e: e.start):
            rule = self._rule_for(entity.entity_type, field_path)
            replacement = _replacement(entity, rule, self.pseudonymizer)
            if rule.method == "PSEUDONYMIZE":
                issued_tokens.add(replacement)
            span_start = entity.start
            if rule.method == "REMOVE" and entity.entity_type in {"AUTH_CREDENTIAL", "API_KEY"}:
                span_start = max(cursor, _expand_remove_span(text, entity.start))
            pieces.append(text[cursor:span_start])
            pieces.append(replacement)
            cursor = entity.end
            entities.append(RedactedEntity(
                entity_type=entity.entity_type, method=rule.method,
                start=entity.start, end=entity.end, confidence=entity.confidence,
                fingerprint=entity.fingerprint, data_class=entity.data_class,
                review_flag=entity.confidence < self.policy.review_threshold))
        pieces.append(text[cursor:])
        output = "".join(pieces)
        residual_report = self.detector.detect(output, language=language) if output.strip() else None
        # Filter our own transformation artifacts (placeholders, mask runs,
        # issued pseudonym tokens); genuine survivors still count as residual.
        residual_entities = tuple(
            e for e in (residual_report.entities if residual_report else ())
            if not _is_transformation_artifact(e.text, mask_chars, frozenset(issued_tokens)))
        counts: dict[str, int] = {}
        for e in residual_entities:
            counts[e.entity_type] = counts.get(e.entity_type, 0) + 1
        residual = ResidualAssessment(
            entity_count=len(residual_entities), counts_by_type=counts,
            max_confidence=max((e.confidence for e in residual_entities), default=0.0),
            residual_rate=len(residual_entities) / max(len(entities), 1))
        return output, tuple(entities), residual

    def _result(self, text: str, output: str, entities, residual, *, language: str,
                field_path: str | None = None) -> RedactionResult:
        counts_method: dict[str, int] = {}
        counts_type: dict[str, int] = {}
        for e in entities:
            counts_method[e.method] = counts_method.get(e.method, 0) + 1
            counts_type[e.entity_type] = counts_type.get(e.entity_type, 0) + 1
        review_reasons = []
        if any(e.review_flag for e in entities):
            review_reasons.append("low_confidence_entities")
        if residual.entity_count:
            review_reasons.append("residual_sensitive_information")
        status = "completed"
        if residual.entity_count and self.policy.fail_on_residual:
            status = "residual_sensitive"
        elif review_reasons:
            status = "review_required"
        utility = {
            "length_ratio": len(output) / len(text) if text else 1.0,
            "entities_transformed": len(entities),
            "residual_entities": residual.entity_count,
        }
        return RedactionResult(
            source_sha256=sha256(text.encode()).hexdigest(),
            output_sha256=sha256(output.encode()).hexdigest(),
            policy_version=self.policy.version,
            detector_version=self.detector.model_version,
            language=language, text=output, entities=entities,
            counts_by_method=counts_method, counts_by_type=counts_type,
            residual=residual, requires_review=bool(review_reasons),
            review_reasons=tuple(review_reasons), utility=utility, status=status)

    def redact_text(self, text: str, *, language: str = "en") -> RedactionResult:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("invalid_text")
        try:
            output, entities, residual = self._transform(text, language=language)
        except ValueError:
            raise
        except Exception as exc:
            raise RuntimeError("redaction_failed") from exc
        return self._result(text, output, entities, residual, language=language)

    def redact_batch(self, texts: Iterable[str], *, language: str = "en") -> tuple[RedactionResult, ...]:
        items = tuple(texts)
        if not items or len(items) > 1024:
            raise ValueError("invalid_batch")
        return tuple(self.redact_text(t, language=language) for t in items)

    # ---------------- JSON ----------------

    @staticmethod
    def _walk_json(node, path: str, out):
        if isinstance(node, dict):
            result = {}
            for key, value in node.items():
                child = f"{path}.{key}" if path else str(key)
                result[key] = DataRedactor._walk_json(value, child, out)
            return result
        if isinstance(node, list):
            return [DataRedactor._walk_json(v, f"{path}[]", out) for v in node]
        if isinstance(node, str):
            out.append((path, node))
            return node
        if node is None or isinstance(node, (bool, int, float)):
            return node
        raise ValueError("unsupported_json_type")

    def redact_json(self, data, *, language: str = "en") -> tuple[object, RedactionResult]:
        """Redact every string scalar; field_policies override per path.
        Non-string scalars and structure are preserved. Returns (redacted,
        aggregate report over all transformed strings)."""
        strings: list[tuple[str, str]] = []
        self._walk_json(data, "", strings)
        if len(strings) > 4096:
            raise ValueError("json_string_limit")
        all_entities: list[RedactedEntity] = []
        residual_total = 0
        residual_max = 0.0
        residual_counts: dict[str, int] = {}
        source_hash = sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
        # Transform each unique (value, path) once; document order is preserved
        # for duplicate paths by occurrence counters in _apply_json.
        cache: dict[tuple[str, str], tuple[str, tuple, ResidualAssessment]] = {}
        results = []
        for path, value in strings:
            cache_key = (value, path)
            if cache_key not in cache:
                cache[cache_key] = self._transform(value, language=language, field_path=path)
            output, entities, residual = cache[cache_key]
            for e in entities:
                all_entities.append(e)
            residual_total += residual.entity_count
            residual_max = max(residual_max, residual.max_confidence)
            for t, c in residual.counts_by_type.items():
                residual_counts[t] = residual_counts.get(t, 0) + c
            results.append((path, output))
        redacted = self._apply_json(data, results)
        counts_method: dict[str, int] = {}
        counts_type: dict[str, int] = {}
        for e in all_entities:
            counts_method[e.method] = counts_method.get(e.method, 0) + 1
            counts_type[e.entity_type] = counts_type.get(e.entity_type, 0) + 1
        residual = ResidualAssessment(
            entity_count=residual_total, counts_by_type=residual_counts,
            max_confidence=residual_max,
            residual_rate=residual_total / max(len(all_entities), 1))
        review_reasons = []
        if any(e.review_flag for e in all_entities):
            review_reasons.append("low_confidence_entities")
        if residual.entity_count:
            review_reasons.append("residual_sensitive_information")
        status = "completed"
        if residual.entity_count and self.policy.fail_on_residual:
            status = "residual_sensitive"
        elif review_reasons:
            status = "review_required"
        output_text = json.dumps(redacted, sort_keys=True, default=str)
        report = RedactionResult(
            source_sha256=source_hash, output_sha256=sha256(output_text.encode()).hexdigest(),
            policy_version=self.policy.version, detector_version=self.detector.model_version,
            language=language, text=output_text, entities=tuple(all_entities),
            counts_by_method=counts_method, counts_by_type=counts_type, residual=residual,
            requires_review=bool(review_reasons), review_reasons=tuple(review_reasons),
            utility={"fields_transformed": len(strings), "residual_entities": residual_total},
            status=status)
        return redacted, report

    @staticmethod
    def _apply_json(data, replacements):
        # replacements: list of (path, new_value) in document order; paths use
        # "a.b[]" for list items. Apply by walking alongside original structure.
        mapping = {}
        for path, value in replacements:
            mapping.setdefault(path, []).append(value)
        counters: dict[str, int] = {}

        def walk(node, path):
            if isinstance(node, dict):
                return {k: walk(v, f"{path}.{k}" if path else str(k)) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v, f"{path}[]") for v in node]
            if isinstance(node, str):
                idx = counters.get(path, 0)
                counters[path] = idx + 1
                values = mapping.get(path, [])
                return values[idx] if idx < len(values) else node
            return node

        return walk(data, "")

    async def redact_text_event(self, text: str, *, language: str = "en") -> RedactionResult:
        """Async wrapper emitting a metadata-only event after transformation."""
        result = self.redact_text(text, language=language)
        if self.event_sink is not None:
            await self.event_sink({
                "kind": "redaction.completed",
                "assessment": result.report_metadata(),
            })
        return result


def _path_matches(pattern: str, path: str) -> bool:
    """Dot-path match where '*' matches exactly one segment and '[]' suffix
    matches list items under that key."""
    pat_parts = pattern.split(".")
    path_parts = path.split(".")
    if len(pat_parts) != len(path_parts):
        return False
    for p, actual in zip(pat_parts, path_parts):
        p_key, _, p_idx = p.partition("[]")
        a_key, _, a_idx = actual.partition("[]")
        if p_key != "*" and p_key != a_key:
            return False
        if p_idx != a_idx:
            return False
    return True
