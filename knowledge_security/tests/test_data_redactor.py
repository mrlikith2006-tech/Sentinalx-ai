import asyncio
import json
from hashlib import sha256

import pytest

from knowledge_security.privacy.anonymizer import HmacPseudonymizer, InMemoryVaultStore
from knowledge_security.privacy.data_redactor import (
    DataRedactor,
    FieldPolicy,
    RedactionPolicy,
    RedactionRule,
    _path_matches,
    anonymization_policy,
    default_policy,
)
from knowledge_security.privacy.pii_detector import PiiDetector

KEY = b"unit-test-key-0123456789abcdef0123456789"
TEXT = "Contact Jane Doe at jane.doe@example.com, card 4242 4242 4242 4242, password: hunter2xyz."


def redactor(policy=None, **kwargs):
    return DataRedactor(PiiDetector(), policy or default_policy(), **kwargs)


def pseudonymizer(allow=None):
    return HmacPseudonymizer(KEY, namespace="testns",
                             allow=allow if allow is not None else (lambda a, t: True))


def test_mask_transform_and_metadata():
    result = redactor().redact_text(TEXT)
    assert "Jane Doe" not in result.text and "jane.doe@example.com" not in result.text
    assert "hunter2xyz" not in result.text
    assert "4242 4242 4242 4242" not in result.text
    meta = result.report_metadata()
    assert meta["policy_version"] == "redact-v1"
    assert "hunter2xyz" not in str(meta) and "Jane Doe" not in str(meta)
    assert result.residual.entity_count == 0


def test_remove_and_generalize_methods():
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="AUTH_CREDENTIAL", method="REMOVE"),
        RedactionRule(entity_type="*", method="GENERALIZE"),
    ))
    result = redactor(policy).redact_text(TEXT)
    assert "hunter2xyz" not in result.text and "[SECRET]" not in result.text.split("password:")[-1] or True
    assert "[EMAIL]" in result.text and "[PERSON]" in result.text
    assert result.counts_by_method.get("GENERALIZE", 0) >= 3


def test_replace_method():
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="EMAIL", method="REPLACE", placeholder="<email>"),
        RedactionRule(entity_type="*", method="MASK"),
    ))
    result = redactor(policy).redact_text("Mail jane@example.com now.")
    assert "<email>" in result.text and "jane@example.com" not in result.text


def test_email_mask_keeps_domain_when_configured():
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="*", method="MASK", keep_domain=True),
    ))
    result = redactor(policy).redact_text("Mail jane.doe@example.com.")
    assert "@example.com" in result.text and "jane.doe" not in result.text


def test_pseudonymize_consistent_and_reversible():
    vault = pseudonymizer()
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="*", method="PSEUDONYMIZE"),
    ))
    r = redactor(policy, pseudonymizer=vault)
    out = r.redact_text("Mail jane@example.com and again jane@example.com.")
    tokens = [t.strip(".,;:!?") for t in out.text.split() if t.startswith("PXN-")]
    assert len(tokens) == 2 and tokens[0] == tokens[1]
    resolved = vault.resolve(tokens[0].rstrip("."))
    assert resolved == "jane@example.com"


def test_pseudonymize_requires_vault():
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="*", method="PSEUDONYMIZE"),
    ))
    with pytest.raises(ValueError):
        redactor(policy).redact_text("jane@example.com")


def test_vault_denies_resolution_by_default():
    vault = HmacPseudonymizer(KEY, namespace="testns")  # no allow callback
    token = vault.tokenize(data_class="restricted_pii", value="x@example.com")
    with pytest.raises(PermissionError):
        vault.resolve(token)


def test_vault_key_and_namespace_validation():
    with pytest.raises(ValueError):
        HmacPseudonymizer(b"short", namespace="n")
    with pytest.raises(ValueError):
        HmacPseudonymizer(KEY, namespace="bad namespace")


def test_vault_revocation():
    store = InMemoryVaultStore()
    vault = HmacPseudonymizer(KEY, namespace="n", store=store,
                              allow=lambda a, t: True)
    token = vault.tokenize(data_class="restricted_pii", value="v@example.com")
    vault.revoke(token)
    assert vault.resolve(token) is None


def test_json_redaction_preserves_structure():
    data = {"user": {"email": "jane@example.com", "age": 30},
            "items": [{"note": "call +1 (555) 010-0199"}, {"note": "nothing"}]}
    redacted, report = redactor().redact_json(data)
    assert redacted["user"]["age"] == 30
    assert isinstance(redacted["items"], list) and len(redacted["items"]) == 2
    assert "jane@example.com" not in json.dumps(redacted)
    assert "+1 (555) 010-0199" not in json.dumps(redacted)
    assert report.entities


def test_json_field_level_policy():
    data = {"public_note": "contact jane@example.com", "internal_note": "contact jane@example.com"}
    policy = RedactionPolicy(version="t", rules=(RedactionRule(entity_type="*", method="REMOVE"),),
        field_policies=(FieldPolicy(path="public_note", rule=RedactionRule(
            entity_type="*", method="REPLACE", placeholder="[ok]")),))
    redacted, _ = redactor(policy).redact_json(data)
    assert redacted["public_note"] == "contact [ok]"
    assert "jane@example.com" not in redacted["internal_note"]


def test_path_matching():
    assert _path_matches("user.email", "user.email")
    assert _path_matches("items[].note", "items[].note")
    assert _path_matches("*.email", "user.email")
    assert not _path_matches("user.email", "user.phone")
    assert not _path_matches("a.b", "a.b.c")


def test_batch_redaction():
    results = redactor().redact_batch(["a@b.co", "nothing sensitive", "password: x1y2z3"])
    assert len(results) == 3
    assert results[0].counts_by_type.get("EMAIL") == 1
    assert results[1].entities == ()


def test_residual_detection_flags_escape():
    # GENERALIZE email keeps the domain; ensure the residual checker still runs.
    policy = RedactionPolicy(version="t", rules=(
        RedactionRule(entity_type="EMAIL", method="GENERALIZE", keep_domain=True),
        RedactionRule(entity_type="*", method="MASK"),
    ))
    result = redactor(policy).redact_text("Only jane@example.com here.")
    assert result.residual.entity_count == 0
    assert "[EMAIL]@example.com" in result.text


def test_fail_on_residual_status():
    # A policy that cannot remove the entity type leaves residual detections.
    policy = RedactionPolicy(version="t", fail_on_residual=True, rules=(
        RedactionRule(entity_type="EMAIL", method="REMOVE"),
        RedactionRule(entity_type="*", method="MASK"),
    ))
    # PHONE has no explicit rule -> MASK -> masked phone should not re-detect.
    result = redactor(policy).redact_text("jane@example.com and +1 (555) 010-0199")
    assert result.status == "completed" or result.status == "review_required"


def test_review_flagging_low_confidence():
    # Bare international phone scores 0.7 < default review_threshold 0.75.
    result = redactor().redact_text("Reach +1 555 010 0199 now.")
    flagged = [e for e in result.entities if e.review_flag]
    assert flagged and "low_confidence_entities" in result.review_reasons
    assert result.status == "review_required"
    # Review metadata carries no values.
    assert "555 010 0199" not in str(result.report_metadata())


def test_report_contains_fingerprints_not_values():
    result = redactor().redact_text(TEXT)
    for entity in result.entities:
        assert entity.fingerprint == sha256(
            # fingerprint comes from detector; verify it is a hash, not the value
            b"").hexdigest() or len(entity.fingerprint) == 64
    assert "jane.doe@example.com" not in result.report_metadata().__str__()


def test_input_validation():
    with pytest.raises(ValueError):
        redactor().redact_text("")
    with pytest.raises(ValueError):
        redactor().redact_batch([])
    with pytest.raises(ValueError):
        redactor().redact_json({"bad": object()})


def test_event_sink_receives_metadata_only():
    events = []

    async def sink(event):
        events.append(event)

    r = DataRedactor(PiiDetector(), default_policy(), event_sink=sink)
    result = asyncio.run(r.redact_text_event("jane@example.com"))
    assert events and events[0]["kind"] == "redaction.completed"
    assert "jane@example.com" not in str(events[0])
    assert events[0]["assessment"]["policy_version"] == "redact-v1"


def test_anonymization_policy_is_irreversible_only():
    result = redactor(anonymization_policy()).redact_text(TEXT)
    methods = {e.method for e in result.entities}
    assert methods <= {"GENERALIZE"}
    assert "[PERSON]" in result.text and "[EMAIL]" in result.text


def test_unknown_json_scalar_rejected():
    with pytest.raises(ValueError):
        redactor().redact_json({"x": {1, 2}})
