"""Phase 4 privacy QA: redaction transforms (mask/remove/replace/
generalize/pseudonymize), structured JSON redaction, batch, residual
sensitive-information assessment, utility metrics, and privacy-safe
report metadata.

Fictional data only. Pseudonymization is tested as *not* guaranteed
anonymization.
"""

from __future__ import annotations

import json
import re
from hashlib import sha256

import pytest

from knowledge_security.privacy.anonymizer import HmacPseudonymizer
from knowledge_security.privacy.data_redactor import (
    DataRedactor,
    FieldPolicy,
    RedactionPolicy,
    RedactionRule,
    default_policy,
)
from knowledge_security.privacy.pii_detector import (
    ALL_LANGUAGES,
    PiiDetector,
    Rule,
    RuleRecognizer,
)

pytestmark = [pytest.mark.privacy]


def detector():
    return PiiDetector()


def redactor(policy=None, det=None, pseudonymizer=None):
    return DataRedactor(det or detector(), policy or default_policy(), pseudonymizer=pseudonymizer)


TEXT = "Contact Jane Doe at jane.doe@example.com or +1 (555) 010-0199. Password: hunter2xyz."


class TestTransformMethods:
    def _policy(self, *rules):
        return RedactionPolicy(version="qa-v1", rules=tuple(rules))

    def test_mask_preserves_shape_not_value(self):
        r = redactor(
            self._policy(RedactionRule(entity_type="EMAIL", method="MASK", keep_domain=True))
        )
        out = r.redact_text("mail jane.doe@example.com now")
        assert "jane.doe" not in out.text
        assert "example.com" in out.text  # domain retained by policy
        assert "*" in out.text

    def test_remove_eliminates_entity(self):
        r = redactor(self._policy(RedactionRule(entity_type="EMAIL", method="REMOVE")))
        out = r.redact_text("mail jane.doe@example.com now")
        assert "jane.doe@example.com" not in out.text
        assert out.entities[0].method == "REMOVE"

    def test_replace_uses_placeholder(self):
        r = redactor(
            self._policy(
                RedactionRule(entity_type="EMAIL", method="REPLACE", placeholder="[EMAIL-REDACTED]")
            )
        )
        out = r.redact_text("mail jane.doe@example.com now")
        assert "[EMAIL-REDACTED]" in out.text
        assert "jane.doe" not in out.text

    def test_generalize_emits_category_label(self):
        r = redactor(self._policy(RedactionRule(entity_type="EMAIL", method="GENERALIZE")))
        out = r.redact_text("mail jane.doe@example.com now")
        assert "jane.doe" not in out.text
        assert "[EMAIL]" in out.text or "@" in out.text

    def test_pseudonymize_requires_pseudonymizer(self):
        r = redactor(self._policy(RedactionRule(entity_type="EMAIL", method="PSEUDONYMIZE")))
        with pytest.raises(ValueError, match="pseudonymizer_required"):
            r.redact_text("mail jane.doe@example.com now")

    def test_default_policy_removes_credentials(self):
        out = redactor().redact_text(TEXT)
        assert "hunter2xyz" not in out.text
        assert out.counts_by_method.get("REMOVE", 0) >= 1

    def test_wildcard_rule_matches_any_type(self):
        r = redactor(self._policy(RedactionRule(entity_type="*", method="REMOVE")))
        out = r.redact_text(TEXT)
        for leaked in ("jane.doe@example.com", "010-0199", "hunter2xyz"):
            assert leaked not in out.text


class TestJsonRedaction:
    def test_nested_strings_redacted_structure_preserved(self):
        data = {
            "user": {"email": "jane.doe@example.com", "age": 30},
            "contacts": [{"phone": "+1 (555) 010-0199"}],
        }
        redacted, report = redactor().redact_json(data)
        assert redacted["user"]["age"] == 30
        assert isinstance(redacted["user"]["email"], str)
        assert "jane.doe@example.com" not in json.dumps(redacted)
        assert "010-0199" not in json.dumps(redacted)
        assert report.utility["fields_transformed"] >= 2

    def test_field_policy_overrides_per_path(self):
        policy = RedactionPolicy(
            version="qa-v1",
            rules=(RedactionRule(entity_type="*", method="MASK"),),
            field_policies=(
                FieldPolicy(
                    path="public.note", rule=RedactionRule(entity_type="*", method="REMOVE")
                ),
            ),
        )
        r = DataRedactor(detector(), policy)
        data = {
            "public": {"note": "call jane@example.com"},
            "private": {"note": "call bob@example.com"},
        }
        redacted, _ = r.redact_json(data)
        # Field policy only applies to public.note path.
        assert redacted["public"]["note"] != data["public"]["note"]

    def test_non_string_scalars_untouched(self):
        data = {"n": 42, "b": True, "x": None, "f": 1.5, "s": "jane@example.com"}
        redacted, _ = redactor().redact_json(data)
        assert redacted["n"] == 42 and redacted["b"] is True
        assert redacted["x"] is None and redacted["f"] == 1.5
        assert "jane@example.com" not in redacted["s"]

    def test_unsupported_json_type_rejected(self):
        with pytest.raises(ValueError):
            redactor().redact_json({"bad": object()})

    def test_string_limit_enforced(self):
        data = {f"k{i}": "v" for i in range(5000)}
        with pytest.raises(ValueError):
            redactor().redact_json(data)


class TestBatchAndResidual:
    def test_batch_redaction(self):
        r = redactor()
        results = r.redact_batch(["a@b.co", "clean", "c@d.co"])
        assert len(results) == 3
        assert "a@b.co" not in results[0].text
        assert results[1].text == "clean"
        with pytest.raises(ValueError):
            r.redact_batch([])

    def test_residual_assessment_counts_survivors(self):
        # Custom recognizer detects TOKEN-xxx; REPLACE placeholder still
        # matches the pattern -> genuine residual must be counted.
        pattern = re.compile(r"TOKEN-[A-Za-z0-9]{6}")
        rec = RuleRecognizer(
            "tok", "1.0", (Rule("API_KEY", pattern, 0.95, languages=frozenset({ALL_LANGUAGES})),)
        )
        det = PiiDetector(recognizers=(*builtin_safe(), rec))
        policy = RedactionPolicy(
            version="qa",
            rules=(
                RedactionRule(entity_type="API_KEY", method="REPLACE", placeholder="TOKEN-AAAAAA"),
            ),
        )
        r = DataRedactor(det, policy)
        out = r.redact_text("key TOKEN-123456 end")
        assert out.residual.entity_count >= 1
        assert "residual_sensitive_information" in out.review_reasons

    def test_fail_on_residual_marks_status(self):
        pattern = re.compile(r"TOKEN-[A-Za-z0-9]{6}")
        rec = RuleRecognizer(
            "tok", "1.0", (Rule("API_KEY", pattern, 0.95, languages=frozenset({ALL_LANGUAGES})),)
        )
        det = PiiDetector(recognizers=(*builtin_safe(), rec))
        policy = RedactionPolicy(
            version="qa",
            fail_on_residual=True,
            rules=(
                RedactionRule(entity_type="API_KEY", method="REPLACE", placeholder="TOKEN-AAAAAA"),
            ),
        )
        r = DataRedactor(det, policy)
        out = r.redact_text("key TOKEN-123456 end")
        assert out.status == "residual_sensitive"

    def test_clean_redaction_has_zero_residual(self):
        out = redactor().redact_text("mail jane@example.com")
        assert out.residual.entity_count == 0
        assert out.status in {"completed", "review_required"}


def builtin_safe():
    from knowledge_security.privacy.pii_detector import builtin_recognizers

    return builtin_recognizers()


class TestReportPrivacy:
    def test_report_metadata_excludes_values(self):
        out = redactor().redact_text(TEXT)
        meta = out.report_metadata()
        dumped = str(meta)
        for leaked in ("jane.doe@example.com", "010-0199", "hunter2xyz"):
            assert leaked not in dumped
        # But hashes identify source/output.
        assert meta["source_sha256"] == sha256(TEXT.encode()).hexdigest()

    def test_result_text_is_transformed_not_original(self):
        out = redactor().redact_text(TEXT)
        assert out.text != TEXT
        assert out.source_sha256 == sha256(TEXT.encode()).hexdigest()
        assert out.output_sha256 == sha256(out.text.encode()).hexdigest()

    def test_utility_metrics_present(self):
        out = redactor().redact_text(TEXT)
        assert 0 < out.utility["length_ratio"] <= 1.5
        assert out.utility["entities_transformed"] >= 3

    def test_invalid_input_rejected(self):
        r = redactor()
        with pytest.raises(ValueError):
            r.redact_text("")
        with pytest.raises(ValueError):
            r.redact_text("   ")

    def test_event_sink_receives_metadata_only(self):
        events = []

        async def sink(event):
            events.append(event)

        import asyncio

        r = DataRedactor(detector(), default_policy(), event_sink=sink)
        asyncio.run(r.redact_text_event(TEXT))
        assert len(events) == 1
        dumped = str(events[0])
        for leaked in ("jane.doe@example.com", "hunter2xyz"):
            assert leaked not in dumped


class TestPseudonymizer:
    KEY = b"k" * 32

    def _p(self, **kw):
        return HmacPseudonymizer(self.KEY, namespace="qa-ns", **kw)

    def test_token_format_and_determinism(self):
        p = self._p()
        t1 = p.tokenize(data_class="restricted_pii", value="jane@example.com")
        t2 = p.tokenize(data_class="restricted_pii", value="jane@example.com")
        assert t1 == t2 and t1.startswith("PXN-") and len(t1) == 36

    def test_different_values_different_tokens(self):
        p = self._p()
        assert p.tokenize(data_class="restricted_pii", value="a@b.co") != p.tokenize(
            data_class="restricted_pii", value="c@d.co"
        )

    def test_namespace_separation(self):
        p1 = HmacPseudonymizer(self.KEY, namespace="ns-one")
        p2 = HmacPseudonymizer(self.KEY, namespace="ns-two")
        assert p1.tokenize(data_class="restricted_pii", value="a@b.co") != p2.tokenize(
            data_class="restricted_pii", value="a@b.co"
        )

    def test_resolve_denied_by_default(self):
        p = self._p()
        token = p.tokenize(data_class="restricted_pii", value="a@b.co")
        with pytest.raises(PermissionError):
            p.resolve(token)

    def test_resolve_with_explicit_allow(self):
        p = self._p(allow=lambda action, token: action == "pseudonym.resolve")
        token = p.tokenize(data_class="restricted_pii", value="a@b.co")
        assert p.resolve(token) == "a@b.co"

    def test_revoke_drops_mapping(self):
        p = self._p(allow=lambda a, t: True)
        token = p.tokenize(data_class="restricted_pii", value="a@b.co")
        assert p.resolve(token) == "a@b.co"
        p.revoke(token)
        assert p.resolve(token) is None

    def test_short_key_rejected(self):
        with pytest.raises(ValueError):
            HmacPseudonymizer(b"short", namespace="ns")

    def test_pseudonymization_is_not_anonymization(self):
        """Tokens are deterministic: equal inputs -> equal tokens, so
        frequency analysis can correlate records. Documented limitation."""
        p = self._p()
        t1 = p.tokenize(data_class="restricted_pii", value="a@b.co")
        t2 = p.tokenize(data_class="restricted_pii", value="a@b.co")
        assert t1 == t2  # deterministic -> linkable across documents
        assert p.fingerprint("restricted_pii", "a@b.co") != t1
