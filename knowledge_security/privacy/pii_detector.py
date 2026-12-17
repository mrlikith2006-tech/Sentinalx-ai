"""Layered PII/sensitive-information detection for Phase 4 privacy ingress.

Owner-local implementation. Rule-based recognizers run without any third-party
dependency; NER is an explicitly provisioned port (Presidio/spaCy adapters are
supplied by the caller and never downloaded or constructed implicitly). Detection
output is evidence for downstream policy, never an authorization grant, and a
detection result is not proof that unmatched text is free of sensitive data.

Privacy posture: entity text is returned only inside detection reports consumed
in memory. `DetectionReport.log_record()` emits counts, classes, hashes and
version identifiers only, per security/policies/privacy_policy.yaml.
"""
import re
from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal, Protocol

from pydantic import Field

from backend.contracts.gateway import Evidence

EntityType = Literal[
    "PERSONAL_NAME", "EMAIL", "TELEPHONE", "POSTAL_ADDRESS", "GOVERNMENT_ID",
    "FINANCIAL_ACCOUNT", "PAYMENT_CARD", "AUTH_CREDENTIAL", "API_KEY",
    "CONFIDENTIAL_DOC_IDENTIFIER", "ORG_DEFINED_SENSITIVE",
]

Method = Literal["rule", "context", "ner", "custom"]

# Maps detector types onto declarative classes in security/policies/privacy_policy.yaml.
# ORG_DEFINED_SENSITIVE defaults to restricted_pii; deployments may reclassify via policy.
DATA_CLASS: dict[str, str] = {
    "PERSONAL_NAME": "restricted_pii",
    "EMAIL": "restricted_pii",
    "TELEPHONE": "restricted_pii",
    "POSTAL_ADDRESS": "restricted_pii",
    "GOVERNMENT_ID": "restricted_pii",
    "FINANCIAL_ACCOUNT": "restricted_pii",
    "PAYMENT_CARD": "restricted_pii",
    "AUTH_CREDENTIAL": "credentials_secrets",
    "API_KEY": "credentials_secrets",
    "CONFIDENTIAL_DOC_IDENTIFIER": "confidential",
    "ORG_DEFINED_SENSITIVE": "restricted_pii",
}

ALL_LANGUAGES = "*"
BUILTIN_LANGUAGES = frozenset({"en"})


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _iban_check(code: str) -> bool:
    rearranged = code[4:] + code[:4]
    digits = "".join(str(int(c, 36)) if c.isalnum() else c for c in rearranged)
    remainder = 0
    for char in digits:
        remainder = (remainder * 10 + int(char)) % 97
    return remainder == 1


@dataclass(frozen=True)
class Candidate:
    """Raw recognizer output before thresholding and overlap resolution."""
    entity_type: str
    start: int
    end: int
    confidence: float
    method: Method
    recognizer: str
    label: str | None = None


class Recognizer(Protocol):
    """Pluggable recognizer contract. `languages` uses "*" for script-agnostic rules."""
    name: str
    version: str
    entity_types: frozenset[str]
    languages: frozenset[str]

    def recognize(self, text: str, language: str) -> Iterable[Candidate]: ...


@dataclass(frozen=True)
class Rule:
    entity_type: str
    pattern: re.Pattern
    base_confidence: float
    method: Method = "rule"
    keywords: tuple[str, ...] = ()
    languages: frozenset[str] = frozenset({ALL_LANGUAGES})
    validator: object = None  # Callable[[str], bool] | None
    context_required: bool = False
    trim_trailing: str = ""
    entity_group: int | None = None  # capture group holding the entity, if any


class RuleRecognizer:
    """Deterministic regex recognizer with optional context boosting and validators."""

    def __init__(self, name: str, version: str, rules: tuple[Rule, ...]):
        if not name or not version or len(version) > 80 or not rules:
            raise ValueError("invalid_recognizer")
        self.name, self.version, self._rules = name, version, rules
        self.entity_types = frozenset(r.entity_type for r in rules)
        self.languages = frozenset().union(*(r.languages for r in rules))

    def recognize(self, text: str, language: str) -> Iterable[Candidate]:
        for rule in self._rules:
            if language not in rule.languages and ALL_LANGUAGES not in rule.languages:
                continue
            for match in rule.pattern.finditer(text):
                if rule.entity_group is not None:
                    start, end = match.span(rule.entity_group)
                    if start < 0:
                        continue
                    check = match.group(rule.entity_group)
                else:
                    start, end = match.start(), match.end()
                    check = match.group(0)
                if rule.trim_trailing:
                    while end > start and text[end - 1] in rule.trim_trailing:
                        end -= 1
                    if end == start:
                        continue
                    check = text[start:end]
                if rule.validator is not None and not rule.validator(check):
                    continue
                window = text[max(0, start - 80):end + 80].casefold()
                has_context = any(k in window for k in rule.keywords)
                if rule.context_required and not has_context:
                    continue
                confidence = rule.base_confidence
                if rule.keywords:
                    confidence += 0.08 if has_context else (-0.08 if rule.context_required else 0.0)
                confidence = max(0.0, min(1.0, confidence))
                yield Candidate(entity_type=rule.entity_type, start=start, end=end,
                                confidence=confidence,
                                method="context" if rule.keywords and has_context else rule.method,
                                recognizer=f"{self.name}:{self.version}")


# ---------------------------------------------------------------------------
# Built-in English rule sets. All fixture values in tests/evaluation are
# fictional or reserved-format (example.* domains, 555-01xx numbers, Stripe-
# style test card numbers, SSA-reserved SSN ranges, RFC 2606 hosts).
# ---------------------------------------------------------------------------

_EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}"
_PHONE_INTL = r"\+\d{1,3}[\d\s().-]{6,17}\d"
_PHONE_US = r"\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}"
_PHONE_LABEL = (r"(?:phone|tel|mobile|cell|fax|whatsapp)\s*(?:no\.?|number|#|:)?\s*"
                r"(\+?\d[\d\s().-]{6,17}\d)")
_CARD = r"\b(?:\d[ -]?){12,18}\d\b"
_IBAN = r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"
_SSN = r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])"
_AADHAAR = r"(?<![\d -])\d{4}[ -]\d{4}[ -]\d{4}(?![\d -])"
_IBAN_SPACED = r"\b[A-Z]{2}\d{2}(?: [A-Z0-9]{4}){2,7}(?: [A-Z0-9]{1,4})?\b"
_GOV_LABEL = (r"(?i:\bpassport|\bssn|\bsocial\s+security|\baadhaar|\baadhar|\bnational\s+id|"
              r"\bdriver'?s\s+licen[cs]e|\btax\s+id|\bitin|\bid\s+number)\b"
              r"[^0-9A-Z\n]{0,16}?([A-Z0-9]+(?:[- ][A-Z0-9]+){0,4})")
_ACCT_LABEL = (r"(?i:\baccount|\bacct|\ba/c|\biban|\bswift|\bsort\s+code|\brouting)\b"
               r"[^0-9A-Z\n]{0,20}?([0-9][0-9 -]{5,30}[0-9A-Z])")
_ADDRESS_LABEL = (r"(?:address|addr\.?|shipping address|billing address|residence)\s*[:\-]?\s*"
                  r"([^\n]{8,200})")
_STREET = (r"\b\d{1,6}\s+[A-Z][A-Za-z0-9.'-]*(?:\s+[A-Z][A-Za-z0-9.'-]*){0,5}\s+"
           r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|"
           r"Way|Place|Pl|Terrace|Circle|Cir)\b")
_ZIP = r"(?:,?\s+[A-Z][A-Za-z. ]{1,30},?\s+[A-Z]{2}\s+\d{5}(?:-\d{4})?)?"
_SECRET_ASSIGN = (r"(?:password|passwd|pwd|passphrase|secret|token|api[_ -]?secret|"
                  r"access[_ -]?token|auth[_ -]?token|private[_ -]?key|client[_ -]?secret)"
                  r"\s*[:=]\s*[\"']?([^\s\"']{6,160})")
_BEARER = r"\bBearer\s+[A-Za-z0-9._~+/=-]{10,512}"
_PEM = r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
_API_PREFIX = (r"\b(?:(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
               r"github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
               r"AIza[0-9A-Za-z_-]{30,40})\b")
_API_ASSIGN = (r"(?:api[_ -]?key|apikey|access[_ -]?key|client[_ -]?id)\s*[:=]\s*[\"']?([A-Za-z0-9_\-]{16,128})")
_DOC_LABEL = (r"(?:doc(?:ument)?\s*(?:id|ref|reference|number|no\.?)|file\s*ref|record\s*id|"
              r"classification)\s*[:#]?\s*([A-Z]{1,8}[-_]?[0-9][0-9A-Z-]{2,24})")
_HONORIFIC = r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof)\.?\s+([A-Z][a-zA-Z'’-]+(?:\s+[A-Z][a-zA-Z'’-]+){0,2})"
_NAME_LABEL = (r"(?i:contact(?:\s+person)?|attn|attention|prepared\s+by|author|owner|signatory)"
               r"\s*[:\-]?\s*([A-Z][a-zA-Z'’-]+(?:\s+[A-Z][a-zA-Z'’-]+){1,3})")

_EMAIL_KW = ("email", "e-mail", "mail", "contact")
_PHONE_KW = ("phone", "tel", "mobile", "cell", "fax", "whatsapp", "call")
_GOV_KW = ("passport", "ssn", "social security", "aadhaar", "aadhar", "national id",
           "license", "licence", "tax id", "itin", "id number", "identification")
_ACCT_KW = ("account", "acct", "a/c", "iban", "swift", "routing", "bank", "sort code")
_ADDR_KW = ("address", "addr", "residence", "location", "shipping", "billing")
_SECRET_KW = ("password", "secret", "token", "credential", "private key", "api key")
_API_KW = ("api", "key", "token", "credential")
_DOC_KW = ("doc", "document", "file", "record", "ref", "confidential", "internal")
_NAME_KW = ("name", "contact", "attn", "author", "owner", "prepared by", "signatory", "employee")


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _phone_ok(value: str) -> bool:
    digits = _digits(value)
    return 7 <= len(digits) <= 15 and digits not in {"0" * len(digits), "1" * len(digits)}


def _card_prefix(digits: str) -> bool:
    if len(digits) == 15 and digits[:2] in {"34", "37"}:
        return True  # Amex
    if len(digits) == 14 and digits[:2] in {"30", "36", "38", "39"}:
        return True  # Diners Club
    if digits[0] == "4":
        return True  # Visa
    if digits[:2] in {f"{n:02d}" for n in range(51, 56)} or 2221 <= int(digits[:4]) <= 2720:
        return True  # Mastercard
    if digits[:4] == "6011" or digits[:2] == "65" or 644 <= int(digits[:3]) <= 649:
        return True  # Discover
    if digits[:2] == "35":
        return True  # JCB
    return False


def _card_ok(value: str) -> bool:
    digits = _digits(value)
    return 13 <= len(digits) <= 19 and _card_prefix(digits) and _luhn(digits)


def _iban_ok(value: str) -> bool:
    code = re.sub(r"\s", "", value)
    return 15 <= len(code) <= 34 and _iban_check(code)


def _acct_ok(value: str) -> bool:
    digits = _digits(value)
    return 6 <= len(digits) <= 30


def _gov_ok(value: str) -> bool:
    compact = re.sub(r"[\s-]", "", value)
    return 4 <= len(compact) <= 24 and any(c.isalnum() for c in compact)


def _secret_ok(value: str) -> bool:
    return 6 <= len(value) <= 160 and not value.startswith(("example", "your_", "<", "{"))


def _name_ok(value: str) -> bool:
    return 2 <= len(value.split()) <= 4 and all(p[:1].isupper() for p in value.split())


def _doc_ok(value: str) -> bool:
    return 3 <= len(value) <= 32 and any(c.isdigit() for c in value)


def _api_assigned_ok(value: str) -> bool:
    """Reject low-entropy placeholder assignments (e.g.aaaa...)."""
    if not 16 <= len(value) <= 128:
        return False
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[_\-]"))
    return classes >= 2 and len(set(value)) >= 8


def builtin_recognizers() -> tuple[RuleRecognizer, ...]:
    """Deterministic English-oriented rule set; see PII_DETECTION.md for limits."""
    return (
        RuleRecognizer("email", "1.0.0", (Rule("EMAIL", re.compile(_EMAIL), 0.95,
            keywords=_EMAIL_KW, languages=frozenset({ALL_LANGUAGES})),)),
        RuleRecognizer("telephone", "1.0.0", (
            Rule("TELEPHONE", re.compile(_PHONE_LABEL, re.IGNORECASE), 0.9,
                 keywords=_PHONE_KW, entity_group=1, validator=_phone_ok,
                 languages=frozenset({"en"})),
            Rule("TELEPHONE", re.compile(_PHONE_INTL), 0.7, keywords=_PHONE_KW,
                 validator=_phone_ok, languages=frozenset({ALL_LANGUAGES})),
            Rule("TELEPHONE", re.compile(_PHONE_US), 0.65, keywords=_PHONE_KW,
                 validator=_phone_ok, context_required=False,
                 languages=frozenset({"en"})),
        )),
        RuleRecognizer("payment_card", "1.1.0", (Rule("PAYMENT_CARD", re.compile(_CARD), 0.95,
            validator=_card_ok, languages=frozenset({ALL_LANGUAGES})),)),
        RuleRecognizer("government_id", "1.0.0", (
            Rule("GOVERNMENT_ID", re.compile(_GOV_LABEL), 0.8,
                 keywords=_GOV_KW, validator=_gov_ok, entity_group=1, languages=frozenset({"en"})),
            Rule("GOVERNMENT_ID", re.compile(_SSN), 0.85,
                 keywords=_GOV_KW, languages=frozenset({"en"})),
            Rule("GOVERNMENT_ID", re.compile(_AADHAAR), 0.7,
                 keywords=_GOV_KW, validator=_gov_ok, context_required=True,
                 languages=frozenset({ALL_LANGUAGES})),
        )),
        RuleRecognizer("financial_account", "1.0.0", (
            Rule("FINANCIAL_ACCOUNT", re.compile(_IBAN), 0.95, validator=_iban_ok,
                 languages=frozenset({ALL_LANGUAGES})),
            Rule("FINANCIAL_ACCOUNT", re.compile(_IBAN_SPACED), 0.9, validator=_iban_ok,
                 languages=frozenset({ALL_LANGUAGES})),
            Rule("FINANCIAL_ACCOUNT", re.compile(_ACCT_LABEL), 0.7,
                 keywords=_ACCT_KW, validator=_acct_ok, entity_group=1, languages=frozenset({"en"})),
        )),
        RuleRecognizer("postal_address", "1.0.0", (
            Rule("POSTAL_ADDRESS", re.compile(_ADDRESS_LABEL, re.IGNORECASE), 0.7,
                 keywords=_ADDR_KW, entity_group=1, languages=frozenset({"en"})),
            Rule("POSTAL_ADDRESS", re.compile(_STREET + _ZIP), 0.75,
                 keywords=_ADDR_KW, languages=frozenset({"en"})),
        )),
        RuleRecognizer("auth_credential", "1.0.0", (
            Rule("AUTH_CREDENTIAL", re.compile(_SECRET_ASSIGN, re.IGNORECASE), 0.85,
                 keywords=_SECRET_KW, validator=_secret_ok, trim_trailing=".,;:!?)",
                 entity_group=1, languages=frozenset({ALL_LANGUAGES})),
            Rule("AUTH_CREDENTIAL", re.compile(_BEARER), 0.8,
                 keywords=_SECRET_KW, languages=frozenset({ALL_LANGUAGES})),
            Rule("AUTH_CREDENTIAL", re.compile(_PEM), 0.95,
                 keywords=_SECRET_KW, languages=frozenset({ALL_LANGUAGES})),
        )),
        RuleRecognizer("api_key", "1.0.0", (
            Rule("API_KEY", re.compile(_API_PREFIX), 0.9,
                 keywords=_API_KW, languages=frozenset({ALL_LANGUAGES})),
            Rule("API_KEY", re.compile(_API_ASSIGN, re.IGNORECASE), 0.75,
                 keywords=_API_KW, validator=_api_assigned_ok, entity_group=1,
                 languages=frozenset({ALL_LANGUAGES})),
        )),
        RuleRecognizer("confidential_doc", "1.0.0", (Rule(
            "CONFIDENTIAL_DOC_IDENTIFIER", re.compile(_DOC_LABEL, re.IGNORECASE), 0.7,
            keywords=_DOC_KW, validator=_doc_ok, entity_group=1, languages=frozenset({"en"})),)),
        RuleRecognizer("personal_name", "1.0.0", (
            Rule("PERSONAL_NAME", re.compile(_HONORIFIC), 0.65,
                 keywords=_NAME_KW, validator=_name_ok, method="context", entity_group=1,
                 languages=frozenset({"en"})),
            Rule("PERSONAL_NAME", re.compile(_NAME_LABEL), 0.6,
                 keywords=_NAME_KW, validator=_name_ok, method="context", entity_group=1,
                 languages=frozenset({"en"})),
        )),
    )


class DetectedEntity(Evidence):
    entity_type: EntityType
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    method: Method
    recognizer: str = Field(min_length=1, max_length=160)
    data_class: str
    label: str | None = Field(default=None, max_length=64)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class DetectionSignals(Evidence):
    """Counts and classes only; never entity text or values."""
    entity_count: int = Field(ge=0)
    counts_by_type: dict[str, int]
    counts_by_class: dict[str, int]
    has_credentials: bool
    has_restricted_pii: bool
    requires_minimization: bool
    max_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)


class DetectionReport(Evidence):
    text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    language: str = Field(min_length=2, max_length=16)
    model_version: str = Field(min_length=1, max_length=160)
    entities: tuple[DetectedEntity, ...]
    signals: DetectionSignals

    def log_record(self) -> dict:
        """Privacy-safe record: hashes, counts, classes and versions only."""
        return {
            "text_sha256": self.text_sha256,
            "language": self.language,
            "model_version": self.model_version,
            "entity_count": self.signals.entity_count,
            "counts_by_type": self.signals.counts_by_type,
            "counts_by_class": self.signals.counts_by_class,
            "has_credentials": self.signals.has_credentials,
            "requires_minimization": self.signals.requires_minimization,
        }


class DetectorConfig(Evidence):
    min_confidence: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    thresholds: dict[str, float] = Field(default_factory=dict)
    max_text_length: int = Field(default=65536, ge=1, le=1048576)
    max_entities: int = Field(default=512, ge=1, le=4096)
    languages: tuple[str, ...] = ("en",)


class NerCandidate(Evidence):
    entity_type: EntityType
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    label: str | None = Field(default=None, max_length=64)


class NerEngine(Protocol):
    """Provisioned NER port. Implementations wrap an already-loaded model."""
    name: str
    version: str
    languages: frozenset[str]

    def recognize(self, text: str, language: str) -> Iterable[NerCandidate]: ...


class ProvisionedNer:
    """Adapter for a caller-supplied spaCy-like pipeline (`nlp` object)."""

    _LABELS = {"PERSON": "PERSONAL_NAME", "EMAIL": "EMAIL", "PHONE": "TELEPHONE"}

    def __init__(self, nlp, *, name: str, version: str, languages: frozenset[str],
                 label_map: dict[str, str] | None = None):
        if nlp is None or not name or not version:
            raise ValueError("invalid_ner_engine")
        self._nlp, self.name, self.version = nlp, name, version
        self.languages = languages
        self._map = {**self._LABELS, **(label_map or {})}

    def recognize(self, text: str, language: str) -> Iterable[NerCandidate]:
        for ent in self._nlp(text).ents:
            entity_type = self._map.get(ent.label_)
            if entity_type is None:
                continue
            yield NerCandidate(entity_type=entity_type, start=ent.start_char, end=ent.end_char,
                               confidence=0.6, label=ent.label_)


class ProvisionedPresidio:
    """Adapter for a caller-supplied Presidio AnalyzerEngine instance.

    The engine must already be constructed by the deployment; this adapter never
    downloads spaCy models, NLTK data or Presidio recognizers.
    """

    _MAP = {
        "PERSON": "PERSONAL_NAME", "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "TELEPHONE",
        "US_SSN": "GOVERNMENT_ID", "CREDIT_CARD": "PAYMENT_CARD",
        "IBAN_CODE": "FINANCIAL_ACCOUNT", "US_PASSPORT": "GOVERNMENT_ID",
        "US_DRIVER_LICENSE": "GOVERNMENT_ID", "US_ITIN": "GOVERNMENT_ID",
        "US_BANK_NUMBER": "FINANCIAL_ACCOUNT", "CRYPTO": "FINANCIAL_ACCOUNT",
    }

    def __init__(self, analyzer, *, name: str = "presidio", version: str,
                 languages: frozenset[str] = frozenset({"en"}), label_map: dict[str, str] | None = None):
        if analyzer is None or not version:
            raise ValueError("invalid_ner_engine")
        self._analyzer, self.name, self.version = analyzer, name, version
        self.languages = languages
        self._map = {**self._MAP, **(label_map or {})}

    def recognize(self, text: str, language: str) -> Iterable[NerCandidate]:
        results = self._analyzer.analyze(text=text, language=language, score_threshold=0.0)
        for result in results:
            entity_type = self._map.get(result.entity_type)
            if entity_type is None:
                continue
            yield NerCandidate(entity_type=entity_type, start=result.start, end=result.end,
                               confidence=float(result.score), label=result.entity_type)


def supported_languages(detector: "PiiDetector") -> frozenset[str]:
    langs = set(BUILTIN_LANGUAGES)
    for recognizer in detector.recognizers:
        if ALL_LANGUAGES in recognizer.languages:
            langs.add(ALL_LANGUAGES)
        else:
            langs |= set(recognizer.languages)
    for ner in detector.ner_engines:
        langs |= set(ner.languages)
    return frozenset(langs)


class PiiDetector:
    """Deterministic layered detector. Sync and CPU-bound; callers needing
    isolation should run it in a worker. Output is detection evidence only."""

    def __init__(self, recognizers: Iterable[Recognizer] | None = None,
                 ner_engines: Iterable[NerEngine] | None = None,
                 config: DetectorConfig | None = None):
        self.config = DetectorConfig.model_validate(config or DetectorConfig())
        self.recognizers: list[Recognizer] = []
        self.ner_engines: list[NerEngine] = []
        for recognizer in recognizers or builtin_recognizers():
            self.register_recognizer(recognizer)
        for ner in ner_engines or ():
            self.register_ner(ner)
        self._version = self._compute_version()

    def _compute_version(self) -> str:
        parts = sorted(f"{r.name}:{r.version}" for r in self.recognizers)
        parts += sorted(f"ner:{n.name}:{n.version}" for n in self.ner_engines)
        digest = sha256("|".join(parts).encode()).hexdigest()[:16]
        return f"pii-{digest}"

    @property
    def model_version(self) -> str:
        return self._version

    def register_recognizer(self, recognizer: Recognizer) -> None:
        if not recognizer.languages or not recognizer.entity_types:
            raise ValueError("invalid_recognizer")
        for entity_type in recognizer.entity_types:
            if entity_type not in DATA_CLASS:
                raise ValueError("unknown_entity_type")
        self.recognizers.append(recognizer)
        self._version = self._compute_version()

    def register_ner(self, ner: NerEngine) -> None:
        if not ner.languages:
            raise ValueError("invalid_ner_engine")
        self.ner_engines.append(ner)
        self._version = self._compute_version()

    def supported_languages(self) -> frozenset[str]:
        return supported_languages(self)

    def _threshold(self, entity_type: str) -> float:
        return self.config.thresholds.get(entity_type, self.config.min_confidence)

    def _candidates(self, text: str, language: str) -> list[Candidate]:
        candidates: list[Candidate] = []
        for recognizer in self.recognizers:
            if language not in recognizer.languages and ALL_LANGUAGES not in recognizer.languages:
                continue
            try:
                for candidate in recognizer.recognize(text, language):
                    if 0 <= candidate.start < candidate.end <= len(text):
                        candidates.append(candidate)
            except Exception:
                # A failing recognizer abstains; it must not crash detection or leak errors.
                continue
        for ner in self.ner_engines:
            if language not in ner.languages:
                continue
            try:
                for found in ner.recognize(text, language):
                    candidates.append(Candidate(entity_type=found.entity_type, start=found.start,
                        end=found.end, confidence=found.confidence, method="ner",
                        recognizer=f"ner:{ner.name}:{ner.version}", label=found.label))
            except Exception:
                continue
        return candidates

    @staticmethod
    def _resolve_overlaps(candidates: list[Candidate]) -> list[Candidate]:
        """Greedy non-overlap: confidence, then span length, then earliest start."""
        ordered = sorted(candidates, key=lambda c: (-c.confidence, -(c.end - c.start), c.start, c.recognizer))
        accepted: list[Candidate] = []
        for candidate in ordered:
            if all(candidate.end <= kept.start or candidate.start >= kept.end for kept in accepted):
                accepted.append(candidate)
        return sorted(accepted, key=lambda c: (c.start, c.end))

    def detect(self, text: str, *, language: str = "en") -> DetectionReport:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("invalid_text")
        if len(text) > self.config.max_text_length:
            raise ValueError("text_too_long")
        if len(language) < 2 or len(language) > 16:
            raise ValueError("invalid_language")
        candidates = [c for c in self._candidates(text, language)
                      if c.confidence >= self._threshold(c.entity_type)]
        resolved = self._resolve_overlaps(candidates)[: self.config.max_entities]
        entities = tuple(DetectedEntity(
            entity_type=c.entity_type, start=c.start, end=c.end, text=text[c.start:c.end],
            confidence=c.confidence, method=c.method, recognizer=c.recognizer,
            data_class=DATA_CLASS[c.entity_type], label=c.label,
            fingerprint=sha256(text[c.start:c.end].encode()).hexdigest())
            for c in resolved)
        counts_type: dict[str, int] = {}
        counts_class: dict[str, int] = {}
        for entity in entities:
            counts_type[entity.entity_type] = counts_type.get(entity.entity_type, 0) + 1
            counts_class[entity.data_class] = counts_class.get(entity.data_class, 0) + 1
        signals = DetectionSignals(
            entity_count=len(entities), counts_by_type=counts_type, counts_by_class=counts_class,
            has_credentials=any(e.data_class == "credentials_secrets" for e in entities),
            has_restricted_pii=any(e.data_class == "restricted_pii" for e in entities),
            requires_minimization=bool(entities),
            max_confidence=max((e.confidence for e in entities), default=0.0))
        return DetectionReport(text_sha256=sha256(text.encode()).hexdigest(), language=language,
                               model_version=self.model_version, entities=entities, signals=signals)

    def detect_batch(self, texts: Iterable[str], *, language: str = "en") -> tuple[DetectionReport, ...]:
        items = tuple(texts)
        if not items or len(items) > 1024:
            raise ValueError("invalid_batch")
        return tuple(self.detect(text, language=language) for text in items)


def assess_privacy(report: DetectionReport) -> dict:
    """Summarize detection signals for policy input; contains no entity values."""
    signals = report.signals
    return {
        "model_version": report.model_version,
        "language": report.language,
        "entity_count": signals.entity_count,
        "counts_by_type": dict(signals.counts_by_type),
        "counts_by_class": dict(signals.counts_by_class),
        "has_credentials": signals.has_credentials,
        "has_restricted_pii": signals.has_restricted_pii,
        "requires_minimization": signals.requires_minimization,
        "max_confidence": signals.max_confidence,
    }
