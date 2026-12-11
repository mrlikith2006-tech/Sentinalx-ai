"""Mock explainable-AI service — feature-attribution explanations.

Produces synthetic attribution records with faithfulness/stability scores.
Explanations describe fixture attributions only — no causal or
production-model claims. Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockExplanationResult(MockResult):
    explanation_id: str = ""
    prediction_ref: str = ""
    method: str = "shapley"
    attributions: tuple[dict, ...] = ()
    faithfulness_score: float = 0.0
    stability_score: float = 0.0
    limitations: tuple[str, ...] = ("synthetic fixture — no causal claim",)


class MockXaiService(OutcomeMixin):
    service_name = "mock-xai"

    def explain(
        self,
        *,
        prediction_ref: str,
        method: str = "shapley",
        outcome: MockOutcome | str | None = None,
    ) -> MockExplanationResult:
        resolved = self._resolve(outcome)
        if resolved == MockOutcome.MISSING_DATA:
            return MockExplanationResult(
                service=self.service_name, outcome=resolved,
                prediction_ref=prediction_ref, method=method,
            )
        if resolved == MockOutcome.UNCERTAIN:
            return MockExplanationResult(
                service=self.service_name, outcome=resolved,
                explanation_id=f"xai-{prediction_ref[-8:]}",
                prediction_ref=prediction_ref, method=method,
                attributions=(),
                faithfulness_score=0.3, stability_score=0.3,
            )
        seed = sum(ord(c) for c in prediction_ref + method)
        return MockExplanationResult(
            service=self.service_name, outcome=resolved,
            explanation_id=f"xai-{prediction_ref[-8:]}",
            prediction_ref=prediction_ref, method=method,
            attributions=(
                {"feature": "synthetic_feature_a", "value": round((seed % 50) / 100.0, 2)},
                {"feature": "synthetic_feature_b", "value": round(-((seed * 3) % 40) / 100.0, 2)},
            ),
            faithfulness_score=0.7, stability_score=0.66,
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
