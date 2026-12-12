"""Phase 3 adaptive-learning QA: drift statistics, drift events, threshold
recommendations, candidate validation, approval-gated promotion/rollback,
version history — and the invariant that adaptive learning can never modify
approved security policies or production models autonomously.
"""
from __future__ import annotations

from uuid import uuid4

import numpy as np
import pytest

from ml_engine.adaptive_learning.adaptive_threshold import (
    AdaptiveThresholdController,
    ThresholdError,
    ThresholdGuardrails,
    ThresholdStatus,
)
from ml_engine.adaptive_learning.drift_detector import (
    DriftConclusion,
    DriftError,
    DriftMonitor,
    InMemoryDriftEventBus,
    jensen_shannon_divergence_value,
    kolmogorov_smirnov_value,
    population_stability_index_value,
)
from ml_engine.adaptive_learning.model_update import (
    ApprovalDecision,
    ApprovalDecisionKind,
    ApprovalRole,
    ApprovalTargetKind,
    DatasetPurpose,
    DenyAllApprovalGateway,
    LifecycleError,
    PromotionDenied,
    UpdateTrigger,
)
from ml_engine.adaptive_learning.rollback_manager import (
    RollbackDenied,
    RollbackManager,
    RollbackPolicy,
)
from ml_engine.tests.test_adaptive_learning import (
    _controller,
    _degraded_performance,
    _history_with_two_champions,
    _monitor_config,
    _observation,
    _separable_dataset,
    _threshold_data,
)
from ml_engine.training.schema import sha256_bytes

pytestmark = [pytest.mark.unit]


class TestDistributionStatistics:
    def test_psi_identical_distributions_near_zero(self):
        rng = np.random.default_rng(0)
        data = rng.normal(0.0, 1.0, 500)
        psi, contributions, edges = population_stability_index_value(
            data[:250], data[250:], bins=10)
        assert psi < 0.1
        assert len(contributions) == len(edges) - 1

    def test_psi_detects_large_shift(self):
        rng = np.random.default_rng(1)
        reference = rng.normal(0.0, 1.0, 400)
        shifted = rng.normal(4.0, 1.0, 400)
        psi, _, _ = population_stability_index_value(reference, shifted)
        assert psi > 0.5

    def test_js_divergence_bounds_and_identity(self):
        assert jensen_shannon_divergence_value([0.5] * 20,
                                               [0.5] * 20) < 1e-9
        far = jensen_shannon_divergence_value(
            [0.0] * 19 + [1.0], [1.0] + [0.0] * 19)
        assert 0.0 <= far <= 1.0

    def test_ks_detects_shift_and_is_bounded(self):
        stat, pvalue = kolmogorov_smirnov_value(
            list(np.linspace(0, 1, 100)),
            list(np.linspace(0.5, 1.5, 100)))
        assert 0.0 <= stat <= 1.0
        assert 0.0 <= pvalue <= 1.0
        same_stat, _same_p = kolmogorov_smirnov_value(
            [0.1, 0.2, 0.3], [0.1, 0.2, 0.3])
        assert same_stat == pytest.approx(0.0)

    def test_empty_samples_rejected(self):
        with pytest.raises(DriftError):
            population_stability_index_value([], [1.0])
        with pytest.raises(DriftError):
            jensen_shannon_divergence_value([1.0], [])
        with pytest.raises(DriftError):
            kolmogorov_smirnov_value([], [1.0])


class TestDriftMonitorAndEvents:
    def test_insufficient_evidence_never_confirms_drift(self):
        monitor = DriftMonitor(
            organization_id=uuid4(), model_id="qa-m",
            config=_monitor_config())
        for i in range(10):
            monitor.observe(_observation(
                i, feature=0.0, predicted="A", truth="A",
                truth_probability=0.9))
        report = monitor.evaluate(publish=False)
        assert report.conclusion is DriftConclusion.INSUFFICIENT_EVIDENCE
        assert report.confirmed_concept_drift is False

    def test_drift_event_envelope_is_advisory_and_minimized(self):
        bus = InMemoryDriftEventBus()
        monitor = DriftMonitor(
            organization_id=uuid4(), model_id="qa-m",
            config=_monitor_config(), publisher=bus)
        for i in range(10):
            monitor.observe(_observation(
                i, feature=0.0, predicted="A", truth="A",
                truth_probability=0.9))
        report = monitor.evaluate(publish=True)
        assert report.event_id is not None or bus.events == []
        for event in bus.events:
            assert event.kind == "ml.drift.detected"
            assert event.advisory is True
            assert event.authorization_effect == "none"
            # Event carries only bounded stats — no raw records.
            dumped = event.model_dump()
            assert "features" not in dumped or not dumped["features"]

    def test_event_publisher_failure_does_not_crash_monitor(self):
        class _Boom:
            def publish(self, event):
                raise RuntimeError("bus down")

        monitor = DriftMonitor(
            organization_id=uuid4(), model_id="qa-m",
            config=_monitor_config(), publisher=_Boom())
        for i in range(10):
            monitor.observe(_observation(
                i, feature=0.0, predicted="A", truth="A",
                truth_probability=0.9))
        # evaluate may or may not publish on insufficient evidence; either
        # way the monitor must remain usable.
        monitor.evaluate(publish=True)
        assert monitor.last_report is not None


class TestThresholdRecommendations:
    def _controller(self, **guardrail_overrides):
        base = {"min_value": 0.10, "max_value": 0.90, "max_step": 0.40,
                    "min_samples": 200, "min_windows_between_updates": 0}
        base.update(guardrail_overrides)
        guardrails = ThresholdGuardrails(**base)
        return AdaptiveThresholdController(
            threshold_name="qa_threshold", initial_value=0.5,
            guardrails=guardrails)

    def test_recommend_never_auto_applies(self):
        scores, labels = _threshold_data()
        controller = self._controller()
        rec = controller.recommend(scores, labels, requested_by="analyst")
        assert rec.applied is False
        assert rec.requires_human_approval is True
        assert rec.affects_authorization is False
        assert rec.authorization_effect == "none"
        assert controller.current_value == pytest.approx(0.5)

    def test_small_sample_blocked(self):
        scores, labels = _threshold_data(n=50)
        controller = self._controller(min_samples=200)
        rec = controller.recommend(scores, labels, requested_by="a")
        assert rec.status is ThresholdStatus.BLOCKED
        assert any("sample size" in v for v in rec.violations)

    def test_apply_requires_bound_independent_approval(self):
        scores, labels = _threshold_data()
        controller = self._controller()
        rec = controller.recommend(scores, labels, requested_by="analyst")
        if rec.status is not ThresholdStatus.PROPOSED:
            pytest.skip("no proposable change on this draw")
        # Wrong content hash.
        bad = ApprovalDecision(
            request_id=uuid4(),
            target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
            content_hash=sha256_bytes(b"other"),
            approver_id="reviewer",
            approver_role=ApprovalRole.SECURITY_REVIEWER,
            decision=ApprovalDecisionKind.APPROVED,
            rationale="Looks fine to me.")
        with pytest.raises(ThresholdError):
            controller.apply(rec, decision=bad, applied_by="reviewer")
        # Self approval.
        self_ap = ApprovalDecision(
            request_id=uuid4(),
            target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
            content_hash=rec.digest(),
            approver_id="analyst",
            approver_role=ApprovalRole.SECURITY_REVIEWER,
            decision=ApprovalDecisionKind.APPROVED,
            rationale="I approve my own change.")
        with pytest.raises(ThresholdError):
            controller.apply(rec, decision=self_ap, applied_by="analyst")
        # Rejected decision cannot apply.
        rejected = ApprovalDecision(
            request_id=uuid4(),
            target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
            content_hash=rec.digest(),
            approver_id="reviewer",
            approver_role=ApprovalRole.SECURITY_REVIEWER,
            decision=ApprovalDecisionKind.REJECTED,
            rationale="Not acceptable as proposed.")
        with pytest.raises(ThresholdError):
            controller.apply(rec, decision=rejected, applied_by="reviewer")
        assert controller.current_value == pytest.approx(0.5)

    def test_snapshot_declares_no_authorization_effect(self):
        controller = self._controller()
        snap = controller.snapshot()
        assert snap["affects_authorization"] is False
        assert snap["requires_human_approval"] is True


class TestModelUpdateLifecycle:
    def test_deny_all_gateway_blocks_promotion(self):
        controller = _controller(DenyAllApprovalGateway())
        controller.start_cycle(
            trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
        controller.train_candidate(_separable_dataset(
            purpose=DatasetPurpose.TRAINING))
        controller.evaluate_candidate(_separable_dataset(
            purpose=DatasetPurpose.EVALUATION, seed=22,
            group_prefix="e"))
        # The deny-all gateway cannot produce an approval, so promotion
        # must fail closed even if a request was submitted.
        try:
            controller.request_approval(requested_by="operator")
        except PromotionDenied:
            pass
        with pytest.raises(PromotionDenied):
            controller.promote(promoted_by="operator")

    def test_training_requires_confirmed_drift_for_drift_trigger(self):
        controller = _controller(DenyAllApprovalGateway())
        with pytest.raises(LifecycleError) as err:
            controller.start_cycle(
                trigger=UpdateTrigger.CONFIRMED_CONCEPT_DRIFT,
                requested_by="monitor")
        assert err.value.code == "drift_evidence_missing"

    def test_evaluation_contamination_rejected(self):
        controller = _controller(DenyAllApprovalGateway())
        dataset = _separable_dataset(purpose=DatasetPurpose.TRAINING)
        controller.start_cycle(
            trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
        controller.train_candidate(dataset)
        same_slice = dataset.model_copy(
            update={"purpose": DatasetPurpose.EVALUATION})
        with pytest.raises(LifecycleError) as err:
            controller.evaluate_candidate(same_slice)
        assert err.value.code == "evaluation_contamination"

    def test_history_chain_detects_tampering(self):
        from ml_engine.adaptive_learning.model_update import ModelHistoryStore
        history = ModelHistoryStore()
        history.add_candidate(
            model_id="m", version="0.1.0",
            artifact_hash=sha256_bytes(b"a"), parent_version=None)
        assert history.verify_chain() is True
        history.document.events[0] = history.document.events[0].model_copy(
            update={"detail": {"tampered": True}})
        with pytest.raises(LifecycleError):
            history.verify_chain()

    def test_rollback_requires_approval(self):
        history = _history_with_two_champions()
        manager = RollbackManager(history=history, policy=RollbackPolicy())
        decision = manager.evaluate(
            model_id="rb", performance=_degraded_performance())
        assert decision.allowed is True
        assert decision.required_approval is True
        with pytest.raises(RollbackDenied):
            manager.execute(decision, performed_by="operator")

    def test_adaptive_outputs_carry_no_authorization_fields(self):
        scores, labels = _threshold_data(n=100)
        controller = AdaptiveThresholdController(
            threshold_name="qa", initial_value=0.5,
            guardrails=ThresholdGuardrails(min_samples=200,
                                           min_windows_between_updates=0))
        rec = controller.recommend(scores, labels, requested_by="a")
        dumped = rec.model_dump()
        forbidden = {"permission", "grant", "policy", "authorize",
                     "access_token"}
        assert not (forbidden & set(dumped.keys()))
