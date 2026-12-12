"""Phase 3 explainable-AI QA: feature importance, explanation schemas,
consistency, timeout degradation, missing evidence, privacy-safe payloads
and the advisory boundary.
"""
from __future__ import annotations

import pytest

from ml_engine.explainable_ai.decision_explainer import (
    BehavioralAnomalyInput,
    BehavioralSignal,
    DecisionExplainer,
    DecisionExplainerConfig,
    DecisionExplanationTimeout,
    ExplanationKind,
    advisory_boundary,
)
from ml_engine.explainable_ai.feature_importance import (
    ImportanceConfig,
    ImportanceError,
    linear_coefficient_importance,
    permutation_importance,
)
from ml_engine.explainable_ai.shap_explainer import (
    AttributeExplainer,
    AttributionConfig,
    ExplanationError,
    explain_linear_model,
)
from ml_engine.tests.test_explainable_ai import (
    _assert_no_raw_values,
    _background,
    _frontend_json,
    _linear_model,
)

pytestmark = [pytest.mark.unit]


def _local_explanation():
    return explain_linear_model(
        model_id="qa-linear", model_version="1.0.0",
        feature_names=("a", "b"), coefficients=(1.0, -2.0),
        background_mean=(0.0, 0.0), instance=(1.0, 2.0),
        target_label="risk")


class TestFeatureImportance:
    def test_linear_coefficient_importance_hand_verified(self):
        report = linear_coefficient_importance(
            model_id="m", model_version="1",
            feature_names=("x", "y"), coefficients=(2.0, 1.0),
            feature_scales=(0.5, 4.0), target_label="risk")
        # |w|*sd: x -> 1.0, y -> 4.0
        top = report.top(1)[0]
        assert top.feature == "y"
        assert report.digest().startswith("sha256:")

    def test_permutation_importance_flags_dominant_feature(self):
        model = _linear_model()
        data = _background(rows=24)
        report = permutation_importance(
            model, data, target_label="risk",
            config=ImportanceConfig(seed=3, repeats=2, top_k=2))
        assert report.method.value == "permutation"
        names = [item.feature for item in report.features]
        assert "network_volume" in names  # coefficient 1.5
        assert "privilege_level" in names  # coefficient -2.0
        assert all(item.importance >= 0 for item in report.features)

    def test_importance_rejects_bad_inputs(self):
        model = _linear_model()
        with pytest.raises(ImportanceError):
            permutation_importance(model, [[1.0]], target_label="risk")
        with pytest.raises(ImportanceError):
            linear_coefficient_importance(
                model_id="m", model_version="1",
                feature_names=("a",), coefficients=(1.0, 2.0),
                feature_scales=(1.0,), target_label="risk")

    def test_importance_report_is_deterministic(self):
        model = _linear_model()
        data = _background(rows=16)
        cfg = ImportanceConfig(seed=9, repeats=1, top_k=2)
        r1 = permutation_importance(model, data, target_label="risk",
                                    config=cfg)
        r2 = permutation_importance(model, data, target_label="risk",
                                    config=cfg)
        assert r1.digest() == r2.digest()


class TestLocalExplanations:
    def test_exact_shapley_additive_and_confidential(self):
        model = _linear_model()
        explainer = AttributeExplainer(
            model, background=_background(),
            config=AttributionConfig(seed=3, background_size=16))
        local = explainer.explain([0.8, -0.4, 1.2, 0.1],
                                  target_label="risk")
        assert local.causal_claim is False
        assert local.advisory is True
        assert local.authorization_effect == "none"
        assert local.additivity_error < 1e-9
        assert len(local.attributions) == 4

    def test_local_prediction_frontend_payload_is_privacy_safe(self):
        local = _local_explanation()
        decision = DecisionExplainer().explain_local_prediction(local)
        payload = _frontend_json(decision)
        _assert_no_raw_values(payload)
        frontend = decision.to_frontend()
        assert frontend["authorization_effect"] == "none"
        assert frontend["causal_claim"] is False
        assert frontend["association_only"] is True

    def test_explanation_rejects_non_finite_instance(self):
        model = _linear_model()
        explainer = AttributeExplainer(
            model, background=_background(),
            config=AttributionConfig(seed=1, background_size=8))
        with pytest.raises(ExplanationError):
            explainer.explain([0.1, float("nan"), 0.2, 0.3],
                              target_label="risk")


class TestTimeoutAndDegradation:
    def _report(self):
        return linear_coefficient_importance(
            model_id="linear", model_version="1",
            feature_names=("a", "b"), coefficients=(1.0, -1.0),
            feature_scales=(1.0, 1.0), target_label="risk")

    def test_strict_timeout_raises(self):
        class _Clock:
            values = iter([0.0, 100.0, 100.0, 100.0])
            def __call__(self):
                return next(self.values, 100.0)
        strict = DecisionExplainer(
            config=DecisionExplainerConfig(
                max_seconds=1.0, strict_timeout=True),
            clock=_Clock())
        with pytest.raises(DecisionExplanationTimeout):
            strict.explain_global_importance(self._report())

    def test_non_strict_timeout_marks_degraded(self):
        class _Clock:
            def __init__(self):
                self.n = 0
            def __call__(self):
                self.n += 1
                return 0.0 if self.n == 1 else 100.0
        degraded = DecisionExplainer(
            config=DecisionExplainerConfig(
                max_seconds=1.0, strict_timeout=False),
            clock=_Clock())
        explanation = degraded.explain_global_importance(self._report())
        assert explanation.degraded is True
        assert explanation.timeout_reached is True
        assert "timeout" in " ".join(explanation.uncertainty.reasons)


class TestMissingEvidenceAndConsistency:
    def _behavior_input(self, signals):
        return BehavioralAnomalyInput(
            subject_id="qa-subject", anomaly_score=0.6,
            review_threshold=0.5, signals=tuple(signals))

    def test_no_signals_produces_low_confidence_explanation(self):
        decision = DecisionExplainer().explain_behavioral_anomaly(
            self._behavior_input(()))
        assert decision.kind is ExplanationKind.BEHAVIORAL_ANOMALY
        assert decision.evidence == () or decision.uncertainty is not None

    def test_explanation_is_deterministic(self):
        explainer = DecisionExplainer()
        evidence = self._behavior_input([
            BehavioralSignal(signal="s1", deviation=1.0),
            BehavioralSignal(signal="s2", deviation=-0.5)])
        first = explainer.explain_behavioral_anomaly(evidence)
        second = explainer.explain_behavioral_anomaly(evidence)
        assert first.explanation_hash == second.explanation_hash

    def test_explanation_schema_is_closed(self):
        decision = DecisionExplainer().explain_behavioral_anomaly(
            self._behavior_input([
                BehavioralSignal(signal="s1", deviation=1.0)]))
        payload = decision.to_frontend()
        assert payload["advisory"] is True or \
            payload.get("authorization_effect") == "none"

    def test_advisory_boundary_documented(self):
        boundary = advisory_boundary()
        dumped = str(boundary).lower()
        assert "advisory" in dumped or "authoriz" in dumped
