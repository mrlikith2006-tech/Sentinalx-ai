"""Adapters for the graph and adaptive-learning studies (5 and 6)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from ml_engine.adaptive_learning.experiment import (
    ExperimentConfig as AdaptiveConfig,
)
from ml_engine.adaptive_learning.experiment import (
    Scenario,
)
from ml_engine.adaptive_learning.experiment import (
    run_experiment as run_adaptive,
)
from ml_engine.graph_intelligence.gnn_model import (
    FeatureOnlyMlpConfig,
    GraphModelConfig,
)
from ml_engine.graph_intelligence.graph_builder import SyntheticDatasetConfig
from ml_engine.graph_intelligence.graph_risk_analyzer import (
    GraphExperimentConfig,
    run_graph_experiment,
)
from ml_engine.research_evaluation.adapters.shared import (
    adaptive_policy_metrics,
    graph_metrics,
)
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    system_record,
    trial_record,
)

GRAPH_SYSTEM_IDS = {
    "gcn-v1": "graph:gcn-v1",
    "non_graph_mlp": "nongraph:non-graph-mlp-v1",
    "graph_statistical": "graph_statistical",
    "degree_heuristic": "degree_heuristic",
}

ADAPTIVE_MODEL_SCENARIOS = (
    Scenario.STABLE,
    Scenario.COVARIATE_ABRUPT,
    Scenario.CONCEPT_ABRUPT,
    Scenario.LABEL_SHIFT,
)


def _graph_config(seed: int) -> GraphExperimentConfig:
    dataset = SyntheticDatasetConfig(
        seed=seed,
        train_organizations=4,
        validation_organizations=2,
        test_organizations=4,
        snapshots_per_organization=1,
        duration_days=5,
    )
    gcn = GraphModelConfig(
        model_id="gcn-v1",
        architecture="gcn",
        hidden_channels=32,
        num_layers=2,
        dropout=0.30,
        learning_rate=0.005,
        weight_decay=5e-4,
        epochs=8,
        patience=4,
        seed=seed,
    )
    non_graph = FeatureOnlyMlpConfig(
        model_id="non-graph-mlp-v1",
        hidden_channels=32,
        num_layers=2,
        dropout=0.30,
        learning_rate=0.005,
        weight_decay=5e-4,
        epochs=8,
        patience=4,
        seed=seed,
    )
    return GraphExperimentConfig(
        experiment_id="exp05-graph-vs-nongraph",
        dataset=dataset,
        models=(gcn,),
        non_graph_model=non_graph,
        limitations=(
            "Reduced graph protocol: 4 train / 2 validation / 4 test "
            "organizations, one snapshot and 8 epochs.",
            "All graph risk estimates are advisory and synthetic.",
        ),
    )


def run_experiment_5(seed: int, settings: Any) -> dict[str, Any]:
    """A GCN versus a feature-only MLP and two graph heuristics."""
    started = time.perf_counter()
    trial_dir = settings.trial_workdir("exp05-graph-vs-nongraph", seed)
    run_id = (
        f"graph-research-seed-{seed}-"
        f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:6]}"
    )
    run_dir, result = run_graph_experiment(
        _graph_config(seed),
        output_dir=trial_dir,
        registry_path=None,
        run_id=run_id,
    )
    record = result.model_dump(mode="json")
    candidates = {str(item["candidate_id"]): item for item in record["candidates"]}
    systems: dict[str, dict[str, Any]] = {}
    for candidate_id, candidate in candidates.items():
        system_id = GRAPH_SYSTEM_IDS.get(
            candidate_id, f"graph:{candidate_id}"
        )
        evaluation = candidate.get("test") or {}
        systems[system_id] = system_record(
            system_id,
            graph_metrics(
                evaluation,
                edge_auroc=candidate.get("test_edge_auroc"),
            ),
            meta={
                "candidate_id": candidate_id,
                "family": candidate.get("family"),
                "model_id": candidate.get("model_id"),
                "validation_f1_macro": (candidate.get("validation") or {}).get(
                    "macro_f1"
                ),
                "validation_edge_auroc": candidate.get("validation_edge_auroc"),
                "artifact_hash": candidate.get("artifact_hash"),
                "notes": candidate.get("notes"),
            },
        )
    required = ("graph:gcn-v1", "nongraph:non-graph-mlp-v1")
    missing = [system_id for system_id in required if system_id not in systems]
    if missing:
        raise ExperimentSkipped(
            "graph run did not produce candidates: " + ", ".join(missing)
        )
    return trial_record(
        experiment_id="exp05-graph-vs-nongraph",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "run_dir": str(run_dir),
            "config": record.get("config"),
            "selected_candidate": record.get("selected_candidate"),
            "validation_ranking": record.get("validation_ranking"),
            "anomaly_graph_auroc": record.get("anomaly_graph_auroc"),
            "leakage_audit": record.get("leakage_audit"),
            "reduced_protocol": True,
        },
    )


def _adaptive_config(seed: int) -> AdaptiveConfig:
    return AdaptiveConfig(
        experiment_id="exp06-static-vs-adaptive",
        seed=seed,
        n_samples=1_800,
        reference_size=500,
        bootstrap_train_size=300,
        batch_size=100,
        min_post_drift_samples=300,
        retrain_evaluation_size=200,
        train_epochs=150,
        scenarios=tuple(Scenario),
        model_scenarios=ADAPTIVE_MODEL_SCENARIOS,
    )


def run_experiment_6(seed: int, settings: Any) -> dict[str, Any]:
    """Static versus adaptive policy across synthetic drift scenarios."""
    started = time.perf_counter()
    record = run_adaptive(_adaptive_config(seed), write=False)
    systems: dict[str, dict[str, Any]] = {}
    curves: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for item in record.get("model_comparison", []):
        scenario = str(item["scenario"])
        onset = item.get("onset")
        for policy_name in ("static", "adaptive"):
            policy = item.get(policy_name) or {}
            system_id = f"{policy_name}:{scenario}"
            systems[system_id] = system_record(
                system_id,
                adaptive_policy_metrics(policy),
                meta={
                    "scenario": scenario,
                    "policy": policy_name,
                    "onset": onset,
                    "gap_closure_after_promotion": item.get(
                        "gap_closure_after_promotion"
                    ),
                    "monitor_conclusions": item.get("monitor_conclusions"),
                    "retrains": policy.get("retrains"),
                    "batches": policy.get("batches"),
                },
            )
        curves[scenario] = {
            "static": [
                {
                    "start": batch.get("start"),
                    "end": batch.get("end"),
                    "f1_macro": batch.get("macro_f1"),
                    "accuracy": batch.get("accuracy"),
                }
                for batch in item.get("static_batches", [])
            ],
            "adaptive": [
                {
                    "start": batch.get("start"),
                    "end": batch.get("end"),
                    "f1_macro": batch.get("macro_f1"),
                    "accuracy": batch.get("accuracy"),
                }
                for batch in item.get("adaptive_batches", [])
            ],
        }

    detector_delays: dict[str, dict[str, Any]] = {}
    for scenario, detectors in (record.get("detector_study") or {}).items():
        detector_delays[str(scenario)] = {
            str(name): {
                "delay_samples": values.get("delay_samples"),
                "false_alarm_episodes": values.get("false_alarm_episodes"),
            }
            for name, values in detectors.items()
        }

    primary = "concept_abrupt"
    if f"static:{primary}" not in systems or f"adaptive:{primary}" not in systems:
        raise ExperimentSkipped(
            "adaptive run did not produce the primary concept-drift comparison"
        )
    return trial_record(
        experiment_id="exp06-static-vs-adaptive",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "config": record.get("config"),
            "config_hash": record.get("reproducibility_digest"),
            "curves": curves,
            "detector_delays": detector_delays,
            "reduced_protocol": True,
        },
    )


EXP5 = ExperimentSpec(
    experiment_id="exp05-graph-vs-nongraph",
    title="Experiment 5 - Graph versus non-graph classification",
    hypothesis=(
        "A graph neural network will outperform a feature-only MLP on synthetic "
        "organizational graphs when relational structure carries signal."
    ),
    default_seeds=(101, 102, 103, 104, 105),
    quick_seeds=(101,),
    run_trial=run_experiment_5,
    order=5,
    comparisons=(
        (
            "graph:gcn-v1",
            "nongraph:non-graph-mlp-v1",
            "f1_macro",
            "GCN minus feature-only MLP",
        ),
        (
            "graph:gcn-v1",
            "graph_statistical",
            "f1_macro",
            "GCN minus graph statistical baseline",
        ),
        (
            "graph:gcn-v1",
            "degree_heuristic",
            "f1_macro",
            "GCN minus degree heuristic",
        ),
    ),
    protocol={
        "model": "One 2-layer GCN, hidden width 32, 8 epochs, patience 4.",
        "non_graph": "Feature-only 2-layer MLP with the same budget.",
        "dataset": (
            "4 train / 2 validation / 4 test synthetic organizations, one "
            "snapshot, 5-day duration."
        ),
        "split": "organization-held-out synthetic graph splits",
        "primary_metric": "test macro-F1",
        "selection": (
            "Validation macro-F1 selects a candidate inside each run; the "
            "pre-registered GCN versus MLP comparison is reported regardless "
            "of which candidate wins."
        ),
    },
    limitations=(
        "The graph protocol is reduced to keep repeated seeds affordable.",
        "Synthetic graph ground truth is generated by a latent process and is "
        "not a measure of real compromise.",
    ),
)


EXP6 = ExperimentSpec(
    experiment_id="exp06-static-vs-adaptive",
    title="Experiment 6 - Static versus adaptive models under synthetic drift",
    hypothesis=(
        "An adaptive retraining policy will recover more post-drift macro-F1 "
        "than a static policy when drift is detected and a candidate is promoted."
    ),
    default_seeds=(101, 102, 103, 104, 105),
    quick_seeds=(101,),
    run_trial=run_experiment_6,
    order=6,
    comparisons=(
        (
            "adaptive:concept_abrupt",
            "static:concept_abrupt",
            "post_drift_f1",
            "Adaptive minus static after concept drift",
        ),
        (
            "adaptive:covariate_abrupt",
            "static:covariate_abrupt",
            "post_drift_f1",
            "Adaptive minus static after covariate drift",
        ),
        (
            "adaptive:label_shift",
            "static:label_shift",
            "post_drift_f1",
            "Adaptive minus static after label shift",
        ),
    ),
    protocol={
        "stream": (
            "1,800 samples, 500 reference samples, batch size 100, onset at "
            "60% of the stream, 150 training epochs."
        ),
        "scenarios": [
            "stable",
            "covariate_abrupt",
            "covariate_gradual",
            "concept_abrupt",
            "label_shift",
        ],
        "model_scenarios": [scenario.value for scenario in ADAPTIVE_MODEL_SCENARIOS],
        "primary_metric": (
            "post-drift macro-F1; adaptive uses post-promotion F1 when a "
            "candidate is promoted, otherwise the post-drift value"
        ),
        "drift_metrics": (
            "Detector delay in samples and false-alarm episodes on the stable "
            "stream."
        ),
        "selection": (
            "A candidate is promoted only after its evaluation beats the "
            "champion on the held-out evaluation window and passes the "
            "recorded McNemar gate."
        ),
    },
    limitations=(
        "The reduced adaptive protocol uses 1,800 samples and 150 epochs to "
        "keep five seeds affordable.",
        "A negative or near-zero gap-closure result is a real measured outcome, "
        "not a reason to tune the protocol after seeing test results.",
        "The drift streams are synthetic.",
    ),
)
