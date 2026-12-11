"""Generate public-safe preview data from DeepSeek's synthetic models.

Run from the repository root with the ML engine dependencies installed:
    python -m frontend.scripts.generate-explanation-preview
"""

import json
from pathlib import Path

import numpy as np

from ml_engine.explainable_ai.decision_explainer import (
    BehavioralAnomalyInput,
    BehavioralSignal,
    DecisionExplainer,
    DetectorContributionInput,
    DetectorExplanationInput,
    GraphContributorInput,
    GraphNodeExplanationInput,
)
from ml_engine.explainable_ai.experiment import (
    ExperimentConfig,
    NeuralSyntheticModel,
    _attribute_explanation,
)
from ml_engine.explainable_ai.feature_importance import mean_abs_shap_importance
from ml_engine.explainable_ai.shap_explainer import AttributionMethod


def main():
    root = Path(__file__).resolve().parents[2]
    config = ExperimentConfig()
    rng = np.random.default_rng(config.seed)
    model = NeuralSyntheticModel(n_features=config.n_features, seed=config.seed)
    background = rng.normal(size=(config.background_size, config.n_features))
    instances = rng.normal(size=(5, config.n_features))
    explainer = DecisionExplainer()
    locals_ = [
        _attribute_explanation(model, background, row, AttributionMethod.EXACT_SHAPLEY, config)
        for row in instances
    ]
    importance = mean_abs_shap_importance(
        locals_, model_id=model.model_id, model_version=model.model_version,
        target_label=locals_[0].target_label,
    )
    records = [
        explainer.explain_global_importance(importance),
        *(
            explainer.explain_local_prediction(item, subject_id=f"synthetic-prediction-{index + 1}")
            for index, item in enumerate(locals_)
        ),
        explainer.explain_integrated_gradients(
            model_id=model.model_id, model_version=model.model_version,
            feature_names=model.feature_names, score_fn=model.score_matrix,
            gradient_fn=model.gradient, instance=instances[0], baseline=background.mean(axis=0),
            target_label=locals_[0].target_label, steps=config.ig_steps,
            background=background, subject_id="synthetic-prediction-1",
        ),
        explainer.explain_detector_contributions(DetectorExplanationInput(
            subject_id="synthetic-detector-assessment", overall_risk=0.56,
            overall_confidence=0.74, coverage=0.7, label="SUSPICIOUS",
            evidence_sufficient=True,
            contributions=(
                DetectorContributionInput(
                    detector_id="synthetic-statistical", risk=0.8, confidence=0.74,
                    configured_weight=0.7, effective_weight=0.7,
                    normalized_share=1.0, contribution=0.56,
                ),
                DetectorContributionInput(
                    detector_id="synthetic-context", status="unavailable", configured_weight=0.3,
                ),
            ),
        )),
        explainer.explain_behavioral_anomaly(BehavioralAnomalyInput(
            subject_id="synthetic-agent", anomaly_score=0.61, review_threshold=0.5,
            window_size=20, sequence_length=200, signals=(
                BehavioralSignal(signal="request_rate", deviation=2.1, weight=0.8,
                                 description="Simulated deviation from a synthetic baseline."),
                BehavioralSignal(signal="session_duration", deviation=-1.2, weight=0.7,
                                 description="Simulated deviation from a synthetic baseline."),
            ),
        )),
        explainer.explain_graph_node(GraphNodeExplanationInput(
            organization_id="synthetic-org", snapshot_id="synthetic-snapshot",
            node_id="synthetic-agent-node", node_type="ai_agent", risk_score=0.67,
            risk_label="SUSPICIOUS", confidence=0.74, uncertainty=0.26,
            uncertainty_tier="low", anomaly_score=0.54, contributors=(
                GraphContributorInput(kind="structural", name="synthetic_degree",
                                      contribution=0.22, direction="increases",
                                      description="Simulated graph contributor."),
                GraphContributorInput(kind="structural", name="synthetic_route",
                                      contribution=-0.08, direction="decreases",
                                      description="Simulated graph contributor."),
            ),
        )),
    ]
    data_dir = root / "frontend/src/components/explainable-ai"
    data_dir.mkdir(parents=True, exist_ok=True)
    destination = data_dir / "explanation-preview.json"
    destination.write_text(json.dumps([record.to_frontend() for record in records], indent=2) + "\n",
                           encoding="utf-8")
    source = root / "ml_engine/docs/reports/explainable_ai_v1/run.json"
    report = json.loads(source.read_text(encoding="utf-8"))
    projected = {
        key: report[key]
        for key in ("run_id", "reproducibility_digest", "limitations")
    }
    for scope, stability in (
        ("local", "stability_background_spearman"),
        ("global", "stability_mean_spearman"),
    ):
        projected[scope] = [
            {
                "model": row["model_id"], "version": row["model_version"],
                "method": row["method"], "stability": row[stability],
                "agreement": row["top_k_jaccard_vs_exact"], "fidelity": row["fidelity_ratio"],
                "latency": row["elapsed_ms"],
                "additivity": row.get("additivity_ratio"),
            }
            for row in report[f"{scope}_results"]
        ]
    (data_dir / "research-measurements.json").write_text(
        json.dumps(projected, indent=2) + "\n", encoding="utf-8",
    )


if __name__ == "__main__":
    main()
