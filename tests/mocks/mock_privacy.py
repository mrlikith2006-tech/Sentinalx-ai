"""Mock privacy assessment — data-classification decision shape.

Produces allow/redact/block decisions with detected-entity counts over
synthetic content only. Never processes real PII. Supports the shared
``MockOutcome`` set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockPrivacyResult(MockResult):
    assessment_id: str = ""
    organization_id: str = ""
    decision: str = "allow"  # allow|redact|block
    data_classification: str = "internal"
    detected_entity_count: int = 0
    entity_types: tuple[str, ...] = ()
    purpose: str = "synthetic-evaluation"
    risk_signals: tuple[str, ...] = ()


class MockPrivacyService(OutcomeMixin):
    service_name = "mock-privacy"

    def assess(
        self,
        *,
        organization_id: str,
        content: str = "synthetic placeholder text",
        purpose: str = "synthetic-evaluation",
        outcome: MockOutcome | str | None = None,
    ) -> MockPrivacyResult:
        resolved = self._resolve(outcome)
        if resolved == MockOutcome.MISSING_DATA:
            return MockPrivacyResult(
                service=self.service_name, outcome=resolved,
                organization_id=organization_id, decision="block",
            )
        # Deterministic classification from content length marker.
        flagged = "synthetic-pii" in content.lower()
        decision = "redact" if flagged else "allow"
        if resolved in {MockOutcome.AUTHORIZATION_DENIED, MockOutcome.REVOKED_PERMISSION}:
            decision = "block"
        elif resolved == MockOutcome.EXPIRED_SESSION:
            decision = "block"
        elif resolved == MockOutcome.UNCERTAIN:
            decision = "redact"
        return MockPrivacyResult(
            service=self.service_name, outcome=resolved,
            assessment_id="privacy-mock-1",
            organization_id=organization_id,
            decision=decision,
            detected_entity_count=2 if flagged else 0,
            entity_types=("synthetic.person.name",) if flagged else (),
            purpose=purpose,
            risk_signals=("synthetic_flag" if flagged else (),),
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
