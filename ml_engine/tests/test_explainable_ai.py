"""Tests for the advisory explainable-AI framework.

These tests exercise attribution mechanics, decision-level composition,
confidentiality boundaries, caching, timeout behaviour, version tracking and
the frontend contract. They use synthetic inputs only. They do not claim
production explanation quality and they never assert a causal interpretation.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from ml_engine.explainable_ai.decision_explainer import (
    AssessmentExplanation,
    BehavioralAnomalyInput,
    BehavioralSignal,
    ConfidenceTier,
    DecisionExplainer,
    DecisionExplainerConfig,
    DecisionExplanation,
    DecisionExplanationCache,
    DecisionExplanationTimeout,
    DetectorContributionInput,
    DetectorExplanationInput,
    ExplanationKind,
    GraphContributorInput,
    GraphNeighborInput,
    GraphNodeExplanationInput,
    UncertaintySummary,
    advisory_boundary,
    explanation_method_guidance,
)
from ml_engine.explainable_ai.experiment import (
    ExperimentConfig,
    run_experiment,
)
from ml_engine.explainable_ai.feature_importance import (
    ImportanceConfig,
    linear_coefficient_importance,
    mean_abs_shap_importance,
    permutation_importance,
)
from ml_engine.explainable_ai.shap_explainer import (
    AttributeExplainer,
    AttributionConfig,
    CallableScalarModel,
    explain_linear_model,
)


def _linear_model(*, noise: float = 0.0) -> CallableScalarModel:
    coefficients = np.array([1.5, -2.0, 0.5, 0.0])

    def score(matrix: np.ndarray) -> np.ndarray:
        values = matrix @ coefficients
        if noise:
            values = values + noise * np.sin(matrix[:, 0] * 3.0)
        return 1.0 / (1.0 + np.exp(-values))

    return CallableScalarModel(
        model_id="synthetic-linear",
        model_version="1.0.0",
        feature_names=("network_volume", "privilege_level", "session_age", "noise"),
        score_fn=score,
    )


def _background(seed: int = 11, rows: int = 32) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0.0, 1.0, (rows, 4))


def _frontend_json(explanation: DecisionExplanation) -> str:
    return json.dumps(explanation.to_frontend(), sort_keys=True)


def _assert_no_raw_values(payload: str) -> None:
    for forbidden in (
        '"raw_value"',
        '"feature_value"',
        '"raw_input"',
        '"password"',
        '"credential"',
        '"token"',
        '"prompt"',
    ):
        assert forbidden not in payload


# ---------------------------------------------------------------------------
# Attribution and local explanations
# ---------------------------------------------------------------------------


def test_exact_shapley_local_explanation_is_additive_and_hash_bound():
    model = _linear_model()
    background = _background()
    explainer = AttributeExplainer(
        model,
        background=background,
        config=AttributionConfig(seed=3, background_size=16),
    )
    local = explainer.explain(
        [0.8, -0.4, 1.2, 0.1], target_label="risk"
    )
    assert local.method.value == "exact_shapley"
    assert local.causal_claim is False
    assert local.advisory is True
    assert local.authorization_effect == "none"
    assert local.additivity_error < 1e-9
    assert local.explanation_hash == local.digest()
    assert len(local.attributions) == 4
    assert sum(item.abs_contribution for item in local.attributions) > 0.0


def test_local_decision_explanation_is_frontend_ready_and_confidential():
    model = _linear_model()
    explainer = AttributeExplainer(
        model,
        background=_background(),
        config=AttributionConfig(seed=5, background_size=16),
    )
    local = explainer.explain([0.8, -0.4, 1.2, 0.1], target_label="risk")
    decision = DecisionExplainer().explain_local_prediction(local)
    assert decision.kind is ExplanationKind.LOCAL_PREDICTION
    assert decision.model_id == "synthetic-linear"
    assert decision.evidence
    assert decision.top(1)[0].rank == 1
    assert decision.uncertainty.confidence > 0.0
    assert decision.uncertainty.coverage > 0.0
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)
    frontend = decision.to_frontend()
    assert frontend["authorization_effect"] == "none"
    assert frontend["causal_claim"] is False
    assert frontend["association_only"] is True
    assert frontend["charts"]
    assert frontend["versions"]["schema_version"] == decision.schema_version


def test_linear_model_helper_produces_exact_local_explanation():
    local = explain_linear_model(
        model_id="linear",
        model_version="1",
        feature_names=("a", "b"),
        coefficients=(1.0, -2.0),
        background_mean=(0.0, 0.0),
        instance=(1.0, 2.0),
        target_label="risk",
    )
    assert local.method.value == "linear_additive"
    assert local.additivity_error < 1e-12
    decision = DecisionExplainer().explain_local_prediction(local)
    assert decision.score is not None
    assert decision.score_direction in {"increases", "decreases", "neutral"}


# ---------------------------------------------------------------------------
# Global explanations
# ---------------------------------------------------------------------------


def test_global_importance_and_decision_explanation():
    model = _linear_model()
    data = _background(seed=7, rows=48)
    config = ImportanceConfig(
        repeats=4,
        seed=2,
        top_k=2,
        fidelity_samples=16,
        random_subsets=8,
    )
    report = permutation_importance(
        model, data, target_label="risk", config=config
    )
    assert report.causal_claim is False
    assert report.stability.available
    assert report.fidelity.available
    assert report.report_hash == report.digest()
    decision = DecisionExplainer().explain_global_importance(report)
    assert decision.kind is ExplanationKind.GLOBAL_MODEL
    assert decision.evidence
    assert decision.evidence[0].rank == 1
    assert decision.uncertainty.confidence > 0.0
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)


def test_linear_coefficient_importance_is_exact_and_advisory():
    report = linear_coefficient_importance(
        model_id="linear",
        model_version="1",
        feature_names=("a", "b", "c"),
        coefficients=(1.0, -3.0, 0.0),
        feature_scales=(2.0, 1.0, 4.0),
        target_label="risk",
        config=ImportanceConfig(top_k=2),
    )
    assert report.method.value == "linear_coefficient"
    assert report.stability.mean_pairwise_spearman == 1.0
    decision = DecisionExplainer().explain_global_importance(report)
    assert decision.evidence[0].label == "b"
    assert decision.causal_claim is False


# ---------------------------------------------------------------------------
# Integrated gradients
# ---------------------------------------------------------------------------


def test_integrated_gradients_report_completeness_and_decision():
    coefficients = np.array([1.0, -2.0, 0.5])

    def score_fn(matrix: np.ndarray) -> np.ndarray:
        return matrix @ coefficients

    def gradient_fn(matrix: np.ndarray) -> np.ndarray:
        return np.tile(coefficients, (matrix.shape[0], 1))

    decision = DecisionExplainer().explain_integrated_gradients(
        model_id="differentiable-linear",
        model_version="1",
        feature_names=("a", "b", "c"),
        score_fn=score_fn,
        gradient_fn=gradient_fn,
        instance=(1.0, 2.0, -1.0),
        baseline=(0.0, 0.0, 0.0),
        target_label="risk",
        steps=32,
        background=np.zeros((4, 3)),
    )
    assert decision.kind is ExplanationKind.LOCAL_PREDICTION
    assert decision.provenance["attribution_method"] == "integrated_gradients"
    assert decision.uncertainty.confidence > 0.5
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)


# ---------------------------------------------------------------------------
# Detector contributions
# ---------------------------------------------------------------------------


def test_detector_explanation_includes_unavailable_detector():
    evidence = DetectorExplanationInput(
        subject_id="assessment-1",
        overall_risk=0.72,
        overall_confidence=0.66,
        coverage=0.67,
        label="SUSPICIOUS",
        evidence_sufficient=True,
        contributions=(
            DetectorContributionInput(
                detector_id="transformer",
                kind="transformer",
                status="ok",
                risk=0.81,
                confidence=0.72,
                configured_weight=0.5,
                effective_weight=0.5,
                normalized_share=0.56,
                contribution=0.405,
            ),
            DetectorContributionInput(
                detector_id="rules",
                kind="rule_based",
                status="ok",
                risk=0.60,
                confidence=0.90,
                configured_weight=0.3,
                effective_weight=0.3,
                normalized_share=0.33,
                contribution=0.18,
            ),
            DetectorContributionInput(
                detector_id="graph",
                kind="statistical_anomaly",
                status="timeout",
                configured_weight=0.2,
                effective_weight=0.0,
                reasons=("deadline_exceeded",),
            ),
        ),
    )
    decision = DecisionExplainer().explain_detector_contributions(evidence)
    assert decision.kind is ExplanationKind.DETECTOR_CONTRIBUTIONS
    assert decision.evidence[0].label == "transformer"
    unavailable = [item for item in decision.evidence if not item.available]
    assert len(unavailable) == 1
    assert unavailable[0].label == "graph"
    assert decision.summary.review_recommended is True
    assert "unavailable_detector" in decision.uncertainty.reasons
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)
    assert "deadline_exceeded" not in payload or "reason_withheld" in payload


def test_detector_input_from_hybrid_shaped_object_ignores_free_form_evidence():
    contribution = SimpleNamespace(
        detector_id="transformer",
        kind="transformer",
        status="ok",
        configured_weight=0.5,
        effective_weight=0.5,
        normalized_share=1.0,
        risk=0.8,
        confidence=0.7,
        contribution=0.4,
        label="SUSPICIOUS",
        reasons=("high_semantic_risk",),
        latency_ms=12.0,
    )
    assessment = SimpleNamespace(
        assessment_id="assessment-2",
        config_version="1.0.0",
        risk_score=0.8,
        confidence=0.7,
        coverage=1.0,
        label="SUSPICIOUS",
        evidence_sufficient=True,
        contributions=(contribution,),
        uncertainty=SimpleNamespace(score=0.2),
        disagreement=SimpleNamespace(weighted_std=0.1),
    )
    parsed = DetectorExplanationInput.from_hybrid_assessment(assessment)
    assert parsed.subject_id == "assessment-2"
    assert parsed.contributions[0].detector_id == "transformer"
    assert parsed.uncertainty_score == 0.2


# ---------------------------------------------------------------------------
# Behavioural explanations
# ---------------------------------------------------------------------------


def test_behavioral_anomaly_explanation_is_advisory_and_redacts_secrets():
    evidence = BehavioralAnomalyInput(
        subject_id="user-7",
        anomaly_score=0.84,
        review_threshold=0.5,
        window_size=20,
        sequence_length=200,
        signals=(
            BehavioralSignal(
                signal="session_duration",
                deviation=3.2,
                weight=1.0,
                description="Session duration is far above the baseline.",
            ),
            BehavioralSignal(
                signal="access_scope",
                deviation=-1.4,
                weight=0.8,
                description="password=should-not-leak",
            ),
        ),
    )
    decision = DecisionExplainer().explain_behavioral_anomaly(evidence)
    assert decision.kind is ExplanationKind.BEHAVIORAL_ANOMALY
    assert decision.evidence[0].label == "session_duration"
    assert decision.summary.review_recommended is True
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)
    assert "should-not-leak" not in payload


# ---------------------------------------------------------------------------
# Graph explanations
# ---------------------------------------------------------------------------


def _graph_node_input() -> GraphNodeExplanationInput:
    return GraphNodeExplanationInput(
        organization_id="org-1",
        snapshot_id="snapshot-1",
        node_id="user:alice",
        node_type="user",
        risk_score=0.81,
        risk_label="HIGH_RISK",
        confidence=0.74,
        uncertainty=0.22,
        uncertainty_tier="low",
        anomaly_score=0.66,
        contributors=(
            GraphContributorInput(
                kind="model_feature",
                name="privilege_level",
                contribution=0.42,
                direction="increases",
                description="Privilege level is high relative to peers.",
            ),
            GraphContributorInput(
                kind="structural",
                name="degree",
                contribution=-0.11,
                direction="decreases",
                description="Degree is below the peer median.",
            ),
        ),
        neighbor_influence=(
            GraphNeighborInput(
                node_id="service:db",
                delta=0.18,
                description="Removing this neighbour lowers the risk score.",
            ),
        ),
        explanation="Advisory synthetic graph assessment.",
    )


def test_graph_node_explanation_has_no_raw_contributor_values():
    decision = DecisionExplainer().explain_graph_node(_graph_node_input())
    assert decision.kind is ExplanationKind.GRAPH_NODE_RISK
    assert decision.evidence[0].label == "privilege_level"
    assert decision.summary.review_recommended is True
    payload = _frontend_json(decision)
    _assert_no_raw_values(payload)
    assert "privilege_level" in payload
    assert "raw_value" not in payload
    assert any(chart["chart"] == "graph_evidence" for chart in decision.to_frontend()["charts"])


def test_graph_node_from_report_shaped_object():
    node = SimpleNamespace(
        node_id="user:alice",
        node_type="user",
        risk_score=0.81,
        risk_label="HIGH_RISK",
        confidence=0.74,
        uncertainty=0.22,
        uncertainty_tier="low",
        anomaly_score=0.66,
        contributors=(
            SimpleNamespace(
                kind="model_feature",
                name="privilege_level",
                value=99.0,
                contribution=0.42,
                direction="increases",
                description="High privilege.",
            ),
        ),
        neighbor_influence=(),
        explanation="Advisory.",
    )
    report = SimpleNamespace(
        organization_id="org-1",
        snapshot_id="snapshot-1",
        nodes=(node,),
        relationships=(),
        model={"model_id": "graph-gcn", "model_version": "1.0.0"},
        schema_version="1.0.0",
    )
    decision = DecisionExplainer().explain_graph_node(report, node_id="user:alice")
    assert decision.model_id == "graph-gcn"
    assert decision.evidence[0].label == "privilege_level"
    frontend = decision.to_frontend()
    assert all("value" not in row for row in frontend["evidence"])


def test_graph_relationship_explanation_from_report_shaped_object():
    relationship = SimpleNamespace(
        edge_id="edge-1",
        edge_type="ACCESSES",
        source_id="user:alice",
        target_id="service:db",
        risk_score=0.77,
        risk_label="HIGH_RISK",
        confidence=0.7,
        source_risk=0.81,
        target_risk=0.55,
        contributors=(
            SimpleNamespace(
                kind="relationship",
                name="sensitive_target",
                value=1.0,
                contribution=0.33,
                direction="increases",
                description="Target is a sensitive resource.",
            ),
        ),
        explanation="Advisory relationship.",
    )
    report = SimpleNamespace(
        organization_id="org-1",
        snapshot_id="snapshot-1",
        nodes=(),
        relationships=(relationship,),
        model={"model_id": "graph-gcn", "model_version": "1.0.0"},
        schema_version="1.0.0",
    )
    decision = DecisionExplainer().explain_graph_relationship(
        report, edge_id="edge-1"
    )
    assert decision.kind is ExplanationKind.GRAPH_RELATIONSHIP_RISK
    assert decision.evidence[0].label == "sensitive_target"
    frontend = decision.to_frontend()
    assert all("value" not in row for row in frontend["evidence"])


# ---------------------------------------------------------------------------
# Cache, versions and timeout
# ---------------------------------------------------------------------------


def test_cache_hit_and_version_history():
    report = linear_coefficient_importance(
        model_id="linear",
        model_version="1",
        feature_names=("a", "b"),
        coefficients=(1.0, -1.0),
        feature_scales=(1.0, 1.0),
        target_label="risk",
    )
    explainer = DecisionExplainer()
    first = explainer.explain_global_importance(report)
    second = explainer.explain_global_importance(report)
    assert first.cache_hit is False
    assert second.cache_hit is True
    stats = explainer.cache.stats()
    assert stats.hits == 1
    assert stats.entries == 1
    history = explainer.version_store.history(
        "linear", "1", ExplanationKind.GLOBAL_MODEL
    )
    assert len(history) == 1
    assert history[0].explanation_hash == first.explanation_hash
    assert history[0].supersedes is None


def test_version_history_records_supersession_for_changed_source():
    explainer = DecisionExplainer()
    first = explainer.explain_behavioral_anomaly(
        BehavioralAnomalyInput(
            subject_id="user-1",
            anomaly_score=0.8,
            review_threshold=0.5,
            signals=(BehavioralSignal(signal="a", deviation=2.0),),
        )
    )
    second = explainer.explain_behavioral_anomaly(
        BehavioralAnomalyInput(
            subject_id="user-1",
            anomaly_score=0.9,
            review_threshold=0.5,
            signals=(BehavioralSignal(signal="a", deviation=3.0),),
        )
    )
    history = explainer.version_store.history(
        "behavioral-anomaly", "1.0.0", ExplanationKind.BEHAVIORAL_ANOMALY
    )
    assert len(history) == 2
    assert history[1].supersedes == first.explanation_hash
    assert history[1].explanation_hash == second.explanation_hash


class _Clock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class _SequenceClock:
    def __init__(self, values: list[float]) -> None:
        self.values = values
        self.index = 0

    def __call__(self) -> float:
        value = self.values[min(self.index, len(self.values) - 1)]
        self.index += 1
        return value


def test_cache_ttl_expiration_uses_injected_clock():
    clock = _Clock()
    cache = DecisionExplanationCache(
        max_entries=2, ttl_seconds=10.0, clock=clock
    )
    config = DecisionExplainerConfig()
    key = cache.key(
        kind=ExplanationKind.BEHAVIORAL_ANOMALY,
        subject_id="subject",
        source_hash="sha256:" + "a" * 64,
        config=config,
    )
    explanation = DecisionExplainer().explain_behavioral_anomaly(
        BehavioralAnomalyInput(
            subject_id="subject",
            anomaly_score=0.6,
            review_threshold=0.5,
            signals=(BehavioralSignal(signal="a", deviation=1.0),),
        )
    )
    cache.put(key, explanation)
    assert cache.get(key) is not None
    assert cache.stats().expirations == 0
    clock.value = 100.0
    assert cache.get(key) is None
    assert cache.stats().expirations == 1


def test_strict_timeout_raises_and_non_strict_marks_degraded():
    report = linear_coefficient_importance(
        model_id="linear",
        model_version="1",
        feature_names=("a", "b"),
        coefficients=(1.0, -1.0),
        feature_scales=(1.0, 1.0),
        target_label="risk",
    )
    strict = DecisionExplainer(
        config=DecisionExplainerConfig(max_seconds=1.0, strict_timeout=True),
        clock=_SequenceClock([0.0, 100.0, 100.0]),
    )
    with pytest.raises(DecisionExplanationTimeout):
        strict.explain_global_importance(report)
    degraded = DecisionExplainer(
        config=DecisionExplainerConfig(max_seconds=1.0, strict_timeout=False),
        clock=_SequenceClock([0.0, 100.0, 100.0, 100.0, 100.0, 100.0]),
    )
    explanation = degraded.explain_global_importance(report)
    assert explanation.degraded is True
    assert explanation.timeout_reached is True
    assert explanation.summary.review_recommended is True
    assert "timeout_global_importance" in explanation.uncertainty.reasons


# ---------------------------------------------------------------------------
# Composite assessment and public contracts
# ---------------------------------------------------------------------------


def test_composite_assessment_combines_sections_and_frontend_contract():
    local = explain_linear_model(
        model_id="linear",
        model_version="1",
        feature_names=("a", "b"),
        coefficients=(1.0, -2.0),
        background_mean=(0.0, 0.0),
        instance=(1.0, 2.0),
        target_label="risk",
    )
    explainer = DecisionExplainer()
    local_decision = explainer.explain_local_prediction(local)
    detector_decision = explainer.explain_detector_contributions(
        DetectorExplanationInput(
            subject_id="assessment-3",
            overall_risk=0.6,
            overall_confidence=0.7,
            coverage=1.0,
            label="SUSPICIOUS",
            evidence_sufficient=True,
            contributions=(
                DetectorContributionInput(
                    detector_id="rules",
                    kind="rule_based",
                    status="ok",
                    risk=0.6,
                    confidence=0.7,
                    configured_weight=1.0,
                    effective_weight=1.0,
                    normalized_share=1.0,
                    contribution=0.6,
                ),
            ),
        )
    )
    assessment = explainer.compose(
        [local_decision, detector_decision], subject_id="assessment-3"
    )
    assert isinstance(assessment, AssessmentExplanation)
    assert len(assessment.sections) == 2
    assert 0.0 <= assessment.overall_confidence <= 1.0
    payload = assessment.to_frontend()
    assert payload["authorization_effect"] == "none"
    assert payload["causal_claim"] is False
    assert len(payload["sections"]) == 2
    assert payload["summary"]["headline"] == "Combined assessment explanation"
    assert assessment.assessment_hash == assessment.digest()


def test_uncertainty_summary_rejects_contradictory_fields():
    valid = UncertaintySummary(
        score=0.2,
        tier=ConfidenceTier.LOW,
        confidence=0.8,
        confidence_tier=ConfidenceTier.HIGH,
        coverage=1.0,
        interpretation="Synthetic confidence summary.",
    )
    assert valid.confidence == pytest.approx(1.0 - valid.score)

    base = {
        "score": 0.9,
        "tier": ConfidenceTier.HIGH,
        "confidence": 0.1,
        "confidence_tier": ConfidenceTier.LOW,
        "coverage": 1.0,
        "interpretation": "Synthetic confidence summary.",
    }
    with pytest.raises(ValueError):
        UncertaintySummary(**{**base, "confidence": 0.9})
    with pytest.raises(ValueError):
        UncertaintySummary(**{**base, "tier": ConfidenceTier.LOW})
    with pytest.raises(ValueError):
        UncertaintySummary(**{**base, "confidence_tier": ConfidenceTier.HIGH})


def test_assessment_rejects_confidence_that_does_not_match_sections():
    explainer = DecisionExplainer()
    section = explainer.explain_behavioral_anomaly(
        BehavioralAnomalyInput(
            subject_id="assessment-4",
            anomaly_score=0.8,
            review_threshold=0.5,
            signals=(BehavioralSignal(signal="a", deviation=2.0),),
        )
    )
    assessment = explainer.compose([section], subject_id="assessment-4")
    with pytest.raises(ValueError):
        AssessmentExplanation(
            subject_id=assessment.subject_id,
            sections=assessment.sections,
            overall_confidence=0.0,
            uncertainty=assessment.uncertainty,
            summary=assessment.summary,
        )


def test_method_guidance_and_advisory_boundary():
    guidance = explanation_method_guidance()
    assert set(guidance) == {
        "linear_additive",
        "tree_ensemble",
        "neural_network",
        "sequence_transformer",
        "graph_neural_network",
        "detector_ensemble",
    }
    boundary = advisory_boundary()
    assert boundary["causal_claim"] is False
    assert boundary["authorization_effect"] == "none"
    assert "Granting or denying permissions" in boundary["prohibited_uses"]


def test_decision_schema_rejects_causal_claim_and_authorization_effect():
    with pytest.raises(ValueError):
        DecisionExplainerConfig(causal_claim=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        BehavioralAnomalyInput(
            subject_id="s",
            anomaly_score=1.5,
            review_threshold=0.5,
        )


def test_visualization_contract_rejects_sensitive_series_keys():
    from ml_engine.explainable_ai.decision_explainer import VisualizationPayload

    with pytest.raises(ValueError):
        VisualizationPayload(
            chart="bars",
            title="bad",
            series=({"label": "a", "raw_value": 1.0},),
        )


# ---------------------------------------------------------------------------
# Explanation-quality experiment
# ---------------------------------------------------------------------------


def _fast_experiment_config(**overrides: object) -> ExperimentConfig:
    values: dict[str, object] = {
        "seed": 3,
        "n_features": 6,
        "background_size": 8,
        "n_instances": 8,
        "n_background_resamples": 1,
        "n_perturbations": 1,
        "kernel_samples": 32,
        "ig_steps": 8,
        "top_k": 3,
        "random_subsets": 4,
        "max_seconds": 30.0,
    }
    values.update(overrides)
    return ExperimentConfig(**values)


def _nested_keys(value: object) -> list[str]:
    keys: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            keys.append(str(key))
            keys.extend(_nested_keys(item))
    elif isinstance(value, list):
        for item in value:
            keys.extend(_nested_keys(item))
    return keys


def test_mean_abs_shap_stability_is_bootstrapped_over_instances():
    model = _linear_model()
    explainer = AttributeExplainer(
        model,
        background=_background(seed=13, rows=32),
        config=AttributionConfig(seed=4, background_size=16),
    )
    explanations = [
        explainer.explain(
            [0.2 * index, -0.1 * index, 0.3, -0.2], target_label="risk"
        )
        for index in range(8)
    ]
    report = mean_abs_shap_importance(
        explanations,
        model_id=model.model_id,
        model_version=model.model_version,
        target_label="risk",
        config=ImportanceConfig(repeats=4, seed=2, top_k=2),
    )
    assert report.stability.available is True
    assert report.stability.repeats == 4
    assert report.stability.mean_pairwise_spearman is not None
    assert -1.0 <= report.stability.mean_pairwise_spearman <= 1.0
    assert "Instance-bootstrap" in report.stability.interpretation
    assert report.causal_claim is False


def test_experiment_is_deterministic_and_metrics_are_sane():
    config = _fast_experiment_config()
    first = run_experiment(config, write=False)
    second = run_experiment(config, write=False)
    assert first["reproducibility_digest"] == second["reproducibility_digest"]
    assert first["config_fingerprint"] == config.fingerprint()
    assert first["config"] == config.model_dump(mode="json")
    assert first["limitations"]
    assert first["guidance"]

    for row in first["local_results"]:
        assert row["fidelity_ratio"] >= 0.0
        assert 0.0 <= row["top_k_jaccard_vs_exact"] <= 1.0
        if row["method"] == "occlusion":
            assert row["additivity_ratio"] is None
        else:
            assert row["additivity_ratio"] is not None
            assert row["additivity_ratio"] <= 0.05
        if row["stability_background_spearman"] is not None:
            assert -1.0 <= row["stability_background_spearman"] <= 1.0
        if row["stability_perturbation_spearman"] is not None:
            assert -1.0 <= row["stability_perturbation_spearman"] <= 1.0

    for row in first["global_results"]:
        assert row["fidelity_available"] is True
        assert row["fidelity_ratio"] >= 0.0
        assert 0.0 <= row["top_k_jaccard_vs_exact"] <= 1.0
        if row["spearman_vs_exact"] is not None:
            assert -1.0 <= row["spearman_vs_exact"] <= 1.0

    for surface in first["decision_surfaces"].values():
        assert surface["confidentiality_pass"] is True
        assert 0.0 <= surface["summary_top_factor_match_rate"] <= 1.0
        assert 0.0 <= surface["stability_top_k_jaccard"] <= 1.0


def test_experiment_writes_reproducible_artifacts(tmp_path):
    config = _fast_experiment_config()
    run = run_experiment(config, output_root=tmp_path, write=True)
    run_dir = tmp_path / run["run_id"]
    for name in ("run.json", "config.json", "report.md"):
        assert (run_dir / name).is_file()
    payload = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    stored_config = json.loads(
        (run_dir / "config.json").read_text(encoding="utf-8")
    )
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert payload["run_id"] == run["run_id"]
    assert payload["reproducibility_digest"] == run["reproducibility_digest"]
    assert stored_config == config.model_dump(mode="json")
    assert run["reproducibility_digest"] in report
    assert "authorization_effect" in report
    assert report.isascii()
    forbidden = {
        "api_key",
        "authorization",
        "cookie",
        "credential",
        "credentials",
        "feature_value",
        "password",
        "prompt",
        "raw_input",
        "raw_value",
        "secret",
        "token",
    }
    assert not forbidden.intersection(_nested_keys(payload))
    for marker in ("raw_value", "feature_value", "raw_input", "password"):
        assert marker not in report
