"""Tests for the advisory synthetic graph intelligence engine.

These tests exercise the mechanics and safety boundaries of the graph engine:
typed schema construction and validation, temporal snapshots, label-free feature
extraction, statistics and visualization contracts, anomaly scoring, GNN
training and inference, artifact hashing and versioning, leakage auditing,
explanation output and the selection protocol of the comparative experiment.

They do not claim production detection performance, and they never use real
organizational data. Every risk estimate asserted here is advisory only.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from pydantic import ValidationError

from ml_engine.graph_intelligence.gnn_model import (
    FeatureOnlyMlpConfig,
    GraphModelConfig,
    GraphModelPredictor,
    GraphModelRegistry,
    GraphModelRegistryEntry,
    GraphPrediction,
    GraphRegistryConflict,
    GraphTrainer,
    GraphTrainingResult,
    LabeledGraph,
    classification_metrics,
    load_graph_artifact,
    predict_training_result,
    save_graph_artifact,
    verify_graph_artifact,
)
from ml_engine.graph_intelligence.graph_builder import (
    ADVISORY_EFFECT,
    EDGE_FEATURE_NAMES,
    NODE_FEATURE_NAMES,
    EdgeType,
    FeatureSchema,
    GraphBuilder,
    GraphEdge,
    GraphFeatureExtractor,
    GraphLeakageError,
    GraphNode,
    GraphSchemaError,
    NodeType,
    SecurityGraph,
    SyntheticDatasetConfig,
    SyntheticGraphDataset,
    SyntheticGraphGenerator,
    build_graph_from_records,
    build_graph_visualization,
    build_temporal_sequence,
    compute_graph_statistics,
    validate_graph,
)
from ml_engine.graph_intelligence.graph_risk_analyzer import (
    GraphAnomalyConfig,
    GraphAnomalyScorer,
    GraphExperimentConfig,
    GraphLeakageAudit,
    GraphRiskAnalyzer,
    GraphRiskError,
    NodeRiskAssessment,
    advisory_boundary,
    audit_graph_dataset,
    run_graph_experiment,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


def _agent(node_id: str = "agent-1", *, hours: float = 0.0) -> GraphNode:
    return GraphNode(
        node_id=node_id,
        node_type=NodeType.AI_AGENT,
        organization_id="org-test",
        observed_at=START + timedelta(hours=hours),
        attributes={
            "trust_tier": "standard",
            "privilege_level": 0.4,
            "external_identity": False,
            "observed_activity": 0.6,
        },
    )


def _tool(node_id: str = "tool-1", *, hours: float = 0.0) -> GraphNode:
    return GraphNode(
        node_id=node_id,
        node_type=NodeType.TOOL,
        organization_id="org-test",
        observed_at=START + timedelta(hours=hours),
        attributes={"sensitivity": 0.5, "approved": True, "scope": 0.7},
    )


def _small_dataset(
    *, train: int = 3, validation: int = 2, test: int = 2, snapshots: int = 2
) -> SyntheticGraphDataset:
    return SyntheticGraphGenerator(
        SyntheticDatasetConfig(
            train_organizations=train,
            validation_organizations=validation,
            test_organizations=test,
            snapshots_per_organization=snapshots,
            duration_days=10,
        )
    ).generate()


@pytest.fixture(scope="module")
def dataset() -> SyntheticGraphDataset:
    return _small_dataset()


@pytest.fixture(scope="module")
def extractor(dataset: SyntheticGraphDataset) -> GraphFeatureExtractor:
    return GraphFeatureExtractor.fit(
        [snapshot.graph for snapshot in dataset.snapshots(split="train")],
        mode="full",
    )


@pytest.fixture(scope="module")
def trained(
    dataset: SyntheticGraphDataset, extractor: GraphFeatureExtractor
) -> GraphTrainingResult:
    trainer = GraphTrainer(
        GraphModelConfig(
            model_id="gcn-test", architecture="gcn", epochs=4, patience=3
        ),
        feature_extractor=extractor,
    )
    return trainer.fit(
        [
            LabeledGraph.from_synthetic(snapshot)
            for snapshot in dataset.snapshots(split="train")
        ],
        [
            LabeledGraph.from_synthetic(snapshot)
            for snapshot in dataset.snapshots(split="validation")
        ],
    )


# ---------------------------------------------------------------------------
# Graph construction and schema validation
# ---------------------------------------------------------------------------


def test_builder_emits_validated_graph_and_rejects_bad_endpoints() -> None:
    builder = GraphBuilder(
        organization_id="org-test",
        snapshot_id="snapshot-1",
        cutoff=START + timedelta(days=1),
    )
    agent = builder.add_node(NodeType.AI_AGENT, attributes=_agent().attributes)
    tool = builder.add_node(NodeType.TOOL, attributes=_tool().attributes)
    builder.add_edge(
        EdgeType.AGENT_TOOL,
        source_id=agent.node_id,
        target_id=tool.node_id,
        attributes={"frequency": 3},
    )
    graph = builder.build()
    assert graph.advisory_only is True
    assert graph.authorization_effect == ADVISORY_EFFECT
    assert validate_graph(graph).valid
    with pytest.raises(GraphSchemaError):
        builder.add_edge(
            EdgeType.AGENT_TOOL,
            source_id=tool.node_id,
            target_id=agent.node_id,
            attributes={"frequency": 1},
        )
    with pytest.raises(GraphSchemaError):
        builder.add_node(NodeType.AI_AGENT, node_id=agent.node_id)


def test_graph_attributes_cannot_carry_ground_truth_labels() -> None:
    with pytest.raises(ValidationError):
        GraphNode(
            node_id="agent-x",
            node_type=NodeType.AI_AGENT,
            organization_id="org-test",
            observed_at=START,
            attributes={
                "trust_tier": "high",
                "privilege_level": 0.1,
                "external_identity": False,
                "observed_activity": 0.2,
                "risk_label": "HIGH_RISK",
            },
        )
    with pytest.raises(ValidationError):
        GraphNode(
            node_id="agent-y",
            node_type=NodeType.AI_AGENT,
            organization_id="org-test",
            observed_at=START,
            attributes={
                "trust_tier": "high",
                "privilege_level": 0.1,
                "external_identity": False,
                "observed_activity": 0.2,
                "ground_truth_target": 1,
            },
        )


def test_validation_reports_dangling_edges_without_mutation() -> None:
    agent = _agent()
    dangling = GraphEdge(
        edge_id="edge-dangling",
        edge_type=EdgeType.AGENT_TOOL,
        source_id=agent.node_id,
        target_id="tool-missing",
        organization_id="org-test",
        observed_at=START,
        attributes={"frequency": 1},
    )
    graph = SecurityGraph.model_construct(
        schema_version="1.0.0",
        organization_id="org-test",
        snapshot_id="snapshot-broken",
        cutoff=START + timedelta(days=1),
        nodes={agent.node_id: agent},
        edges={dangling.edge_id: dangling},
        metadata={},
        synthetic=True,
        advisory_only=True,
        authorization_effect=ADVISORY_EFFECT,
    )
    report = validate_graph(graph)
    assert report.valid is False
    assert any(issue.code == "dangling_target" for issue in report.issues)
    with pytest.raises(GraphSchemaError):
        report.raise_if_invalid()


def test_non_synthetic_graphs_are_rejected() -> None:
    agent = _agent()
    graph = build_graph_from_records(
        organization_id="org-test",
        snapshot_id="snapshot-1",
        cutoff=START + timedelta(days=1),
        nodes=[agent],
        edges=[],
    )
    real = graph.model_copy(update={"synthetic": False})
    assert validate_graph(real).valid is False
    with pytest.raises(GraphRiskError):
        GraphRiskAnalyzer().assess_graph(real)


# ---------------------------------------------------------------------------
# Temporal snapshots and splits
# ---------------------------------------------------------------------------


def test_temporal_snapshots_never_expose_future_records() -> None:
    early = _agent(hours=1)
    late = _agent("agent-late", hours=30)
    tool = _tool(hours=0)
    edge_early = GraphEdge(
        edge_id="edge-early",
        edge_type=EdgeType.AGENT_TOOL,
        source_id=early.node_id,
        target_id=tool.node_id,
        organization_id="org-test",
        observed_at=START + timedelta(hours=1),
        attributes={"frequency": 2},
    )
    edge_late = GraphEdge(
        edge_id="edge-late",
        edge_type=EdgeType.AGENT_TOOL,
        source_id=late.node_id,
        target_id=tool.node_id,
        organization_id="org-test",
        observed_at=START + timedelta(hours=30),
        attributes={"frequency": 2},
    )
    sequence = build_temporal_sequence(
        organization_id="org-test",
        nodes=[early, late, tool],
        edges=[edge_early, edge_late],
        cutoffs=[START + timedelta(hours=6), START + timedelta(hours=48)],
    )
    assert len(sequence.snapshots) == 2
    first, second = sequence.snapshots
    assert late.node_id not in first.nodes
    assert late.node_id in second.nodes
    assert edge_late.edge_id not in first.edges
    assert edge_late.edge_id in second.edges
    for snapshot in sequence.snapshots:
        assert all(
            node.observed_at <= snapshot.cutoff
            for node in snapshot.nodes.values()
        )
    assert sequence.at(START + timedelta(hours=7)).snapshot_id == first.snapshot_id
    with pytest.raises(GraphSchemaError):
        build_temporal_sequence(
            organization_id="org-test",
            nodes=[early],
            edges=[],
            cutoffs=[START + timedelta(hours=6), START + timedelta(hours=6)],
        )
    with pytest.raises(GraphLeakageError):
        build_temporal_sequence(
            organization_id="other-org",
            nodes=[early],
            edges=[],
            cutoffs=[START + timedelta(hours=6)],
        )


def test_dataset_splits_are_disjoint_and_deterministic() -> None:
    first = _small_dataset()
    second = _small_dataset()
    assert first.content_hash == second.content_hash
    audit = first.validate_splits()
    assert audit.valid
    assert set(audit.issues) == set()
    organization_splits = [
        organization.split for organization in first.organizations
    ]
    assert set(organization_splits) == {"train", "validation", "test"}


def test_latent_seeds_are_visible_only_through_onset_timing(
    dataset: SyntheticGraphDataset,
) -> None:
    activated = [
        snapshot
        for snapshot in dataset.snapshots()
        if snapshot.active_seed_ids
    ]
    assert activated, "the generator should activate at least one latent seed"
    for snapshot in dataset.snapshots():
        assert set(snapshot.active_seed_ids) <= set(snapshot.graph.nodes)
        for node in snapshot.graph.nodes.values():
            assert not any("seed" in key.lower() for key in node.attributes)
        assert not any("seed" in key.lower() for key in snapshot.graph.metadata)


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------


def test_node_and_edge_features_are_deterministic_and_label_free(
    dataset: SyntheticGraphDataset, extractor: GraphFeatureExtractor
) -> None:
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    first = extractor.transform(graph)
    second = extractor.transform(graph)
    assert np.array_equal(first.node_matrix, second.node_matrix)
    assert np.array_equal(first.edge_matrix, second.edge_matrix)
    assert first.node_matrix.shape == (
        len(graph.nodes),
        len(extractor.node_feature_names),
    )
    assert first.edge_matrix.shape == (
        len(graph.edges),
        len(extractor.edge_feature_names),
    )
    assert not any(
        "label" in name or "target" in name
        for name in (*extractor.node_feature_names, *extractor.edge_feature_names)
    )
    assert np.all(np.abs(first.node_matrix) <= 8.0)
    intrinsic = GraphFeatureExtractor.fit(
        [snapshot.graph for snapshot in dataset.snapshots(split="train")],
        mode="intrinsic",
    )
    assert intrinsic.node_dim < extractor.node_dim
    assert intrinsic.edge_dim < extractor.edge_dim


def test_feature_schema_rejects_label_like_feature_names() -> None:
    names = list(NODE_FEATURE_NAMES)
    names[-1] = "risk_label"
    with pytest.raises(ValidationError):
        FeatureSchema(
            mode="full",
            node_feature_names=tuple(names),
            edge_feature_names=EDGE_FEATURE_NAMES,
            node_mean=tuple(0.0 for _ in names),
            node_std=tuple(1.0 for _ in names),
            edge_mean=tuple(0.0 for _ in EDGE_FEATURE_NAMES),
            edge_std=tuple(1.0 for _ in EDGE_FEATURE_NAMES),
        )


# ---------------------------------------------------------------------------
# Statistics and visualization contracts
# ---------------------------------------------------------------------------


def test_statistics_and_visualization_are_label_free(
    dataset: SyntheticGraphDataset,
) -> None:
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    statistics = compute_graph_statistics(graph)
    assert statistics.node_count == len(graph.nodes)
    assert statistics.edge_count == len(graph.edges)
    assert statistics.node_type_counts["ai_agent"] == sum(
        1 for node in graph.nodes.values() if node.node_type is NodeType.AI_AGENT
    )
    assert 0.0 <= statistics.largest_component_fraction <= 1.0
    visualization = build_graph_visualization(
        graph,
        node_risk_scores={node_id: 0.5 for node_id in graph.node_ids},
        max_nodes=10,
    )
    payload = visualization.to_dict()
    assert payload["advisory_only"] is True
    assert payload["authorization_effect"] == ADVISORY_EFFECT
    assert payload["truncated"] is True
    assert len(payload["nodes"]) == 10
    serialized = str(payload)
    assert "HIGH_RISK" in serialized  # legend vocabulary only
    assert "true_label" not in serialized
    with pytest.raises(GraphSchemaError):
        build_graph_visualization(
            graph, node_risk_labels={graph.node_ids[0]: "CERTAIN"}
        )


# ---------------------------------------------------------------------------
# Anomaly scoring
# ---------------------------------------------------------------------------


def test_anomaly_scorer_round_trips_and_rejects_schema_mismatch(
    dataset: SyntheticGraphDataset, extractor: GraphFeatureExtractor
) -> None:
    train_graphs = [
        snapshot.graph for snapshot in dataset.snapshots(split="train")
    ]
    scorer = GraphAnomalyScorer.fit(
        train_graphs, extractor=extractor, config=GraphAnomalyConfig()
    )
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    report = scorer.score_graph(graph)
    assert 0.0 <= report.graph_score <= 1.0
    assert set(report.node_scores) == set(graph.nodes)
    assert all(0.0 <= value <= 1.0 for value in report.node_scores.values())
    restored = GraphAnomalyScorer.from_state(
        scorer.state(), schema=extractor.schema
    )
    assert restored.score_graph(graph).graph_score == pytest.approx(
        report.graph_score
    )
    intrinsic = GraphFeatureExtractor.fit(train_graphs, mode="intrinsic")
    with pytest.raises(GraphRiskError):
        GraphAnomalyScorer.from_state(scorer.state(), schema=intrinsic.schema)


# ---------------------------------------------------------------------------
# GNN training, inference and artifact versioning
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("architecture", ["gcn", "gat", "graphsage"])
def test_every_gnn_architecture_trains_and_predicts(
    dataset: SyntheticGraphDataset,
    architecture: str,
) -> None:
    train_graphs = [
        snapshot.graph for snapshot in dataset.snapshots(split="train")
    ]
    extractor = GraphFeatureExtractor.fit(train_graphs, mode="full")
    result = GraphTrainer(
        GraphModelConfig(
            model_id=f"{architecture}-test",
            architecture=architecture,
            epochs=3,
            patience=2,
        ),
        feature_extractor=extractor,
    ).fit(
        [
            LabeledGraph.from_synthetic(snapshot)
            for snapshot in dataset.snapshots(split="train")
        ],
        [
            LabeledGraph.from_synthetic(snapshot)
            for snapshot in dataset.snapshots(split="validation")
        ],
    )
    assert result.best_epoch >= 1
    assert "macro_f1" in result.validation_metrics
    assert result.validation_metrics["support"] > 0
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    prediction = predict_training_result(result, graph)
    assert prediction.node_ids == graph.node_ids
    assert len(prediction.probabilities) == len(graph.nodes)
    assert prediction.advisory_only is True
    assert prediction.authorization_effect == ADVISORY_EFFECT
    assert all(
        abs(sum(row) - 1.0) < 1e-6 for row in prediction.probabilities
    )


def test_prediction_contract_cannot_claim_authorization_effect() -> None:
    with pytest.raises(ValidationError):
        GraphPrediction(
            model_id="gcn-test",
            model_version="1.0.0",
            artifact_hash="sha256:" + "0" * 64,
            node_ids=("node-1",),
            probabilities=((0.8, 0.1, 0.1),),
            labels=("BENIGN",),
            confidence=(0.8,),
            risk_scores=(0.1,),
            authorization_effect="grant",
        )


def test_artifact_verification_detects_tampering(
    trained: GraphTrainingResult, tmp_path
) -> None:
    directory = tmp_path / "artifact"
    manifest = save_graph_artifact(
        directory,
        trained,
        model_id="gcn-test",
        model_version="1.0.0",
        dataset_summary={"source": "synthetic", "organizations": 3},
        limitations=("Synthetic only.",),
    )
    assert manifest.advisory_only is True
    verification = verify_graph_artifact(
        directory, expected_artifact_hash=manifest.artifact_hash
    )
    assert verification["valid"] is True
    loaded = load_graph_artifact(directory)
    assert loaded.manifest.artifact_hash == manifest.artifact_hash
    predictor = GraphModelPredictor(loaded)
    assert predictor.info()["authorization_effect"] == ADVISORY_EFFECT
    with (directory / "model.pt").open("ab") as handle:
        handle.write(b"tampered")
    tampered = verify_graph_artifact(directory)
    assert tampered["valid"] is False
    assert "weights hash mismatch" in tampered["issues"]


def test_model_registry_rejects_conflicting_versions(tmp_path) -> None:
    registry = GraphModelRegistry(tmp_path / "registry.json")
    entry = GraphModelRegistryEntry(
        model_id="gcn-test",
        model_version="1.0.0",
        artifact_hash="sha256:" + "a" * 64,
        architecture="gcn",
        artifact_path="models/gcn-test",
    )
    registered = registry.register(entry)
    assert registered.artifact_hash == entry.artifact_hash
    assert registry.register(entry).artifact_hash == entry.artifact_hash
    with pytest.raises(GraphRegistryConflict):
        registry.register(
            entry.model_copy(update={"artifact_hash": "sha256:" + "b" * 64})
        )
    reloaded = GraphModelRegistry(tmp_path / "registry.json")
    assert len(reloaded.entries) == 1


def test_gat_config_requires_divisible_heads() -> None:
    with pytest.raises(ValidationError):
        GraphModelConfig(
            model_id="gat-bad", architecture="gat", hidden_channels=64, gat_heads=3
        )


def test_classification_metrics_rank_high_risk() -> None:
    probabilities = np.asarray(
        [[0.95, 0.03, 0.02], [0.05, 0.9, 0.05], [0.05, 0.05, 0.9]]
    )
    metrics = classification_metrics(probabilities, [0, 1, 2])
    assert metrics["accuracy"] == 1.0
    assert metrics["high_risk_auroc"] == 1.0
    assert metrics["false_benign_on_high_risk"] == 0


# ---------------------------------------------------------------------------
# Risk analysis and explanations
# ---------------------------------------------------------------------------


def test_risk_analyzer_emits_advisory_node_and_relationship_risk(
    dataset: SyntheticGraphDataset,
    extractor: GraphFeatureExtractor,
    trained: GraphTrainingResult,
    tmp_path,
) -> None:
    directory = tmp_path / "artifact"
    save_graph_artifact(
        directory,
        trained,
        model_id="gcn-test",
        model_version="1.0.0",
        dataset_summary={"source": "synthetic"},
        limitations=("Synthetic only.",),
    )
    train_graphs = [
        snapshot.graph for snapshot in dataset.snapshots(split="train")
    ]
    scorer = GraphAnomalyScorer.fit(train_graphs, extractor=extractor)
    analyzer = GraphRiskAnalyzer.from_artifact(
        directory, anomaly_scorer=scorer, min_confidence=0.0
    )
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    report = analyzer.assess_graph(graph)
    assert report.advisory_only is True
    assert report.authorization_effect == ADVISORY_EFFECT
    assert len(report.nodes) == len(graph.nodes)
    assert len(report.relationships) == len(graph.edges)
    assert report.nodes[0].risk_score >= report.nodes[-1].risk_score
    for node in report.nodes:
        assert 0.0 <= node.risk_score <= 1.0
        assert node.advisory_only is True
        assert "not proof" in node.explanation
    for relationship in report.relationships:
        assert 0.0 <= relationship.risk_score <= 1.0
        assert relationship.contributors
    assert any(node.contributors for node in report.nodes)
    visualization = analyzer.visualization(graph, max_nodes=25)
    assert visualization["advisory_only"] is True
    assert len(visualization["nodes"]) == 25


def test_minimum_confidence_produces_unknown_risk_label(
    dataset: SyntheticGraphDataset,
    extractor: GraphFeatureExtractor,
    trained: GraphTrainingResult,
    tmp_path,
) -> None:
    directory = tmp_path / "artifact"
    save_graph_artifact(
        directory,
        trained,
        model_id="gcn-test",
        model_version="1.0.0",
        dataset_summary={"source": "synthetic"},
        limitations=("Synthetic only.",),
    )
    analyzer = GraphRiskAnalyzer.from_artifact(directory, min_confidence=1.0)
    graph = dataset.snapshots(split="test", final_only=True)[0].graph
    report = analyzer.assess_graph(graph)
    assert all(node.risk_label == "UNKNOWN" for node in report.nodes)
    with pytest.raises(ValidationError):
        NodeRiskAssessment(
            node_id="node-1",
            node_type=NodeType.AI_AGENT,
            risk_score=0.4,
            risk_label="SUSPICIOUS",
            confidence=0.5,
            probabilities={"BENIGN": 0.4},
            uncertainty=0.2,
            uncertainty_tier="low",
            anomaly_score=0.1,
            contributors=(),
            neighbor_influence=(),
            explanation="x",
            advisory_only=False,
        )


def test_advisory_boundary_forbids_permission_changes() -> None:
    boundary = advisory_boundary()
    assert boundary["advisory_only"] is True
    assert boundary["authorization_effect"] == ADVISORY_EFFECT
    prohibited = " ".join(boundary["prohibited_uses"]).lower()
    assert "permission" in prohibited
    assert "blocking" in prohibited


# ---------------------------------------------------------------------------
# Leakage audit and comparative experiment
# ---------------------------------------------------------------------------


def test_leakage_audit_detects_evaluation_wide_feature_fitting(
    dataset: SyntheticGraphDataset, extractor: GraphFeatureExtractor
) -> None:
    clean = audit_graph_dataset(dataset, extractor)
    assert clean.valid, clean.issues
    assert clean.train_only_feature_fit is True
    assert clean.organization_disjoint is True
    assert clean.selection_uses_validation_only is True
    assert clean.synthetic_only is True
    leaky = GraphFeatureExtractor.fit(
        [snapshot.graph for snapshot in dataset.snapshots()], mode="full"
    )
    contaminated = audit_graph_dataset(dataset, leaky)
    assert contaminated.valid is False
    assert contaminated.train_only_feature_fit is False


def test_leakage_audit_rejects_inconsistent_validity_claims() -> None:
    clean_checks: dict[str, object] = {
        "organization_disjoint": True,
        "node_id_disjoint": True,
        "edge_id_disjoint": True,
        "temporal_monotonic": True,
        "no_future_records": True,
        "labels_outside_graph": True,
        "train_only_feature_fit": True,
        "selection_uses_validation_only": True,
        "synthetic_only": True,
        "issues": (),
    }
    clean = GraphLeakageAudit(valid=True, **clean_checks)
    assert clean.valid is True

    with pytest.raises(ValidationError):
        GraphLeakageAudit(
            valid=True,
            **{**clean_checks, "issues": ("node overlap",)},
        )
    with pytest.raises(ValidationError):
        GraphLeakageAudit(
            valid=True,
            **{**clean_checks, "synthetic_only": False},
        )
    with pytest.raises(ValidationError):
        GraphLeakageAudit(
            valid=True,
            **{**clean_checks, "selection_uses_validation_only": False},
        )
    with pytest.raises(ValidationError):
        GraphLeakageAudit(valid=False, **clean_checks)


def test_experiment_selects_on_validation_and_records_test_descriptively(
    tmp_path,
) -> None:
    config = GraphExperimentConfig(
        experiment_id="graph-test",
        dataset=SyntheticDatasetConfig(
            train_organizations=2,
            validation_organizations=1,
            test_organizations=1,
            snapshots_per_organization=2,
            duration_days=10,
        ),
        models=(
            GraphModelConfig(
                model_id="gcn-test", architecture="gcn", epochs=2, patience=2
            ),
        ),
        non_graph_model=FeatureOnlyMlpConfig(
            model_id="mlp-test", epochs=2, patience=2
        ),
    )
    run_dir, result = run_graph_experiment(
        config, output_dir=tmp_path / "runs", run_id="graph-test"
    )
    assert result.leakage_audit.valid is True
    assert result.selected_candidate in result.validation_ranking
    assert len(result.candidates) == 4
    families = {candidate.family for candidate in result.candidates}
    assert families == {
        "gnn",
        "non_graph_mlp",
        "graph_statistical",
        "degree_heuristic",
    }
    validation_scores = [
        result.candidate(candidate_id).validation["macro_f1"]
        for candidate_id in result.validation_ranking
    ]
    assert validation_scores == sorted(validation_scores, reverse=True)
    selection_bytes = (run_dir / "selection.json").read_bytes()
    assert result.selection_hash == (
        "sha256:" + hashlib.sha256(selection_bytes).hexdigest()
    )
    assert (run_dir / "selection.lock").read_text().strip() == result.selection_hash
    for name in (
        "report.md",
        "leaderboard.md",
        "run.json",
        "leakage_audit.json",
        "predictions.jsonl",
    ):
        assert (run_dir / name).exists()
    report_text = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "Advisory research only" in report_text
    assert "Selection used validation metrics only" in report_text
    for candidate in result.candidates:
        assert "macro_f1" in candidate.test
        assert candidate.test["support"] > 0
