from hashlib import sha256

import pytest

from knowledge_security.privacy.pii_detector import (
    DATA_CLASS,
    DetectionReport,
    DetectorConfig,
    PiiDetector,
    ProvisionedNer,
    ProvisionedPresidio,
    Rule,
    RuleRecognizer,
    assess_privacy,
    builtin_recognizers,
    supported_languages,
)


def detector(**kwargs):
    return PiiDetector(**kwargs)


def types(report):
    return [e.entity_type for e in report.entities]


def test_all_supported_entity_types_detected():
    text = (
        "Contact Jane Doe at jane.doe@example.com or +1 (555) 010-0199. "
        "Card 4242 4242 4242 4242. Password: hunter2xyz. "
        "IBAN GB29 NWBK 6016 1331 9268 19. Passport ZX123456. "
        "Doc ref: SX-2026-0042. api_key = \"fx_live_9K2mQ7vB4nP8sR3t\"."
    )
    report = detector().detect(text)
    assert set(types(report)) == {
        "PERSONAL_NAME", "EMAIL", "TELEPHONE", "PAYMENT_CARD", "AUTH_CREDENTIAL",
        "FINANCIAL_ACCOUNT", "GOVERNMENT_ID", "CONFIDENTIAL_DOC_IDENTIFIER", "API_KEY",
    }
    by_type = {e.entity_type: e for e in report.entities}
    assert by_type["EMAIL"].text == "jane.doe@example.com"
    assert by_type["PAYMENT_CARD"].text == "4242 4242 4242 4242"
    assert by_type["GOVERNMENT_ID"].text == "ZX123456"
    assert by_type["AUTH_CREDENTIAL"].text == "hunter2xyz"


def test_positions_and_fingerprints():
    text = "Mail bob@example.com today."
    report = detector().detect(text)
    entity = report.entities[0]
    assert text[entity.start:entity.end] == entity.text
    assert entity.fingerprint == sha256(entity.text.encode()).hexdigest()
    assert report.text_sha256 == sha256(text.encode()).hexdigest()


def test_data_class_mapping():
    assert DATA_CLASS["API_KEY"] == "credentials_secrets"
    assert DATA_CLASS["AUTH_CREDENTIAL"] == "credentials_secrets"
    assert DATA_CLASS["EMAIL"] == "restricted_pii"
    assert DATA_CLASS["CONFIDENTIAL_DOC_IDENTIFIER"] == "confidential"


def test_invalid_luhn_card_rejected():
    report = detector().detect("Card 4242 4242 4242 4243 expires soon.")
    assert "PAYMENT_CARD" not in types(report)


def test_card_digit_groups_do_not_become_aadhaar():
    report = detector().detect("Card 4242 4242 4242 4242 and IBAN GB29 NWBK 6016 1331 9268 19.")
    assert types(report).count("GOVERNMENT_ID") == 0
    assert "PAYMENT_CARD" in types(report) and "FINANCIAL_ACCOUNT" in types(report)


def test_clean_text_has_no_entities():
    report = detector().detect("The quarterly report was published on Tuesday.")
    assert report.entities == ()
    assert report.signals.entity_count == 0
    assert not report.signals.requires_minimization


def test_benign_numbers_not_flagged():
    report = detector().detect("Order 12345 shipped. Version 2.0.1. UUID 123e4567-e89b-12d3-a456-426614174000.")
    assert report.entities == ()


def test_overlap_resolution_prefers_confidence():
    # Aadhaar-shaped digits inside a valid spaced IBAN must not double-report.
    report = detector().detect("IBAN: GB29 NWBK 6016 1331 9268 19")
    assert types(report) == ["FINANCIAL_ACCOUNT"]


def test_threshold_configuration():
    strict = detector(config=DetectorConfig(min_confidence=0.99))
    report = strict.detect("Call +1 (555) 010-0199 for details.")
    # International phone without context keyword scores 0.7.
    assert "TELEPHONE" not in types(report)
    relaxed = detector(config=DetectorConfig(thresholds={"TELEPHONE": 0.6}))
    assert "TELEPHONE" in types(relaxed.detect("Call +1 (555) 010-0199 for details."))


def test_custom_recognizer_org_defined():
    pattern = __import__("re").compile(r"\bEMP-\d{5}\b")
    recognizer = RuleRecognizer("org_employee_id", "1.0.0", (
        Rule("ORG_DEFINED_SENSITIVE", pattern, 0.9, keywords=("employee", "emp"),
             languages=frozenset({"en"})),))
    report = detector(recognizers=builtin_recognizers() + (recognizer,)).detect(
        "Employee id EMP-12345 on file.")
    entity = next(e for e in report.entities if e.entity_type == "ORG_DEFINED_SENSITIVE")
    assert entity.text == "EMP-12345"
    assert entity.data_class == "restricted_pii"


def test_register_recognizer_rejects_unknown_type():
    recognizer = RuleRecognizer("bad", "1.0.0", (
        Rule("NOT_A_TYPE", __import__("re").compile(r"x"), 0.9),))
    with pytest.raises(ValueError):
        detector(recognizers=()).register_recognizer(recognizer)


def test_provisioned_ner_adapter():
    class Ent:
        def __init__(self, label, start, end):
            self.label_, self.start_char, self.end_char = label, start, end

    class Doc:
        def __init__(self, text):
            self.ents = [Ent("PERSON", text.index("Zed"), text.index("Zed") + 3)]

    class Nlp:
        def __call__(self, text):
            return Doc(text)

    ner = ProvisionedNer(Nlp(), name="fake-spacy", version="t1", languages=frozenset({"en"}))
    report = detector(ner_engines=(ner,)).detect("Zed went home.")
    entity = report.entities[0]
    assert entity.entity_type == "PERSONAL_NAME" and entity.method == "ner"
    assert entity.recognizer == "ner:fake-spacy:t1"


def test_provisioned_presidio_adapter_maps_labels():
    class Result:
        entity_type, start, end, score = "PERSON", 4, 12, 0.85

    class Analyzer:
        def analyze(self, *, text, language, score_threshold):
            return [Result()]

    ner = ProvisionedPresidio(Analyzer(), version="test-1")
    candidates = list(ner.recognize("Hi Ada Lovelace", "en"))
    assert candidates[0].entity_type == "PERSONAL_NAME"
    assert candidates[0].start == 4 and candidates[0].end == 12


def test_failing_recognizer_abstains():
    class Broken:
        name, version = "broken", "1"
        entity_types = frozenset({"EMAIL"})
        languages = frozenset({"en"})

        def recognize(self, text, language):
            raise RuntimeError("boom")

    report = detector(recognizers=(Broken(),)).detect("a@b.co")
    assert report.entities == ()


def test_batch_detection():
    reports = detector().detect_batch(["a@b.co", "nothing sensitive"])
    assert len(reports) == 2 and reports[0].entities and not reports[1].entities
    with pytest.raises(ValueError):
        detector().detect_batch([])


def test_language_scoping():
    report = detector().detect("Call +1 (555) 010-0199", language="hi")
    # Script-agnostic phone rule still applies; English-only rules do not.
    assert "TELEPHONE" in types(report)
    assert supported_languages(detector()) >= {"en", "*"}
    with pytest.raises(ValueError):
        detector().detect("x", language="e")


def test_model_version_changes_with_recognizers():
    base = detector()
    custom = RuleRecognizer("extra", "1.0.0", (
        Rule("EMAIL", __import__("re").compile(r"x@example\.com"), 0.9,
             languages=frozenset({"en"})),))
    other = detector(recognizers=builtin_recognizers() + (custom,))
    assert base.model_version != other.model_version


def test_log_record_has_no_entity_text():
    report = detector().detect("jane.doe@example.com")
    record = report.log_record()
    assert "jane.doe@example.com" not in str(record)
    assert record["counts_by_type"] == {"EMAIL": 1}
    assert record["text_sha256"] == report.text_sha256


def test_privacy_signals_and_assessment():
    report = detector().detect("Password: hunter2xyz and jane@example.com")
    assert report.signals.has_credentials and report.signals.has_restricted_pii
    assessment = assess_privacy(report)
    assert assessment["requires_minimization"] and "hunter2xyz" not in str(assessment)


def test_input_validation():
    d = detector()
    with pytest.raises(ValueError):
        d.detect("")
    with pytest.raises(ValueError):
        d.detect("x" * 70000)
    with pytest.raises(ValueError):
        d.detect("text", language="e")


def test_report_is_frozen_evidence():
    report = detector().detect("a@b.co")
    assert isinstance(report, DetectionReport)
    with pytest.raises(Exception):
        report.language = "fr"


def test_all_entity_types_literal_coverage():
    expected = {"PERSONAL_NAME", "EMAIL", "TELEPHONE", "POSTAL_ADDRESS", "GOVERNMENT_ID",
                "FINANCIAL_ACCOUNT", "PAYMENT_CARD", "AUTH_CREDENTIAL", "API_KEY",
                "CONFIDENTIAL_DOC_IDENTIFIER", "ORG_DEFINED_SENSITIVE"}
    covered = set()
    for r in builtin_recognizers():
        covered |= set(r.entity_types)
    covered.add("ORG_DEFINED_SENSITIVE")  # via custom recognizer registration
    assert covered == expected
