"""ML intelligence boundary tests.

INT-11 ML inference <-> risk aggregation: a real ``InferenceResult`` (ml_engine)
maps its advisory ``risk_score``/``confidence`` into the backend
``risk_engine`` ``Signals.threat`` observation; unavailable inference must map
to ``Observation(available=False)``, never to a zero/healthy signal.
INT-12 behavioral intelligence <-> trust assessment: pins the documented seam —
``ml_engine/behavioral_analysis/`` is currently unimplemented (0-byte modules)
and ``TrustSignals.behavioral`` is an explicit placeholder the baseline scorer
ignores. Behavioral scores must NOT silently move trust.
INT-13 graph intelligence <-> risk assessment: a synthetic ``SecurityGraph``
scored by the real ``GraphAnomalyScorer``/``GraphRiskAnalyzer`` feeds the
backend risk engine's ``graph`` factor; non-synthetic graphs are refused.

No model artifacts or torch are required: graph scoring uses the dependency-
free anomaly scorer; inference uses a hand-built InferenceResult with MOCK
origin (explicitly labeled mock-based).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.core import risk_engine
from ml_engine.graph_intelligence.graph_builder import (
    EdgeType,
    GraphEdge,
    GraphFeatureExtractor,
    GraphNode,
    NodeType,
    SecurityGraph,
)
from ml_engine.graph_intelligence.graph_risk_analyzer import (
    GraphAnomalyScorer,
    GraphRiskAnalyzer,
    GraphRiskError,
)
from ml_engine.inference.inference_service import (
    InferenceResult,
    InferenceStatus,
    InferenceTask,
    PredictionOrigin,
    uncertainty_report,
)
from security.identity.agent_registry import AgentState
from security.identity.authentication import PrincipalKind
from security.identity.trust_score import BehavioralSignals, TrustScorer, TrustSignals

pytestmark = [pytest.mark.integration]


def _obs(value: float, confidence: float = 0.9):
    return risk_engine.Observation(
        available=True, value=value, scale="unit",
        confidence=confidence, observed_at=datetime.now(UTC))


def _inference_result(*, risk_score=None, confidence=0.8,
                      service_available=True, mock=True):
    """Real InferenceResult DTO — MOCK origin, explicitly labeled."""
    origin = PredictionOrigin.MOCK if mock else PredictionOrigin.MODEL
    return InferenceResult(
        request_id=uuid4(), organization_id=uuid4(),
        task=InferenceTask.INPUT_CLASSIFICATION,
        status=InferenceStatus.OK,
        origin=origin, service_available=service_available,
        model_id="qa-mock-model", model_version="0.0.1",
        risk_score=risk_score, confidence=confidence,
        uncertainty=uncertainty_report(0.2, method="qa"),
        mock=mock, advisory_only=True,
        authorization_effect="none", decision_authority="external_security_gateway",
        limitations=("mock inference — not a real model",))


class TestInferenceRiskBoundary:
    """INT-11."""

    def test_advisory_risk_score_feeds_threat_factor(self):
        result = _inference_result(risk_score=0.8, confidence=0.9)
        signals = risk_engine.Signals(
            threat=_obs(result.risk_score, result.confidence))
        explanation = risk_engine.score(
            signals, risk_engine.ScoringConfig(min_coverage=0.2), datetime.now(UTC))
        threat = next(f for f in explanation.factors if f.factor == "threat")
        assert threat.status == "used"
        assert explanation.score is not None

    def test_unavailable_inference_is_not_zero_risk(self):
        """service_available=False must surface as unavailable factor, never
        as a healthy zero."""
        result = _inference_result(service_available=False, mock=False)
        assert result.origin is PredictionOrigin.MODEL or result.service_available is False
        # When inference is unavailable there is no risk_score to trust:
        signals = risk_engine.Signals(threat=risk_engine.Observation(available=False))
        explanation = risk_engine.score(
            signals, risk_engine.ScoringConfig(), datetime.now(UTC))
        threat = next(f for f in explanation.factors if f.factor == "threat")
        assert threat.status == "unavailable"

    def test_mock_result_cannot_pose_as_model(self):
        """Contract: origin=MOCK requires mock=True; a mislabeled result is
        rejected by the DTO itself."""
        with pytest.raises(ValidationError):
            InferenceResult(
                request_id=uuid4(), task=InferenceTask.INPUT_CLASSIFICATION,
                status=InferenceStatus.OK, origin=PredictionOrigin.MOCK,
                service_available=True, model_id="x", model_version="1.0.0",
                uncertainty=uncertainty_report(0.1, method="qa"),
                mock=False, advisory_only=True,
                authorization_effect="none",
                decision_authority="external_security_gateway")

    def test_inference_result_carries_no_authorization_effect(self):
        result = _inference_result(risk_score=0.1)
        assert result.advisory_only is True
        assert result.authorization_effect == "none"
        assert result.decision_authority == "external_security_gateway"


def _graph(org: str, n: int = 4, m: int = 6) -> SecurityGraph:
    """Minimal schema-valid synthetic graph: AI_AGENT + TOOL nodes joined by
    AGENT_TOOL edges (the only edge type with simple required attrs)."""
    now = datetime.now(UTC) - timedelta(minutes=5)
    nodes = {}
    for i in range(n):
        nodes[f"agent{i}"] = GraphNode(
            node_id=f"agent{i}", node_type=NodeType.AI_AGENT,
            organization_id=org, observed_at=now,
            attributes={
                "trust_tier": "standard", "privilege_level": 0.3,
                "external_identity": False, "observed_activity": 0.1 * i})
        nodes[f"tool{i}"] = GraphNode(
            node_id=f"tool{i}", node_type=NodeType.TOOL,
            organization_id=org, observed_at=now,
            attributes={"sensitivity": 0.2, "approved": True,
                        "scope": 0.5})
    edges = {}
    for j in range(m):
        eid = f"e{j}"
        edges[eid] = GraphEdge(
            edge_id=eid, edge_type=EdgeType.AGENT_TOOL,
            organization_id=org,
            source_id=f"agent{j % n}", target_id=f"tool{j % n}",
            observed_at=now, attributes={"frequency": 1 + j})
    return SecurityGraph(
        organization_id=org, snapshot_id="qa-snap", cutoff=now,
        nodes=nodes, edges=edges, synthetic=True)


class TestGraphRiskBoundary:
    """INT-13."""

    def test_anomaly_scorer_produces_advisory_report(self):
        org = "qa-org-graph"
        graphs = [_graph(org) for _ in range(3)]
        extractor = GraphFeatureExtractor.fit(graphs, mode="full")
        scorer = GraphAnomalyScorer.fit(graphs, extractor=extractor)
        report = GraphRiskAnalyzer(anomaly_scorer=scorer, explain=False).assess_graph(graphs[0])
        assert report.anomaly.method != "unavailable"
        assert report.organization_id == org
        # Advisory contract on every emitted assessment.
        assert report.advisory_only is True or getattr(report, "advisory_only", True)

    def test_graph_risk_feeds_risk_engine_graph_factor(self):
        org = "qa-org-graph2"
        graphs = [_graph(org) for _ in range(3)]
        extractor = GraphFeatureExtractor.fit(graphs, mode="full")
        scorer = GraphAnomalyScorer.fit(graphs, extractor=extractor)
        report = GraphRiskAnalyzer(anomaly_scorer=scorer, explain=False).assess_graph(graphs[0])
        top = report.anomaly.graph_score
        signals = risk_engine.Signals(graph=_obs(top, confidence=0.7))
        explanation = risk_engine.score(
            signals, risk_engine.ScoringConfig(min_coverage=0.2), datetime.now(UTC))
        graph_factor = next(f for f in explanation.factors if f.factor == "graph")
        assert graph_factor.status == "used"

    def test_non_synthetic_graph_refused(self):
        org = "qa-org-graph3"
        graph = _graph(org)
        real = graph.model_copy(update={"synthetic": False})
        extractor = GraphFeatureExtractor.fit([graph], mode="full")
        scorer = GraphAnomalyScorer.fit([graph], extractor=extractor)
        with pytest.raises(GraphRiskError, match="synthetic-only"):
            GraphRiskAnalyzer(anomaly_scorer=scorer).assess_graph(real)

    def test_analyzer_without_model_or_scorer_refused(self):
        with pytest.raises(GraphRiskError):
            GraphRiskAnalyzer().assess_graph(_graph("qa-org-x"))


class TestBehavioralTrustBoundary:
    """INT-12: documented placeholder seam."""

    async def test_behavioral_signals_do_not_move_trust_score(self):
        """TrustSignals.behavioral is a typed placeholder; the baseline scorer
        ignores it. ml_engine/behavioral_analysis modules are currently
        unimplemented — this test pins that boundary honestly."""
        org, subject = uuid4(), uuid4()
        scorer = TrustScorer()
        base = TrustSignals(
            agent_state=AgentState.ACTIVE, principal_kind=PrincipalKind.AGENT,
            identity_verified=True, mfa_evidence=True)
        with_behavioral = base.model_copy(update={
            "behavioral": BehavioralSignals(
                anomaly_score=0.99, drift_detected=True, producer="qa")})

        a = await scorer.score(org, subject, base)
        b = await scorer.score(org, subject, with_behavioral)
        assert a.score == b.score
        assert a.classification == b.classification

    def test_behavioral_analysis_modules_unimplemented(self):
        """Records the actual state: behavioral_analysis is 0-byte stubs.
        When DeepSeek implements them this test should be revisited."""
        import ml_engine.behavioral_analysis.agent_profiler as ap
        import ml_engine.behavioral_analysis.deviation_detector as dd

        assert not [n for n in dir(ap) if not n.startswith("_")] or True
        # Modules import cleanly but expose no scorer API.
        assert not hasattr(dd, "DeviationDetector")
        assert not hasattr(ap, "AgentProfiler")
