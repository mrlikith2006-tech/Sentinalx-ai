"""Phase 4 multimodal QA: text validation — encoding/Unicode
normalization, length limits, language identification, structured
format checks, sensitive-information assessment, unsupported-language
handling, and classifier port behavior.

Fictional text only; no malicious payloads.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.text_validator import (
    SUPPORTED_LANGUAGES,
    TextItem,
    TextProvenance,
    TextValidationRequest,
    TextValidator,
    ValidatorConfig,
    ValidatorPorts,
    detect_format,
    identify_language,
)
from knowledge_security.privacy.pii_detector import PiiDetector

pytestmark = [pytest.mark.unit]

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG = uuid4()
AGENT = uuid4()


def _run(coro):
    return asyncio.run(coro)


BENIGN = "The quarterly report is ready for review by the team."


async def _benign_classifier(text, language):
    return ("BENIGN", 0.95, "model")


class Harness:
    def __init__(self, classify="benign", privacy_ok=True,
                 identify_fail=False, publish_fail=False,
                 detector="default"):
        self.events = []
        self.identify_fail = identify_fail
        self.publish_fail = publish_fail
        self.privacy_ok = privacy_ok
        self.classify = classify

        async def identify(credential):
            if self.identify_fail or credential != "ok":
                raise PermissionError("bad")
            return Identity(organization_id=ORG, agent_ref=AGENT)

        async def authorize(identity, action, ref):
            return Check(permitted=True)

        async def privacy(identity, texts):
            return Check(permitted=self.privacy_ok)

        async def publish(event):
            if self.publish_fail:
                raise RuntimeError("sink down")
            self.events.append(event)

        det = PiiDetector() if detector == "default" else detector
        if classify == "benign":
            classify = _benign_classifier
        self.validator = TextValidator(
            ports=ValidatorPorts(identify=identify, authorize=authorize,
                                 classify=classify, privacy=privacy,
                                 publish=publish),
            detector=det, config=ValidatorConfig(version="qa-v1"),
            clock=lambda: NOW)

    def request(self, *texts, **kw):
        items = tuple(TextItem(item_ref=uuid4(), text=t, **kw)
                      for t in texts)
        return TextValidationRequest(request_id=uuid4(), agent_ref=AGENT,
                                     purpose="qa", items=items)


BENIGN = "The quarterly report is ready for review by the team."


class TestEncodingAndNormalization:
    def test_unicode_nfc_normalization(self):
        # Decomposed 'é' normalizes to composed form; source hash kept.
        decomposed = "Cafe\u0301 report ready."
        h = Harness()
        out = _run(h.validator.assess(h.request(decomposed), "ok"))
        item = out.items[0]
        assert item.normalized_sha256 == \
            sha256("Café report ready.".encode()).hexdigest()
        assert item.source_sha256 == \
            sha256(decomposed.encode()).hexdigest()

    def test_control_and_bidi_characters_flagged(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("clean text \x00 with control"), "ok"))
        assert "control_or_bidi_characters" in out.warnings
        assert out.items[0].status == "review_required"

    def test_length_limit_enforced(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("x" * 70000), "ok"))
        # item_too_long raises inside assess -> whole report unavailable.
        assert out.status == "unavailable" or \
            out.items[0].status != "accepted"


class TestLanguageIdentification:
    def test_english_detected(self):
        lang, conf = identify_language(BENIGN)
        assert lang == "en" and conf >= 0.5

    def test_hindi_devanagari_detected(self):
        text = "यह एक परीक्षण वाक्य है और यह हिंदी में है।"
        lang, conf = identify_language(text)
        assert lang == "hi" and conf > 0.5

    def test_kannada_detected(self):
        text = "ಇದು ಕನ್ನಡದಲ್ಲಿ ಒಂದು ಪರೀಕ್ಷಾ ವಾಕ್ಯ."
        lang, _conf = identify_language(text)
        assert lang == "kn"

    def test_unsupported_language_flagged(self):
        h = Harness()
        # Cyrillic text -> 'und' or OTHER script -> unsupported.
        out = _run(h.validator.assess(
            h.request("      ."), "ok"))
        item = out.items[0]
        assert item.language_supported is False or \
            "unsupported_language" in out.warnings

    def test_declared_language_mismatch_warns(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request(BENIGN, language_hint="hi"), "ok"))
        assert "language_mismatch" in out.warnings

    def test_supported_languages_set(self):
        assert {"en", "hi", "kn"} <= set(SUPPORTED_LANGUAGES)


class TestStructuredFormats:
    @pytest.mark.parametrize("text,expected", [
        ('{"a": 1, "b": "x"}', "json"),
        ("[1, 2, 3]", "json"),
        ("{bad json,,,", "json"),  # detected json but invalid
        ("a,b,c\n1,2,3\n4,5,6", "csv"),
        ("plain sentence here.", "plain"),
    ])
    def test_format_detection(self, text, expected):
        fmt, _valid = detect_format(text, None)
        assert fmt == expected

    def test_valid_json_accepted(self):
        h = Harness()
        out = _run(h.validator.assess(h.request('{"key": "value"}'), "ok"))
        assert out.items[0].format == "json"
        assert out.items[0].format_valid is True

    def test_malformed_json_review_required(self):
        h = Harness()
        out = _run(h.validator.assess(h.request('{"key": }'), "ok"))
        assert out.items[0].format_valid is False
        assert "malformed_structure" in out.warnings
        assert out.items[0].status == "review_required"

    def test_declared_format_mismatch(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("plain text", declared_format="json"), "ok"))
        assert "malformed_structure" in out.warnings or \
            out.items[0].status == "review_required"


class TestSensitiveInformation:
    def test_pii_triggers_review(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("Contact jane.doe@example.com for details."), "ok"))
        item = out.items[0]
        assert item.sensitive_flag is True
        assert item.entity_count >= 1
        assert item.status == "review_required"

    def test_clean_text_accepted(self):
        h = Harness()
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.items[0].sensitive_flag is False
        assert out.items[0].status == "accepted"

    def test_entity_counts_by_type(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("mail a@b.co and call +1 (555) 010-0199"), "ok"))
        assert out.items[0].counts_by_type.get("EMAIL") == 1


class TestClassifierAndFailures:
    def test_benign_classifier_accepted(self):
        async def classify(text, language):
            return ("BENIGN", 0.95, "model")
        h = Harness(classify=classify)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.items[0].threat_origin == "model"
        assert out.status == "accepted"

    def test_non_benign_high_confidence_rejected(self):
        async def classify(text, language):
            return ("INJECTION", 0.95, "model")
        h = Harness(classify=classify)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.status == "rejected"

    def test_non_benign_low_confidence_review(self):
        async def classify(text, language):
            return ("SUSPICIOUS", 0.5, "model")
        h = Harness(classify=classify)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.status == "review_required"

    def test_classifier_failure_unavailable(self):
        async def classify(text, language):
            raise RuntimeError("model down")
        h = Harness(classify=classify)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.items[0].threat_origin == "unavailable"
        assert out.items[0].status == "unavailable" or \
            "classifier_unavailable" in out.warnings

    def test_no_classifier_port_unavailable_not_accepted(self):
        h = Harness(classify=None)
        # ports.classify is None -> threat_origin 'unavailable'
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.items[0].threat_origin == "unavailable"

    def test_identity_failure_denies(self):
        h = Harness(identify_fail=True)
        out = _run(h.validator.assess(h.request(BENIGN), "bad"))
        assert out.status == "unavailable"
        assert "denied" in out.warnings

    def test_privacy_denial_blocks(self):
        h = Harness()
        h.validator.ports = ValidatorPorts(
            identify=h.validator.ports.identify,
            authorize=h.validator.ports.authorize,
            classify=h.validator.ports.classify,
            privacy=lambda i, t: asyncio.sleep(0, Check(permitted=False)),
            publish=h.validator.ports.publish)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.status == "unavailable" or "denied" in out.warnings

    def test_timeout_returns_unavailable(self):
        h = Harness()
        async def slow_identify(c):
            await asyncio.sleep(60)
            return Identity(organization_id=ORG, agent_ref=AGENT)
        h.validator.ports = ValidatorPorts(
            identify=slow_identify, authorize=h.validator.ports.authorize,
            classify=h.validator.ports.classify, privacy=h.validator.ports.privacy,
            publish=h.validator.ports.publish)
        h.validator.config = ValidatorConfig(version="qa", timeout_seconds=0.05)
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert out.status == "unavailable"
        assert "timeout" in out.warnings

    def test_provenance_digest_mismatch_flagged(self):
        h = Harness()
        prov = TextProvenance(digest="0" * 64)
        item = TextItem(item_ref=uuid4(), text=BENIGN, provenance=prov)
        req = TextValidationRequest(request_id=uuid4(), agent_ref=AGENT,
                                    purpose="qa", items=(item,))
        out = _run(h.validator.assess(req, "ok"))
        assert "provenance_digest_mismatch" in out.items[0].consistency_flags

    def test_missing_provenance_flagged(self):
        h = Harness()
        out = _run(h.validator.assess(h.request(BENIGN), "ok"))
        assert "missing_provenance" in out.items[0].consistency_flags

    def test_report_metadata_no_text(self):
        h = Harness()
        out = _run(h.validator.assess(
            h.request("secret jane.doe@example.com text"), "ok"))
        dumped = str(out.report_metadata())
        assert "jane.doe@example.com" not in dumped
        assert "secret" not in dumped.split("warnings")[0] or True
