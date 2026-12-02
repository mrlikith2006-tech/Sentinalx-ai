"""Tests for the advisory adaptive-learning framework.

These tests verify mechanics and safety boundaries: detection shapes, the
statistical/concept-drift distinction, approval binding, separation of duty,
rollback provenance, history integrity and experiment determinism. They do not
claim production drift performance.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from ml_engine.adaptive_learning.adaptive_threshold import (
    AdaptiveThresholdController,
    ThresholdError,
    ThresholdGuardrails,
    ThresholdObjective,
    ThresholdStatus,
)
from ml_engine.adaptive_learning.drift_detector import (
    AdwinConfig,
    AdwinDetector,
    DriftConclusion,
    DriftError,
    DriftMonitor,
    DriftTestMethod,
    DriftThresholds,
    InMemoryDriftEventBus,
    KsConfig,
    MonitoringConfig,
    Observation,
    PageHinkleyConfig,
    PageHinkleyDetector,
    PerformanceConfig,
    PerformanceSnapshot,
    PsiConfig,
    jensen_shannon,
    kolmogorov_smirnov,
    population_stability_index,
)
from ml_engine.adaptive_learning.experiment import (
    ExperimentConfig,
    Scenario,
    generate_stream,
    run_experiment,
)
from ml_engine.adaptive_learning.model_update import (
    ApprovalDecision,
    ApprovalDecisionKind,
    ApprovalRole,
    ApprovalTargetKind,
    DatasetPurpose,
    DenyAllApprovalGateway,
    EvaluationPolicy,
    InMemoryApprovalQueue,
    LabeledExample,
    LifecycleError,
    LifecycleStage,
    LogisticCandidateTrainer,
    ModelHistoryStore,
    ModelUpdateController,
    PromotionDenied,
    TrainerConfig,
    TrainingDataset,
    UpdateTrigger,
)
from ml_engine.adaptive_learning.rollback_manager import (
    RollbackDenied,
    RollbackManager,
    RollbackPolicy,
    RollbackReason,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

BASE = datetime(2026, 1, 1, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Distribution statistics
# ---------------------------------------------------------------------------


def test_batch_tests_ignore_identical_samples_and_detect_shift():
    rng = np.random.default_rng(1)
    reference = rng.normal(0.0, 1.0, 400)
    same = rng.normal(0.0, 1.0, 400)
    shifted = rng.normal(2.5, 1.0, 400)
    ks_same = kolmogorov_smirnov(reference, same, config=KsConfig(alpha=0.01))
    psi_same = population_stability_index(reference, same, config=PsiConfig())
    js_same = jensen_shannon(reference, same)
    assert not ks_same.drift
    assert not psi_same.drift
    assert not js_same.drift
    assert ks_same.method is DriftTestMethod.KOLMOGOROV_SMIRNOV
    assert psi_same.method is DriftTestMethod.POPULATION_STABILITY_INDEX
    for result in (
        kolmogorov_smirnov(reference, shifted),
        population_stability_index(reference, shifted),
        jensen_shannon(reference, shifted),
    ):
        assert result.drift, result.method


def test_adwin_rejects_unbounded_values_and_detects_unit_scale_step():
    detector = AdwinDetector(AdwinConfig(delta=0.002, min_subwindow=15, max_window=300))
    with pytest.raises(DriftError):
        detector.update(1.5)
    rng = np.random.default_rng(3)
    for _ in range(200):
        detector.update(float(np.clip(rng.normal(0.25, 0.05), 0.0, 1.0)))
    assert detector.last_detection_index is None
    detected_at: int | None = None
    for index in range(240):
        state = detector.update(float(np.clip(rng.normal(0.75, 0.05), 0.0, 1.0)))
        if state.drift_detected and detected_at is None:
            detected_at = index
    assert detected_at is not None and detected_at < 120


def test_page_hinkley_detects_sustained_mean_increase():
    detector = PageHinkleyDetector(
        PageHinkleyConfig(delta=0.005, threshold=30.0, alpha=0.999, direction="increase")
    )
    rng = np.random.default_rng(5)
    for _ in range(200):
        detector.update(float(rng.normal(0.2, 0.05)))
    assert detector.last_detection_index is None
    for _ in range(300):
        detector.update(float(rng.normal(0.7, 0.05)))
    assert detector.last_detection_index is not None


# ---------------------------------------------------------------------------
# Monitoring and the drift distinction
# ---------------------------------------------------------------------------


def _observation(
    index: int,
    *,
    feature: float,
    predicted: str,
    truth: str,
    truth_probability: float,
    confidence: float = 0.9,
) -> Observation:
    return Observation(
        record_id=f"r-{index:05d}",
        observed_at=BASE + timedelta(seconds=index),
        features={"f0": feature},
        predicted_label=predicted,
        confidence=confidence,
        ground_truth_label=truth,
        ground_truth_probability=truth_probability,
    )


def _monitor_config(**overrides) -> MonitoringConfig:
    payload = {
        "window_size": 120,
        "reference_size": 150,
        "min_samples": 100,
        "max_feature_drift_share": 0.5,
        "thresholds": DriftThresholds(
            performance=PerformanceConfig(
                min_samples=100,
                alpha=0.01,
                min_macro_f1_drop=0.05,
                min_accuracy_drop=0.05,
                min_true_label_probability_drop=0.10,
                confirmation_windows=2,
            )
        ),
    }
    payload.update(overrides)
    return MonitoringConfig(**payload)


def test_insufficient_window_reports_insufficient_evidence():
    monitor = DriftMonitor(organization_id=uuid4(), model_id="m1", config=_monitor_config())
    for index in range(10):
        monitor.observe(
            _observation(index, feature=0.0, predicted="A", truth="A", truth_probability=0.9)
        )
    report = monitor.evaluate(publish=False)
    assert report.conclusion is DriftConclusion.INSUFFICIENT_EVIDENCE
    assert report.confirmed_concept_drift is False
    assert report.event_id is None


def test_covariate_only_window_is_statistical_drift_not_concept_drift():
    rng = np.random.default_rng(11)
    monitor = DriftMonitor(
        organization_id=uuid4(), model_id="m2", config=_monitor_config()
    )
    monitor.calibrate(
        [
            _observation(
                index,
                feature=float(rng.normal(0.0, 1.0)),
                predicted="A",
                truth="A",
                truth_probability=0.92,
            )
            for index in range(150)
        ]
    )
    # Inputs move by five sigma; predictions, labels and confidence stay stable,
    # so no labelled degradation can confirm a changed input-to-outcome relation.
    for index in range(120):
        monitor.observe(
            _observation(
                200 + index,
                feature=float(5.0 + rng.normal(0.0, 1.0)),
                predicted="A",
                truth="A",
                truth_probability=0.92,
            )
        )
    report = monitor.evaluate(publish=False)
    assert report.conclusion is DriftConclusion.STATISTICAL_DATA_DRIFT
    assert report.confirmed_concept_drift is False
    assert any(item.drift for item in report.features)


def test_concept_drift_needs_labelled_conditional_evidence_and_persistence():
    monitor = DriftMonitor(
        organization_id=uuid4(), model_id="m3", config=_monitor_config()
    )
    monitor.calibrate(
        [
            _observation(index, feature=1.0, predicted="A", truth="A", truth_probability=0.9)
            for index in range(150)
        ]
    )
    # The model keeps predicting A while the truth is now B and the probability
    # mass on the true label collapses. Inputs and predictions do not move.
    for index in range(120):
        monitor.observe(
            _observation(
                300 + index,
                feature=1.0,
                predicted="A",
                truth="B",
                truth_probability=0.35,
            )
        )
    first = monitor.evaluate(publish=False)
    assert first.performance is not None
    assert first.performance.conditional_drift is True
    assert first.conclusion is DriftConclusion.UNCONFIRMED_MODEL_DEGRADATION
    for index in range(120):
        monitor.observe(
            _observation(
                500 + index,
                feature=1.0,
                predicted="A",
                truth="B",
                truth_probability=0.35,
            )
        )
    second = monitor.evaluate(publish=False)
    assert second.conclusion is DriftConclusion.CONFIRMED_CONCEPT_DRIFT
    assert second.confirmed_concept_drift is True
    assert second.performance is not None
    assert second.performance.degradation_streak >= 2


def test_degradation_without_conditional_evidence_does_not_confirm_concept_drift():
    monitor = DriftMonitor(
        organization_id=uuid4(), model_id="m4", config=_monitor_config()
    )
    monitor.calibrate(
        [
            _observation(index, feature=1.0, predicted="A", truth="A", truth_probability=0.9)
            for index in range(150)
        ]
    )
    # Accuracy drops but the model's confidence on the true label does not, so
    # the evidence is insufficient for a concept-drift claim.
    for round_index in range(3):
        for index in range(100):
            truth = "B" if index % 2 == 0 else "A"
            monitor.observe(
                _observation(
                    700 + round_index * 100 + index,
                    feature=1.0,
                    predicted="A",
                    truth=truth,
                    truth_probability=0.9,
                )
            )
        report = monitor.evaluate(publish=False)
    assert report.confirmed_concept_drift is False
    assert report.conclusion in (
        DriftConclusion.UNCONFIRMED_MODEL_DEGRADATION,
        DriftConclusion.STATISTICAL_DATA_DRIFT,
    )


def test_drift_event_is_bounded_and_advisory():
    bus = InMemoryDriftEventBus()
    rng = np.random.default_rng(13)
    monitor = DriftMonitor(
        organization_id=uuid4(),
        model_id="m5",
        config=_monitor_config(),
        publisher=bus,
    )
    monitor.calibrate(
        [
            _observation(
                index,
                feature=float(rng.normal(0.0, 1.0)),
                predicted="A",
                truth="A",
                truth_probability=0.92,
            )
            for index in range(150)
        ]
    )
    for index in range(120):
        monitor.observe(
            _observation(
                900 + index,
                feature=float(4.0 + rng.normal(0.0, 1.0)),
                predicted="A",
                truth="A",
                truth_probability=0.92,
            )
        )
    report = monitor.evaluate(publish=True)
    assert report.event_id is not None
    assert len(bus.events) == 1
    event = bus.events[0]
    assert event.kind == "ml.drift.detected"
    assert event.advisory is True
    assert event.authorization_effect == "none"
    payload = event.model_dump(mode="json")
    wire = event.model_dump_json()
    assert "features" not in payload
    assert "record_id" not in wire
    assert set(payload["evidence_counts"]) == {
        "tests",
        "drifted_tests",
        "features",
        "window_size",
    }
    assert str(event.organization_id) in wire


# ---------------------------------------------------------------------------
# Adaptive thresholds
# ---------------------------------------------------------------------------


def _threshold_data(n: int = 400, seed: int = 17) -> tuple[list[float], list[bool]]:
    rng = np.random.default_rng(seed)
    positives = np.clip(rng.normal(0.88, 0.05, n // 2), 0.0, 1.0)
    negatives = np.clip(rng.normal(0.45, 0.08, n - n // 2), 0.0, 1.0)
    scores = np.concatenate([positives, negatives])
    labels = np.array([True] * (n // 2) + [False] * (n - n // 2))
    order = rng.permutation(n)
    return scores[order].tolist(), labels[order].tolist()


def test_threshold_recommendation_respects_bounds_and_requires_approval():
    scores, labels = _threshold_data()
    controller = AdaptiveThresholdController(
        threshold_name="alert_threshold",
        initial_value=0.5,
        guardrails=ThresholdGuardrails(
            min_value=0.10,
            max_value=0.90,
            max_step=0.40,
            min_samples=200,
            objective=ThresholdObjective.MAXIMIZE_RECALL_AT_FPR_BUDGET,
            max_false_positive_rate=0.10,
            min_recall=0.80,
            min_windows_between_updates=2,
        ),
    )
    recommendation = controller.recommend(scores, labels, requested_by="analyst")
    assert recommendation.requires_human_approval is True
    assert recommendation.applied is False
    assert recommendation.affects_authorization is False
    assert recommendation.authorization_effect == "none"
    assert recommendation.status in (
        ThresholdStatus.PROPOSED,
        ThresholdStatus.NO_CHANGE,
        ThresholdStatus.BLOCKED,
    )
    assert 0.10 <= recommendation.proposed_value <= 0.90
    assert abs(recommendation.proposed_value - 0.5) <= 0.40 + 1e-9
    assert recommendation.sample_size == len(scores)


def test_threshold_rejects_small_samples_and_large_step():
    scores, labels = _threshold_data(n=100)
    controller = AdaptiveThresholdController(
        threshold_name="alert_threshold",
        initial_value=0.5,
        guardrails=ThresholdGuardrails(
            min_samples=200, max_step=0.05, min_windows_between_updates=0
        ),
    )
    recommendation = controller.recommend(scores, labels, requested_by="analyst")
    assert recommendation.status is ThresholdStatus.BLOCKED
    assert any("sample size" in item for item in recommendation.violations)


def test_threshold_apply_requires_a_matching_independent_decision():
    scores, labels = _threshold_data()
    requested_by = "analyst"
    controller = AdaptiveThresholdController(
        threshold_name="alert_threshold",
        initial_value=0.45,
        guardrails=ThresholdGuardrails(
            min_value=0.10,
            max_value=0.90,
            max_step=0.40,
            min_samples=200,
            min_windows_between_updates=0,
        ),
    )
    recommendation = controller.recommend(scores, labels, requested_by=requested_by)
    if recommendation.status is not ThresholdStatus.PROPOSED:
        pytest.skip("dataset did not produce a proposable change")
    wrong_hash = ApprovalDecision(
        request_id=uuid4(),
        target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
        content_hash=sha256_bytes(b"not-the-recommendation"),
        approver_id="reviewer",
        approver_role=ApprovalRole.SECURITY_REVIEWER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale="Looks fine to me.",
    )
    with pytest.raises(ThresholdError):
        controller.apply(recommendation, decision=wrong_hash, applied_by="reviewer")
    self_approval = ApprovalDecision(
        request_id=uuid4(),
        target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
        content_hash=recommendation.digest(),
        approver_id=requested_by,
        approver_role=ApprovalRole.SECURITY_REVIEWER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale="I approve my own change.",
    )
    with pytest.raises(ThresholdError):
        controller.apply(recommendation, decision=self_approval, applied_by=requested_by)
    approved = ApprovalDecision(
        request_id=uuid4(),
        target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
        content_hash=recommendation.digest(),
        approver_id="reviewer",
        approver_role=ApprovalRole.SECURITY_REVIEWER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale="Reviewed the operating point and approve.",
    )
    version = controller.apply(recommendation, decision=approved, applied_by="reviewer")
    assert version.value == recommendation.proposed_value
    assert controller.current_value == recommendation.proposed_value
    assert version.approved_by == "reviewer"


def test_threshold_cooldown_blocks_repeated_updates():
    scores, labels = _threshold_data()
    controller = AdaptiveThresholdController(
        threshold_name="alert_threshold",
        initial_value=0.5,
        guardrails=ThresholdGuardrails(
            min_samples=200, max_step=0.45, min_windows_between_updates=3
        ),
        current_window=0,
    )
    first = controller.recommend(scores, labels, requested_by="analyst", window=0)
    if first.status is not ThresholdStatus.PROPOSED:
        pytest.skip("dataset did not produce a proposable change")
    controller.apply(
        first,
        decision=ApprovalDecision(
            request_id=uuid4(),
            target_kind=ApprovalTargetKind.THRESHOLD_CHANGE,
            content_hash=first.digest(),
            approver_id="reviewer",
            approver_role=ApprovalRole.SECURITY_REVIEWER,
            decision=ApprovalDecisionKind.APPROVED,
            rationale="Approved first revision.",
        ),
        applied_by="reviewer",
    )
    shifted_scores = [max(0.0, value - 0.25) for value in scores]
    second = controller.recommend(
        shifted_scores, labels, requested_by="analyst", window=1
    )
    assert second.status is ThresholdStatus.BLOCKED
    assert any("cooldown" in item for item in second.violations)


# ---------------------------------------------------------------------------
# Controlled model lifecycle
# ---------------------------------------------------------------------------


def _separable_dataset(
    *,
    count: int = 60,
    purpose: DatasetPurpose,
    seed: int = 21,
    flip: bool = False,
    group_prefix: str = "g",
) -> TrainingDataset:
    rng = np.random.default_rng(seed)
    examples: list[LabeledExample] = []
    for index in range(count):
        label = "a" if index % 2 == 0 else "b"
        offset = 1.2 if label == "a" else -1.2
        if flip:
            label = "b" if label == "a" else "a"
        examples.append(
            LabeledExample(
                record_id=f"{group_prefix}-r{index:04d}",
                group_id=f"{group_prefix}-group-{index:04d}",
                observed_at=BASE + timedelta(seconds=index),
                features={
                    "f0": float(offset + rng.normal(0.0, 0.25)),
                    "f1": float(rng.normal(0.0, 0.25)),
                },
                label=label,
            )
        )
    return TrainingDataset(
        dataset_id=f"{group_prefix}-data",
        version="1.0.0",
        purpose=purpose,
        synthetic=True,
        examples=tuple(examples),
    )


def _controller(
    gateway,
    *,
    model_id: str = "test-model",
    history: ModelHistoryStore | None = None,
) -> ModelUpdateController:
    return ModelUpdateController(
        model_id=model_id,
        history=history or ModelHistoryStore(),
        trainer=LogisticCandidateTrainer(),
        approval_gateway=gateway,
        evaluation_policy=EvaluationPolicy(
            min_eval_samples=40,
            min_macro_f1_gain=0.0,
            require_significance=False,
        ),
        trainer_config=TrainerConfig(model_id=model_id, epochs=120),
    )


def test_training_requires_confirmed_concept_drift():
    gateway = InMemoryApprovalQueue()
    controller = _controller(gateway)
    with pytest.raises(LifecycleError) as error:
        controller.start_cycle(
            trigger=UpdateTrigger.CONFIRMED_CONCEPT_DRIFT, requested_by="monitor"
        )
    assert error.value.code == "drift_evidence_missing"


def test_promotion_is_denied_without_a_gateway_decision():
    gateway = DenyAllApprovalGateway()
    controller = _controller(gateway)
    controller.start_cycle(trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
    candidate = controller.train_candidate(
        _separable_dataset(purpose=DatasetPurpose.TRAINING)
    )
    controller.evaluate_candidate(
        _separable_dataset(purpose=DatasetPurpose.EVALUATION, seed=22, group_prefix="e")
    )
    controller.request_approval(requested_by="operator")
    with pytest.raises(PromotionDenied) as error:
        controller.promote(promoted_by="operator")
    assert error.value.code == "approval_missing"
    assert controller.stage is LifecycleStage.AWAITING_APPROVAL
    assert controller.history.champion("test-model") is None
    assert candidate.artifact_hash.startswith("sha256:")


def test_evaluation_rejects_training_slice_contamination():
    gateway = InMemoryApprovalQueue()
    controller = _controller(gateway)
    dataset = _separable_dataset(purpose=DatasetPurpose.TRAINING)
    controller.start_cycle(trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
    controller.train_candidate(dataset)
    same_slice = dataset.model_copy(update={"purpose": DatasetPurpose.EVALUATION})
    with pytest.raises(LifecycleError) as error:
        controller.evaluate_candidate(same_slice)
    assert error.value.code == "evaluation_contamination"
    shared = _separable_dataset(purpose=DatasetPurpose.EVALUATION, seed=99)
    with pytest.raises(LifecycleError) as shared_error:
        controller.evaluate_candidate(shared)
    assert shared_error.value.code == "evaluation_contamination"


def test_full_lifecycle_promotes_only_with_independent_approval():
    gateway = InMemoryApprovalQueue()
    history = ModelHistoryStore()
    controller = _controller(gateway, history=history)
    controller.start_cycle(trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
    candidate = controller.train_candidate(
        _separable_dataset(purpose=DatasetPurpose.TRAINING)
    )
    evaluation = controller.evaluate_candidate(
        _separable_dataset(purpose=DatasetPurpose.EVALUATION, seed=23, group_prefix="e")
    )
    assert evaluation.eligible is True
    request = controller.request_approval(requested_by="operator")
    with pytest.raises(PromotionDenied) as self_approval:
        gateway.record_decision(
            request_id=request.request_id,
            approver_id="operator",
            approver_role=ApprovalRole.ML_OWNER,
            decision=ApprovalDecisionKind.APPROVED,
            rationale="Self approval attempt.",
        )
    assert self_approval.value.code == "self_approval"
    with pytest.raises(PromotionDenied) as role_error:
        gateway.record_decision(
            request_id=request.request_id,
            approver_id="release-bot",
            approver_role=ApprovalRole.RELEASE_MANAGER,
            decision=ApprovalDecisionKind.APPROVED,
            rationale="Wrong role attempts approval.",
        )
    assert role_error.value.code == "approval_role_not_allowed"
    gateway.record_decision(
        request_id=request.request_id,
        approver_id="reviewer",
        approver_role=ApprovalRole.SECURITY_REVIEWER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale="Reviewed the evaluation and approve.",
    )
    promoted = controller.promote(promoted_by="reviewer")
    assert promoted.artifact_hash == candidate.artifact_hash
    assert controller.stage is LifecycleStage.PROMOTED
    champion = controller.history.champion("test-model")
    assert champion is not None and champion.version == candidate.version
    assert champion.approver_id == "reviewer"
    assert controller.history.verify_chain() is True
    audit = controller.audit()
    assert audit["advisory_only"] is True
    assert audit["authorization_effect"] == "none"


def test_history_hash_chain_detects_tampering():
    history = ModelHistoryStore()
    history.add_candidate(
        model_id="m",
        version="0.1.0",
        artifact_hash=sha256_bytes(b"a"),
        parent_version=None,
    )
    assert history.verify_chain() is True
    history.document.events[0] = history.document.events[0].model_copy(
        update={"detail": {"tampered": True}}
    )
    with pytest.raises(LifecycleError):
        history.verify_chain()


# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------


def _history_with_two_champions() -> ModelHistoryStore:
    history = ModelHistoryStore()
    for version, payload in (("0.1.0", b"first"), ("0.1.1", b"second")):
        history.add_candidate(
            model_id="rb",
            version=version,
            artifact_hash=sha256_bytes(payload),
            parent_version=None,
        )
        history.record_evaluation("rb", version, sha256_bytes(b"eval-" + payload))
        history.promote(
            "rb", version, approver_id="reviewer", request_id=uuid4()
        )
    return history


def _degraded_performance() -> PerformanceSnapshot:
    return PerformanceSnapshot(
        n_labeled=300,
        accuracy=0.55,
        macro_f1=0.50,
        reference_accuracy=0.92,
        reference_macro_f1=0.91,
        accuracy_delta=-0.37,
        macro_f1_delta=-0.41,
        significant=True,
        degraded=True,
        degradation_streak=3,
    )


def test_rollback_requires_approval_by_default_and_restores_previous_champion():
    history = _history_with_two_champions()
    manager = RollbackManager(history=history, policy=RollbackPolicy())
    decision = manager.evaluate(
        model_id="rb", performance=_degraded_performance()
    )
    assert decision.allowed is True
    assert decision.from_version == "0.1.1"
    assert decision.to_version == "0.1.0"
    assert decision.required_approval is True
    assert decision.reason is RollbackReason.PERFORMANCE_DEGRADATION
    with pytest.raises(RollbackDenied) as error:
        manager.execute(decision, performed_by="operator")
    assert error.value.code == "rollback_approval_missing"
    approval = ApprovalDecision(
        request_id=uuid4(),
        target_kind=ApprovalTargetKind.ROLLBACK,
        content_hash=decision.evidence_hash,
        approver_id="security-lead",
        approver_role=ApprovalRole.SECURITY_REVIEWER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale="Rollback to the last known good champion.",
    )
    record = manager.execute(decision, performed_by="operator", approval=approval)
    assert record.restored_version == "0.1.0"
    champion = history.champion("rb")
    assert champion is not None and champion.version == "0.1.0"
    assert history.verify_chain() is True
    # The rolled-back version cannot be a restore target: no retired champion
    # remains, so the manager refuses rather than promoting a rolled-back model.
    again = manager.evaluate(model_id="rb", performance=_degraded_performance())
    assert again.allowed is False
    assert again.to_version is None
    assert any("previously approved champion" in item for item in again.blocking_reasons)


def test_automatic_restore_is_disabled_by_default():
    history = _history_with_two_champions()
    manager = RollbackManager(
        history=history, policy=RollbackPolicy(allow_automatic_restore=False)
    )
    decision = manager.evaluate(model_id="rb", performance=_degraded_performance())
    assert decision.automatic is True
    assert decision.required_approval is True
    with pytest.raises(RollbackDenied):
        manager.execute(decision, performed_by="system:monitor")


def test_manual_rollback_still_requires_approval_by_default():
    history = _history_with_two_champions()
    manager = RollbackManager(history=history, policy=RollbackPolicy())
    decision = manager.evaluate(model_id="rb", manual_reason=RollbackReason.MANUAL)
    assert decision.automatic is False
    assert decision.allowed is True
    assert decision.required_approval is True
    with pytest.raises(RollbackDenied) as error:
        manager.execute(decision, performed_by="operator")
    assert error.value.code == "rollback_approval_missing"


def test_monitoring_outage_cannot_by_itself_authorise_a_restore():
    history = _history_with_two_champions()
    manager = RollbackManager(history=history, policy=RollbackPolicy())
    decision = manager.evaluate(model_id="rb", monitoring_available=False)
    assert decision.allowed is False
    assert any("monitoring is unavailable" in item for item in decision.blocking_reasons)


def test_new_cycle_cannot_reuse_a_previous_evaluation():
    gateway = InMemoryApprovalQueue()
    controller = _controller(gateway)
    controller.start_cycle(trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
    controller.train_candidate(_separable_dataset(purpose=DatasetPurpose.TRAINING))
    controller.evaluate_candidate(
        _separable_dataset(purpose=DatasetPurpose.EVALUATION, seed=23, group_prefix="e")
    )
    controller.request_approval(requested_by="operator")
    controller.reject(rejected_by="reviewer", reason="Not this revision.")
    assert controller.stage is LifecycleStage.REJECTED
    controller.start_cycle(trigger=UpdateTrigger.HUMAN_REQUEST, requested_by="operator")
    controller.train_candidate(
        _separable_dataset(purpose=DatasetPurpose.TRAINING, seed=31, group_prefix="t")
    )
    with pytest.raises(LifecycleError) as error:
        controller.request_approval(requested_by="operator")
    assert error.value.code == "evaluation_missing"


def test_committed_adaptive_config_matches_experiment_defaults():
    path = Path(__file__).resolve().parents[1] / "configs" / "adaptive_v1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert ExperimentConfig(**payload) == ExperimentConfig()


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------


def test_experiment_is_reproducible_for_the_same_seed():
    config = ExperimentConfig(
        seed=11,
        n_samples=1_200,
        reference_size=600,
        bootstrap_train_size=400,
        batch_size=100,
        scenarios=(Scenario.STABLE,),
        model_scenarios=(Scenario.STABLE,),
        max_retrains=0,
    )
    first = run_experiment(config, write=False)
    second = run_experiment(config, write=False)
    assert first["reproducibility_digest"] == second["reproducibility_digest"]
    assert set(first["detector_study"]["stable"]) == {
        method.value for method in DriftTestMethod
    }
    stream = generate_stream(Scenario.STABLE, config)
    assert stream.onset is None
    assert stream.features.shape == (config.n_samples, config.n_features)
    # Timing is measured but excluded from the digest on purpose.
    assert canonical_json({"digest": first["reproducibility_digest"]})
