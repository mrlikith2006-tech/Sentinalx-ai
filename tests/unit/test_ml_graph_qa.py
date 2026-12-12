"""Phase 3 graph-intelligence QA: construction, schema validation,
temporal snapshots, feature extraction, risk schemas, missing
relationship handling and the advisory invariant.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest
from pydantic import ValidationError

from ml_engine.graph_intelligence.graph_builder import (
    ADVISORY_EFFECT,
    EdgeType,
    GraphBuilder,
    GraphEdge,
    GraphFeatureError,
    GraphFeatureExtractor,
    GraphLeakageError,
    GraphNode,
    GraphSchemaError,
    NodeType,
    build_graph_from_records,
    build_temporal_sequence,
    compute_graph_statistics,
    validate_graph,
)
from ml_engine.graph_intelligence.graph_risk_analyzer import (
    GraphRiskAnalyzer,
)
from ml_engine.tests.test_graph_intelligence import (
    START,
    _agent,
    _small_dataset,
    _tool,
)

pytestmark = [pytest.mark.unit]


class TestGraphConstruction:
    def test_builder_produces_validated_advisory_graph(self):
        builder = GraphBuilder(
            organization_id="org-test", snapshot_id="snap-1",
            cutoff=START + timedelta(days=1))
        agent = builder.add_node(NodeType.AI_AGENT,
                                 attributes=_agent().attributes)
        tool = builder.add_node(NodeType.TOOL,
                                attributes=_tool().attributes)
        builder.add_edge(
            EdgeType.AGENT_TOOL, source_id=agent.node_id,
            target_id=tool.node_id, attributes={"frequency": 2})
        graph = builder.build()
        assert graph.advisory_only is True
        assert graph.authorization_effect == ADVISORY_EFFECT
        report = validate_graph(graph)
        assert report.valid
        assert compute_graph_statistics(graph).node_count == 2

    def test_duplicate_node_id_rejected(self):
        builder = GraphBuilder(
            organization_id="org-test", snapshot_id="snap-1", cutoff=START)
        first = builder.add_node(NodeType.AI_AGENT,
                                 attributes=_agent().attributes)
        with pytest.raises(GraphSchemaError):
            builder.add_node(NodeType.AI_AGENT,
                             node_id=first.node_id,
                             attributes=_agent().attributes)

    def test_edge_endpoint_must_exist_and_match_direction(self):
        builder = GraphBuilder(
            organization_id="org-test", snapshot_id="snap-1", cutoff=START)
        a = builder.add_node(NodeType.AI_AGENT,
                             attributes=_agent().attributes)
        t = builder.add_node(NodeType.TOOL,
                             attributes=_tool().attributes)
        with pytest.raises(GraphSchemaError):
            builder.add_edge(
                EdgeType.AGENT_TOOL, source_id=t.node_id,
                target_id=a.node_id, attributes={"frequency": 1})
        with pytest.raises(GraphSchemaError):
            builder.add_edge(
                EdgeType.AGENT_TOOL, source_id=a.node_id,
                target_id="ghost", attributes={"frequency": 1})

    def test_node_schema_rejects_ground_truth_leakage(self):
        for forbidden in ("risk_label", "ground_truth_target", "label"):
            with pytest.raises(ValidationError):
                GraphNode(
                    node_id="n1", node_type=NodeType.AI_AGENT,
                    organization_id="org", observed_at=START,
                    attributes={
                        "trust_tier": "high", "privilege_level": 0.1,
                        "external_identity": False,
                        "observed_activity": 0.2,
                        forbidden: "HIGH_RISK"})

    def test_edge_schema_validation(self):
        with pytest.raises(ValidationError):
            GraphEdge(
                edge_id="e1", edge_type=EdgeType.AGENT_TOOL,
                source_id="a", target_id="t", organization_id="org",
                observed_at=START,
                attributes={"frequency": -1})

    def test_build_from_records_validates(self):
        node = _agent()
        graph = build_graph_from_records(
            organization_id="org-test", snapshot_id="snap-1",
            cutoff=START + timedelta(days=1),
            nodes=[node], edges=[])
        assert graph.nodes[node.node_id].node_id == node.node_id


class TestTemporalSnapshots:
    def test_sequence_requires_strictly_increasing_cutoffs(self):
        nodes = [_agent()]
        edges = []
        with pytest.raises(GraphSchemaError):
            build_temporal_sequence(
                organization_id="org-test", nodes=nodes, edges=edges,
                cutoffs=[START, START])
        with pytest.raises(GraphSchemaError):
            build_temporal_sequence(
                organization_id="org-test", nodes=nodes, edges=edges,
                cutoffs=[])

    def test_sequence_at_returns_latest_past_snapshot(self):
        nodes = [_agent()]
        seq = build_temporal_sequence(
            organization_id="org-test", nodes=nodes, edges=[],
            cutoffs=[START, START + timedelta(days=1),
                     START + timedelta(days=2)])
        assert seq.latest().cutoff == START + timedelta(days=2)
        middle = seq.at(START + timedelta(days=1, hours=1))
        assert middle.cutoff == START + timedelta(days=1)
        with pytest.raises(GraphSchemaError):
            seq.at(START - timedelta(days=1))

    def test_cross_organization_leakage_rejected(self):
        foreign = GraphNode(
            node_id="foreign", node_type=NodeType.AI_AGENT,
            organization_id="org-OTHER", observed_at=START,
            attributes={"trust_tier": "high", "privilege_level": 0.1,
                        "external_identity": False,
                        "observed_activity": 0.2})
        with pytest.raises(GraphLeakageError):
            build_temporal_sequence(
                organization_id="org-test", nodes=[foreign], edges=[],
                cutoffs=[START])


class TestFeatureExtraction:
    @pytest.fixture(scope="class")
    def dataset(self):
        return _small_dataset(train=2, validation=1, test=1,
                              snapshots=1)

    @pytest.fixture(scope="class")
    def extractor(self, dataset):
        return GraphFeatureExtractor.fit(
            [s.graph for s in dataset.snapshots(split="train")],
            mode="full")

    def test_fit_requires_synthetic_graphs(self, dataset, extractor):
        assert extractor.node_dim > 0
        assert extractor.edge_dim > 0
        # Fit on empty raises.
        with pytest.raises(GraphFeatureError):
            GraphFeatureExtractor.fit([], mode="full")

    def test_transform_produces_fixed_width_features(self, dataset,
                                                     extractor):
        graph = dataset.snapshots(split="test")[0].graph
        features = extractor.transform(graph)
        assert features.node_matrix.shape[1] == extractor.node_dim
        assert features.edge_matrix.shape[1] == extractor.edge_dim
        assert np.isfinite(features.node_matrix).all()

    def test_missing_relationships_handled(self, dataset, extractor):
        # Isolated node graph: no edges at all.
        builder = GraphBuilder(
            organization_id="org-test", snapshot_id="iso", cutoff=START)
        builder.add_node(NodeType.AI_AGENT, attributes=_agent().attributes)
        graph = builder.build()
        features = extractor.transform(graph)
        assert features.node_matrix.shape[0] == 1
        assert features.edge_matrix.shape[0] == 0


class TestRiskAssessment:
    @pytest.fixture(scope="class")
    def analyzer(self):
        from ml_engine.graph_intelligence.graph_risk_analyzer import (
            GraphAnomalyScorer,
        )
        dataset = _small_dataset(train=2, validation=1, test=1,
                                 snapshots=1)
        train_graphs = [
            s.graph for s in dataset.snapshots(split="train")]
        extractor = GraphFeatureExtractor.fit(train_graphs, mode="full")
        scorer = GraphAnomalyScorer.fit(train_graphs, extractor=extractor)
        return GraphRiskAnalyzer(anomaly_scorer=scorer, explain=False)

    @pytest.fixture(scope="class")
    def graph(self):
        return build_graph_from_records(
            organization_id="org-test", snapshot_id="s1", cutoff=START,
            nodes=[_agent(), _tool()], edges=[])

    def test_analyzer_without_model_fails_closed(self):
        from ml_engine.graph_intelligence.graph_risk_analyzer import (
            GraphRiskError,
        )
        bare = GraphRiskAnalyzer(explain=False)
        graph = build_graph_from_records(
            organization_id="org-test", snapshot_id="s1", cutoff=START,
            nodes=[_agent()], edges=[])
        with pytest.raises(GraphRiskError):
            bare.assess_graph(graph)

    def test_non_synthetic_graph_rejected(self, analyzer):
        from ml_engine.graph_intelligence.graph_risk_analyzer import (
            GraphRiskError,
        )
        graph = build_graph_from_records(
            organization_id="org-test", snapshot_id="s1", cutoff=START,
            nodes=[_agent()], edges=[])
        real = graph.model_copy(update={"synthetic": False})
        with pytest.raises(GraphRiskError):
            analyzer.assess_graph(real)

    def test_report_is_advisory_with_per_node_assessments(
            self, analyzer, graph):
        report = analyzer.assess_graph(graph)
        assert report.advisory_only is True
        assert report.authorization_effect == ADVISORY_EFFECT
        assert report.nodes  # one assessment per node
        for node in report.nodes:
            assert node.advisory_only is True
            assert node.risk_label in (
                "BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN")

    def test_report_rejects_non_advisory_flag(self, analyzer, graph):
        from pydantic import ValidationError as VE
        report = analyzer.assess_graph(graph)
        payload = report.model_dump()
        payload["advisory_only"] = False
        with pytest.raises(VE):
            type(report).model_validate(payload)

    def test_summary_reports_counts_and_anomaly(self, analyzer, graph):
        report = analyzer.assess_graph(graph)
        summary = report.summary()
        assert summary["node_count"] == 2
        assert summary["advisory_only"] is True
        assert "graph_anomaly_score" in summary
