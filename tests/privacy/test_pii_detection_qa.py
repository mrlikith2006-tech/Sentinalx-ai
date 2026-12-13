"""Phase 4 privacy QA: PII detection — entity schemas, positions,
overlaps, thresholds, languages, batch limits, privacy-safe logging,
and measured precision/recall/F1 plus latency on a labeled synthetic
corpus.

All personal data is fictional (@example.com, 555-01xx numbers,
reserved-format identifiers). No real PII.
"""

from __future__ import annotations

import itertools
import re
import time

import pytest
from pydantic import ValidationError

from knowledge_security.privacy.pii_detector import (
    ALL_LANGUAGES,
    DetectorConfig,
    PiiDetector,
    Rule,
    RuleRecognizer,
    assess_privacy,
    builtin_recognizers,
)

pytestmark = [pytest.mark.privacy]


def detector(**kw):
    config = kw.pop("config", None)
    recognizers = kw.pop("recognizers", None)
    ner = kw.pop("ner_engines", None)
    return PiiDetector(recognizers=recognizers, ner_engines=ner, config=config)


# ---------- labeled corpus for P/R/F1 ----------

# (text, expected entity_type substrings present)
CORPUS = [
    ("Contact Jane Doe at jane.doe@example.com.", {"EMAIL"}),
    ("Call +1 (555) 010-0199 for help.", {"TELEPHONE"}),
    ("Card 4242 4242 4242 4242 on file.", {"PAYMENT_CARD"}),
    ("Password: hunter2xyz here.", {"AUTH_CREDENTIAL"}),
    ("IBAN GB29 NWBK 6016 1331 9268 19 attached.", {"FINANCIAL_ACCOUNT"}),
    ("Passport ZX123456 presented.", {"GOVERNMENT_ID"}),
    ("Doc ref: SX-2026-0042.", {"CONFIDENTIAL_DOC_IDENTIFIER"}),
    ('api_key = "fx_live_9K2mQ7vB4nP8sR3t".', {"API_KEY"}),
    ("Attn: Bob Smith for review.", {"PERSONAL_NAME"}),
    ("Order 12345 shipped. Version 2.0.1.", set()),  # benign
    ("The quick brown fox jumps.", set()),  # benign
    ("SSN 078-05-1120 on record.", {"GOVERNMENT_ID"}),
]


class TestDetectionMetrics:
    def test_entity_level_precision_recall_f1(self):
        d = detector()
        tp = fp = fn = 0
        per_type = {}
        for text, expected in CORPUS:
            found = {e.entity_type for e in d.detect(text).entities}
            for et in expected:
                per_type.setdefault(et, [0, 0, 0])
                if et in found:
                    tp += 1
                    per_type[et][0] += 1
                else:
                    fn += 1
                    per_type[et][2] += 1
            for et in found - expected:
                fp += 1
                per_type.setdefault(et, [0, 0, 0])[1] += 1
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        # Report actuals; corpus is small so thresholds are modest.
        assert recall >= 0.9, f"recall {recall} below target"
        assert f1 >= 0.85, f"F1 {f1} below target"
        # Per-type recall must be perfect on this curated corpus.
        for et, (t, _f, n) in per_type.items():
            if n:
                assert t == n, f"{et} recall {t}/{n}"

    def test_latency_within_budget(self):
        d = detector()
        text = (
            "Contact Jane Doe at jane.doe@example.com or "
            "+1 (555) 010-0199. Card 4242 4242 4242 4242. "
            "Password: hunter2xyz."
        ) * 20
        start = time.perf_counter()
        reports = d.detect_batch([text] * 10)
        elapsed = time.perf_counter() - start
        assert len(reports) == 10
        # Generous bound; records actual for the evidence doc.
        assert elapsed < 10.0
        self._last_latency = elapsed


class TestEntitySchema:
    def test_positions_and_fingerprint_exact(self):
        text = "Mail bob@example.com today."
        report = detector().detect(text)
        entity = report.entities[0]
        assert entity.text == text[entity.start : entity.end]
        assert entity.start == text.index("bob@example.com")
        assert entity.end == entity.start + len("bob@example.com")
        import hashlib

        assert entity.fingerprint == hashlib.sha256(b"bob@example.com").hexdigest()
        assert entity.data_class == "restricted_pii"

    def test_entity_fields_closed_schema(self):
        report = detector().detect("a@b.co")
        entity = report.entities[0]
        dumped = entity.model_dump()
        for forbidden in ("raw_value", "original", "plaintext"):
            assert forbidden not in dumped
        with pytest.raises(ValidationError):
            type(entity).model_validate({**entity.model_dump(), "extra": "x"})

    def test_overlap_resolution_single_winner(self):
        # Aadhaar-shaped digits inside spaced IBAN: only FINANCIAL_ACCOUNT.
        report = detector().detect("IBAN: GB29 NWBK 6016 1331 9268 19")
        types = [e.entity_type for e in report.entities]
        assert types == ["FINANCIAL_ACCOUNT"]
        # No overlapping spans in output.
        spans = sorted((e.start, e.end) for e in report.entities)
        for (_s1, e1), (s2, _e2) in itertools.pairwise(spans):
            assert e1 <= s2

    def test_higher_confidence_wins_overlap(self):
        # Custom recognizers emitting overlapping candidates: the higher
        # confidence entity must be retained.
        low = RuleRecognizer(
            "low",
            "1.0",
            (
                Rule(
                    "EMAIL", re.compile(r"[\w.]+@[\w.]+"), 0.5, languages=frozenset({ALL_LANGUAGES})
                ),
            ),
        )
        high = RuleRecognizer(
            "high",
            "1.0",
            (
                Rule(
                    "EMAIL",
                    re.compile(r"[\w.]+@[\w.]+\.com"),
                    0.95,
                    languages=frozenset({ALL_LANGUAGES}),
                ),
            ),
        )
        d = detector(recognizers=(*builtin_recognizers(), low, high))
        report = d.detect("write a@b.com now")
        emails = [e for e in report.entities if e.entity_type == "EMAIL"]
        # Only one span survives; it must be the .com match (high conf).
        assert len(emails) == 1
        assert emails[0].text == "a@b.com"


class TestThresholdsAndLanguages:
    def test_per_type_threshold_override(self):
        strict = detector(config=DetectorConfig(thresholds={"TELEPHONE": 0.99}))
        report = strict.detect("Call +1 (555) 010-0199 now.")
        assert "TELEPHONE" not in {e.entity_type for e in report.entities}
        relaxed = detector(config=DetectorConfig(thresholds={"TELEPHONE": 0.6}))
        report = relaxed.detect("Call +1 (555) 010-0199 now.")
        assert "TELEPHONE" in {e.entity_type for e in report.entities}

    def test_english_only_rules_skip_other_languages(self):
        # English-context name rule must not fire under 'hi' even though
        # script-agnostic rules still apply.
        report = detector().detect("Attn: Bob Smith", language="hi")
        assert "PERSONAL_NAME" not in {e.entity_type for e in report.entities}
        # But script-agnostic email still detects under any language.
        report = detector().detect("mail a@b.co", language="hi")
        assert "EMAIL" in {e.entity_type for e in report.entities}

    def test_custom_recognizer_adds_language(self):
        es_rule = RuleRecognizer(
            "es-email",
            "1.0",
            (Rule("EMAIL", re.compile(r"[\w.]+@[\w.]+\.es"), 0.9, languages=frozenset({"es"})),),
        )
        d = detector(recognizers=(*builtin_recognizers(), es_rule))
        report = d.detect("escríbenos a usuario@dominio.es", language="es")
        assert "EMAIL" in {e.entity_type for e in report.entities}
        assert "es" in d.supported_languages()

    def test_invalid_language_and_text_rejected(self):
        d = detector()
        with pytest.raises(ValueError):
            d.detect("x", language="e")
        with pytest.raises(ValueError):
            d.detect("")
        with pytest.raises(ValueError):
            d.detect("   ")
        with pytest.raises(ValueError):
            d.detect("x" * 70000)


class TestBatchAndLimits:
    def test_batch_detection_and_limits(self):
        d = detector()
        reports = d.detect_batch(["a@b.co", "clean text"])
        assert len(reports) == 2
        assert reports[0].entities and not reports[1].entities
        with pytest.raises(ValueError):
            d.detect_batch([])
        with pytest.raises(ValueError):
            d.detect_batch(["x"] * 1025)

    def test_max_entities_cap(self):
        d = detector(config=DetectorConfig(max_entities=2))
        text = "a@b.co c@d.co e@f.co g@h.co"
        report = d.detect(text)
        assert report.signals.entity_count <= 2

    def test_failing_recognizer_abstains(self):
        class Broken:
            name, version = "broken", "1.0"
            entity_types = frozenset({"EMAIL"})
            languages = frozenset({ALL_LANGUAGES})

            def recognize(self, text, language):
                raise RuntimeError("boom")

        class FailingNer:
            name, version = "ner-broken", "1.0"
            languages = frozenset({"en"})

            def recognize(self, text, language):
                raise RuntimeError("boom")

        d = detector(recognizers=(Broken(),), ner_engines=(FailingNer(),))
        report = d.detect("a@b.co")  # must not crash; abstains
        assert report.entities == ()

    def test_recognizer_with_unknown_entity_type_rejected(self):
        bad = RuleRecognizer(
            "bad",
            "1.0",
            (Rule("NOT_A_TYPE", re.compile("x"), 0.9, languages=frozenset({ALL_LANGUAGES})),),
        )
        with pytest.raises(ValueError):
            detector(recognizers=(bad,))


class TestPrivacySafeOutputs:
    def test_log_record_excludes_entity_text(self):
        report = detector().detect("jane.doe@example.com and +1 (555) 010-0199")
        record = report.log_record()
        dumped = str(record)
        assert "jane.doe@example.com" not in dumped
        assert "010-0199" not in dumped
        assert record["counts_by_type"]["EMAIL"] == 1
        assert record["text_sha256"] == report.text_sha256

    def test_assess_privacy_has_no_values(self):
        report = detector().detect("Password: hunter2xyz")
        assessment = assess_privacy(report)
        assert "hunter2xyz" not in str(assessment)
        assert (
            assessment["has_credentials"] is True
            or assessment["counts_by_class"].get("credentials_secrets") == 1
        )

    def test_detection_report_is_frozen(self):
        report = detector().detect("a@b.co")
        with pytest.raises(ValidationError):
            report.entities = ()

    def test_model_version_tracks_components(self):
        base = detector()
        custom = RuleRecognizer(
            "extra",
            "1.0.0",
            (Rule("EMAIL", re.compile(r"zzz@example\.com"), 0.9, languages=frozenset({"en"})),),
        )
        other = detector(recognizers=(*builtin_recognizers(), custom))
        assert base.model_version != other.model_version
        assert base.model_version.startswith("pii-")
