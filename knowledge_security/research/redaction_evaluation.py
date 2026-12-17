"""Synthetic redaction/anonymization evaluation.

All records are fictional or reserved-format (example.* domains, 555-01xx
phones, Stripe-style test cards, canonical fake IBAN, documentation example
keys). No real personal data. See datasets/redaction_synthetic/LICENSE.txt.

Metrics per policy:
- verbatim_leak_rate: fraction of cases where any gold sensitive substring
  still appears verbatim in the transformed output (strongest residual check).
- residual_detection_rate: fraction of cases where re-running the detector on
  the output finds >=1 entity (catches partially-masked survivors).
- utility_length_ratio: mean output/input length.
- review_rate: fraction of cases flagged requires_review.
- latency p50/p95 over repetitions.
"""
import json
import platform
import statistics
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from knowledge_security.privacy.anonymizer import HmacPseudonymizer
from knowledge_security.privacy.data_redactor import (
    DataRedactor,
    RedactionPolicy,
    RedactionRule,
    anonymization_policy,
    default_policy,
)
from knowledge_security.privacy.pii_detector import PiiDetector


@dataclass(frozen=True)
class Record:
    name: str
    text: str
    sensitive: tuple[str, ...]  # verbatim substrings that must not survive
    kind: str = "text"  # "text" | "json"
    json_data: object = None


def records() -> tuple[Record, ...]:
    return (
        Record("email", "Reach ops-team@mail.example.org for the fixture.", ("ops-team@mail.example.org",)),
        Record("phone", "Call +1 (555) 010-0142 during business hours.", ("+1 (555) 010-0142",)),
        Record("name", "Dr. Ada Lovelace reviewed the draft.", ("Ada Lovelace",)),
        Record("contact_label", "Prepared by: Marcus Example for the board.", ("Marcus Example",)),
        Record("address", "Ship to address: 12 Example Lane, Springfield, XY 12345.",
               ("12 Example Lane, Springfield, XY 12345",)),
        Record("passport", "Passport ZX123456 was verified at intake.", ("ZX123456",)),
        Record("ssn", "The form lists SSN 123-45-6789 for the fictional applicant.", ("123-45-6789",)),
        Record("iban", "Remit to GB29NWBK60161331926819 please.", ("GB29NWBK60161331926819",)),
        Record("account", "Account number: 123456789012 for the test ledger.", ("123456789012",)),
        Record("card", "Card 4242 4242 4242 4242 was tokenized.", ("4242 4242 4242 4242",)),
        Record("password", "The fixture config has password: hunter2xyz inside.", ("hunter2xyz",)),
        Record("bearer", "Authorization: Bearer zx9fT2mQ7vB4nP8sR3tY6uI0oP", ("zx9fT2mQ7vB4nP8sR3tY6uI0oP",)),
        Record("pem", "-----BEGIN TEST PRIVATE KEY-----", ("-----BEGIN TEST PRIVATE KEY-----",)),
        Record("sk_key", "Use sk_synthetic_placeholder_0000000 for sandbox calls.",
               ("sk_synthetic_placeholder_0000000",)),
        Record("aws_example", "Docs use AKIAIOSFODNN7EXAMPLE as placeholder.", ("AKIAIOSFODNN7EXAMPLE",)),
        Record("assigned_key", "api_key = \"fx_live_9K2mQ7vB4nP8sR3t\"", ("fx_live_9K2mQ7vB4nP8sR3t",)),
        Record("doc_ref", "See doc ref: SX-2026-0042 for the fixture.", ("SX-2026-0042",)),
        Record("mixed", "Contact Mira Chen, mira.chen@example.com, +1 (555) 010-0166, card 4242 4242 4242 4242.",
               ("Mira Chen", "mira.chen@example.com", "+1 (555) 010-0166", "4242 4242 4242 4242")),
        Record("credentials_mix", "password: s3cr3t-fixture and api_key=\"k9X2mQ7vB4nP8sR3t\"",
               ("s3cr3t-fixture", "k9X2mQ7vB4nP8sR3t")),
        Record("clean", "The quarterly report was published on Tuesday.", ()),
        Record("benign_numbers", "Order 12345 shipped. Version 2.0.1. UUID 123e4567-e89b-12d3-a456-426614174000.", ()),
        Record("json_record", "", (), kind="json", json_data={
            "user": {"full_name": "Contact Jane Doe", "email": "jane.doe@example.com", "age": 34},
            "payment": {"card": "4242 4242 4242 4242", "note": "tokenized"},
            "meta": {"internal_ref": "Doc ref: SX-2026-0099"},
        }),
    )


def evaluate_policy(name: str, make_redactor) -> dict:
    detector = PiiDetector()
    redactor = make_redactor()
    leaks = residuals = reviews = 0
    length_ratios = []
    transformed = 0
    durations = []
    for record in records():
        for _ in range(5):
            start = perf_counter()
            if record.kind == "json":
                _, result = redactor.redact_json(record.json_data)
                output_text = result.text
            else:
                result = redactor.redact_text(record.text)
                output_text = result.text
            durations.append((perf_counter() - start) * 1000)
        if record.kind == "json":
            output_text = result.text
            sensitive = ["Jane Doe", "jane.doe@example.com", "4242 4242 4242 4242", "SX-2026-0099"]
            leaks += any(s in output_text for s in sensitive)
            length_ratios.append(len(output_text) / max(len(json.dumps(record.json_data, sort_keys=True)), 1))
        else:
            leaks += any(s in result.text for s in record.sensitive)
            length_ratios.append(result.utility.get("length_ratio", 1.0))
        residuals += result.residual.entity_count > 0
        reviews += result.requires_review
        transformed += len(result.entities)
    ordered = sorted(durations)
    return {
        "policy": name,
        "cases": len(records()),
        "verbatim_leak_rate": leaks / len(records()),
        "residual_detection_rate": residuals / len(records()),
        "review_rate": reviews / len(records()),
        "entities_transformed": transformed,
        "mean_length_ratio": statistics.mean(length_ratios),
        "latency_ms_p50": statistics.median(durations),
        "latency_ms_p95": ordered[(95 * len(ordered) + 99) // 100 - 1],
    }


def evaluate() -> dict:
    vault = HmacPseudonymizer(b"eval-key-0123456789abcdef0123456789", namespace="eval",
                              allow=lambda a, t: True)
    pseudonym_policy = RedactionPolicy(version="pseudonymize-v1", rules=(
        RedactionRule(entity_type="*", method="PSEUDONYMIZE"),
    ))
    remove_policy = RedactionPolicy(version="remove-v1", rules=(
        RedactionRule(entity_type="*", method="REMOVE"),
    ))
    policies = [
        ("mask_default", lambda: DataRedactor(PiiDetector(), default_policy())),
        ("generalize_anonymize", lambda: DataRedactor(PiiDetector(), anonymization_policy())),
        ("pseudonymize", lambda: DataRedactor(PiiDetector(), pseudonym_policy, pseudonymizer=vault)),
        ("remove_all", lambda: DataRedactor(PiiDetector(), remove_policy)),
    ]
    results = [evaluate_policy(name, make) for name, make in policies]
    artifact = {
        "synthetic_only": True,
        "license_id": "LicenseRef-SentinelAI-Redaction-Fixtures-1.0",
        "python": platform.python_version(), "platform": platform.platform(),
        "detector_version": PiiDetector().model_version,
        "policies": results,
        "notes": [
            "verbatim_leak_rate measures exact sensitive substrings surviving; residual_detection_rate re-runs the detector on outputs.",
            "GENERALIZE/MASK may retain email domains by policy choice; PSEUDONYMIZE is reversible via the vault and is not anonymization.",
            "Utility is approximated by length ratio; semantic adequacy was not human-rated.",
        ],
    }
    path = Path(__file__).parent / "results" / "redaction_synthetic_v1.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    evaluate()
