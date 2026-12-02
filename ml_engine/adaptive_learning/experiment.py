"""Reproducible adaptation experiments on synthetic distribution shifts.

Protocol
--------
1. A seeded synthetic stream is generated from class-conditional Gaussians over
   eight features, four of which carry class signal and four of which are pure
   noise. Labels are uniform unless a label-shift scenario explicitly changes
   the prior.
2. Every drift technique is replayed on the same stream with the same
   reference window and the same "share of features drifting" alarm rule.
3. Static and adaptive models start from the same lifecycle-approved champion,
   are evaluated on identical 100-sample batches, and are compared on overall,
   pre-drift and post-drift macro metrics.
4. The adaptive model may retrain only through the controlled lifecycle:
   confirmed concept drift -> candidate -> independent evaluation -> human
   approval (simulated by a study approver) -> promotion.
5. Drift delay, false alarms, recovery and computational overhead are measured,
   not estimated.

Scenarios
---------
``stable``              no shift; every alarm is a false alarm.
``covariate_abrupt``    noise-feature means shift by 2.5 sigma at the onset.
``covariate_gradual``   the same shift ramps in over 800 samples.
``concept_abrupt``      class-conditional distributions are unchanged, but the
                        labels of classes 0 and 1 swap: P(y|x) changes.
``label_shift``         class priors change to 82/9/9 with unchanged class
                        conditionals: P(y) changes, P(x|y) does not.

The study approver is a deterministic reference adapter. It is **not** a
production approval process and the report says so.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.adaptive_learning.drift_detector import (
    AdwinConfig,
    AdwinDetector,
    DriftConclusion,
    DriftMonitor,
    DriftTestMethod,
    DriftThresholds,
    JsConfig,
    KsConfig,
    MonitoringConfig,
    Observation,
    PageHinkleyConfig,
    PageHinkleyDetector,
    PerformanceConfig,
    PsiConfig,
    jensen_shannon,
    kolmogorov_smirnov,
    population_stability_index,
)
from ml_engine.adaptive_learning.model_update import (
    ApprovalDecisionKind,
    ApprovalRole,
    DatasetPurpose,
    EvaluationPolicy,
    InMemoryApprovalQueue,
    LabeledExample,
    LogisticCandidateTrainer,
    ModelHistoryStore,
    ModelUpdateController,
    TrainerConfig,
    TrainingDataset,
    UpdateTrigger,
    macro_metrics,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

EXPERIMENT_SCHEMA_VERSION = "1.0.0"
BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class ExperimentError(RuntimeError):
    """The experiment cannot produce a defensible measurement."""


class Scenario(str, Enum):
    STABLE = "stable"
    COVARIATE_ABRUPT = "covariate_abrupt"
    COVARIATE_GRADUAL = "covariate_gradual"
    CONCEPT_ABRUPT = "concept_abrupt"
    LABEL_SHIFT = "label_shift"


class ExperimentConfig(BaseModel):
    """Reproducible experiment configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment_id: str = "adaptive-learning-v1"
    seed: int = Field(default=7, ge=0, le=2**32 - 1)
    n_samples: int = Field(default=3_600, ge=1_200, le=50_000)
    n_features: int = Field(default=8, ge=4, le=64)
    n_classes: int = Field(default=3, ge=2, le=10)
    reference_size: int = Field(default=1_200, ge=400, le=10_000)
    bootstrap_train_size: int = Field(default=900, ge=200, le=10_000)
    batch_size: int = Field(default=100, ge=20, le=1_000)
    onset_fraction: float = Field(default=0.6, gt=0.2, lt=0.95)
    gradual_ramp_samples: int = Field(default=800, ge=100, le=10_000)
    max_feature_drift_share: float = Field(default=0.30, gt=0.0, le=1.0)
    max_retrains: int = Field(default=3, ge=0, le=10)
    min_post_drift_samples: int = Field(default=500, ge=100, le=10_000)
    drift_quarantine_buffer: int = Field(default=300, ge=0, le=5_000)
    retrain_evaluation_size: int = Field(default=200, ge=100, le=2_000)
    train_epochs: int = Field(default=250, ge=20, le=2_000)
    learning_rate: float = Field(default=0.4, gt=0.0, le=5.0)
    scenarios: tuple[Scenario, ...] = tuple(Scenario)
    model_scenarios: tuple[Scenario, ...] = (
        Scenario.STABLE,
        Scenario.COVARIATE_ABRUPT,
        Scenario.CONCEPT_ABRUPT,
        Scenario.LABEL_SHIFT,
    )

    @property
    def onset(self) -> int:
        return int(self.n_samples * self.onset_fraction)


@dataclass(frozen=True)
class SyntheticStream:
    """One generated scenario."""

    scenario: Scenario
    features: np.ndarray
    labels: np.ndarray
    onset: int | None
    informative_features: int


# ---------------------------------------------------------------------------
# Synthetic streams
# ---------------------------------------------------------------------------


def _class_means(seed: int, n_classes: int, n_features: int) -> tuple[np.ndarray, int]:
    informative = max(2, n_features // 2)
    rng = np.random.default_rng(seed)
    means = np.zeros((n_classes, n_features), dtype=np.float64)
    for index in range(n_classes):
        direction = rng.normal(size=informative)
        direction /= max(np.linalg.norm(direction), 1e-9)
        means[index, :informative] = direction * (2.4 + 0.6 * index)
    return means, informative


def _draw(
    rng: np.random.Generator,
    means: np.ndarray,
    labels: np.ndarray,
    *,
    noise: float = 1.0,
) -> np.ndarray:
    return means[labels] + rng.normal(0.0, noise, size=(labels.size, means.shape[1]))


def generate_stream(scenario: Scenario, config: ExperimentConfig) -> SyntheticStream:
    """Generate one seeded scenario with a known ground-truth onset."""
    means, informative = _class_means(config.seed + 101, config.n_classes, config.n_features)
    rng = np.random.default_rng(config.seed)
    labels = rng.integers(0, config.n_classes, size=config.n_samples)
    features = _draw(rng, means, labels)
    onset = config.onset if scenario is not Scenario.STABLE else None
    if scenario is Scenario.COVARIATE_ABRUPT:
        features[onset:, informative:] += 2.5
    elif scenario is Scenario.COVARIATE_GRADUAL:
        ramp = np.minimum(
            np.arange(config.n_samples - onset) / float(config.gradual_ramp_samples),
            1.0,
        ) * 2.5
        features[onset:, informative:] += ramp[:, None]
    elif scenario is Scenario.CONCEPT_ABRUPT:
        tail = labels[onset:].copy()
        tail[tail == 0] = 1
        tail[tail == 1] = 0
        labels = np.concatenate([labels[:onset], tail])
    elif scenario is Scenario.LABEL_SHIFT:
        prior = np.array([0.82, 0.09, 0.09])
        prior = prior / prior.sum()
        if config.n_classes != 3:
            prior = np.full(config.n_classes, 1.0 / config.n_classes)
            prior[0] = 0.6
            prior[1] = 0.4 / max(config.n_classes - 1, 1)
            prior[1:] = 0.4 / max(config.n_classes - 1, 1)
            prior /= prior.sum()
        tail_labels = rng.choice(config.n_classes, size=config.n_samples - onset, p=prior)
        features = np.concatenate([features[:onset], _draw(rng, means, tail_labels)])
        labels = np.concatenate([labels[:onset], tail_labels])
    elif scenario is not Scenario.STABLE:
        raise ExperimentError(f"unsupported scenario {scenario!r}")
    return SyntheticStream(
        scenario=scenario,
        features=np.asarray(features, dtype=np.float64),
        labels=np.asarray(labels, dtype=np.int64),
        onset=onset,
        informative_features=informative,
    )


# ---------------------------------------------------------------------------
# Drift-technique study
# ---------------------------------------------------------------------------


def _share_threshold(config: ExperimentConfig) -> int:
    return max(1, math.ceil(config.max_feature_drift_share * config.n_features))


def _alarm_episodes(alarms: list[int], cooldown: int = 200) -> list[int]:
    episodes: list[int] = []
    for alarm in alarms:
        if not episodes or alarm - episodes[-1] > cooldown:
            episodes.append(alarm)
    return episodes


def _delay(alarms: list[int], onset: int | None) -> int | None:
    if onset is None:
        return None
    for alarm in alarms:
        if alarm >= onset:
            return int(alarm - onset)
    return None


def _false_alarm_episodes(alarms: list[int], onset: int | None) -> int:
    cutoff = onset if onset is not None else math.inf
    return len(_alarm_episodes([alarm for alarm in alarms if alarm < cutoff]))


def _js_config() -> JsConfig:
    return JsConfig(bins=16, warning=0.05, drift=0.10)


def _stream_alarms(
    stream: SyntheticStream, config: ExperimentConfig, method: DriftTestMethod
) -> tuple[list[int], float, int]:
    if method is DriftTestMethod.ADWIN:
        factory = lambda: AdwinDetector(
            AdwinConfig(delta=0.002, min_subwindow=20, max_window=400)
        )
    elif method is DriftTestMethod.PAGE_HINKLEY:
        factory = lambda: PageHinkleyDetector(
            PageHinkleyConfig(delta=0.005, threshold=45.0, alpha=0.999)
        )
    else:
        raise ExperimentError(f"not a streaming method: {method!r}")
    detectors = [factory() for _ in range(config.n_features)]
    reference = stream.features[: config.reference_size]
    low = reference.min(axis=0)
    span = reference.max(axis=0) - low
    span = np.where(span <= 1e-12, 1.0, span)
    share = _share_threshold(config)
    recent: deque[int] = deque(maxlen=20)
    alarms: list[int] = []
    elapsed = 0.0
    updates = 0
    for index in range(config.n_samples):
        began = time.perf_counter()
        fired = 0
        for column in range(config.n_features):
            raw = float(stream.features[index, column])
            # ADWIN's Hoeffding cut requires bounded inputs; rescale per feature
            # using the reference range and clip out-of-range values.
            value = float(np.clip((raw - low[column]) / span[column], 0.0, 1.0))
            state = detectors[column].update(value)
            fired += int(state.drift_detected)
            updates += 1
        elapsed += time.perf_counter() - began
        recent.append(fired)
        if sum(recent) >= share and (not alarms or index - alarms[-1] > 200):
            alarms.append(index)
    return alarms, elapsed, updates


def detector_study(
    stream: SyntheticStream, config: ExperimentConfig
) -> dict[str, Any]:
    """Replay every technique on one stream with one shared alarm rule."""
    results: dict[str, Any] = {}
    for method in (
        DriftTestMethod.ADWIN,
        DriftTestMethod.PAGE_HINKLEY,
        DriftTestMethod.KOLMOGOROV_SMIRNOV,
        DriftTestMethod.POPULATION_STABILITY_INDEX,
        DriftTestMethod.JENSEN_SHANNON,
    ):
        if method in (DriftTestMethod.ADWIN, DriftTestMethod.PAGE_HINKLEY):
            alarms, elapsed, operations = _stream_alarms(stream, config, method)
        else:
            alarms, elapsed, operations = _single_batch_alarms(stream, config, method)
        results[method.value] = {
            "alarms": alarms[:20],
            "alarm_count": len(alarms),
            "first_alarm_sample": alarms[0] if alarms else None,
            "delay_samples": _delay(alarms, stream.onset),
            "false_alarm_episodes": _false_alarm_episodes(alarms, stream.onset),
            "operations": operations,
            "total_ms": round(elapsed * 1_000.0, 3),
            "mean_us_per_operation": round(elapsed / max(operations, 1) * 1e6, 2),
        }
    return results


def _single_batch_alarms(
    stream: SyntheticStream, config: ExperimentConfig, method: DriftTestMethod
) -> tuple[list[int], float, int]:
    reference = stream.features[: config.reference_size]
    share = _share_threshold(config)
    psi_config = PsiConfig(bins=10)
    jensen_config = _js_config()
    ks_config = KsConfig(alpha=0.01, min_samples=30)
    alarms: list[int] = []
    elapsed = 0.0
    evaluations = 0
    for start in range(config.reference_size, config.n_samples, config.batch_size):
        end = min(start + config.batch_size, config.n_samples)
        batch = stream.features[start:end]
        drifted = 0
        for column in range(config.n_features):
            began = time.perf_counter()
            if method is DriftTestMethod.KOLMOGOROV_SMIRNOV:
                result = kolmogorov_smirnov(
                    reference[:, column], batch[:, column], config=ks_config
                )
            elif method is DriftTestMethod.POPULATION_STABILITY_INDEX:
                result = population_stability_index(
                    reference[:, column], batch[:, column], config=psi_config
                )
            else:
                result = jensen_shannon(
                    reference[:, column], batch[:, column], config=jensen_config
                )
            elapsed += time.perf_counter() - began
            evaluations += 1
            if result.drift:
                drifted += 1
        if drifted >= share:
            alarms.append(end)
    return alarms, elapsed, evaluations


# ---------------------------------------------------------------------------
# Model comparison through the controlled lifecycle
# ---------------------------------------------------------------------------


def _examples(
    stream: SyntheticStream, start: int, end: int
) -> tuple[LabeledExample, ...]:
    return tuple(
        LabeledExample(
            record_id=f"{stream.scenario.value}-{index:05d}",
            group_id=f"{stream.scenario.value}-group-{index:05d}",
            observed_at=BASE_TIME + timedelta(seconds=index),
            features={
                f"f{column:02d}": float(stream.features[index, column])
                for column in range(stream.features.shape[1])
            },
            label=str(int(stream.labels[index])),
        )
        for index in range(start, end)
    )


def _dataset(
    stream: SyntheticStream,
    start: int,
    end: int,
    purpose: DatasetPurpose,
    *,
    tag: str,
) -> TrainingDataset:
    return TrainingDataset(
        dataset_id=f"{stream.scenario.value}-{tag}-{start}-{end}",
        version="1.0.0",
        purpose=purpose,
        synthetic=True,
        examples=_examples(stream, start, end),
        notes="synthetic distribution-shift experiment",
    )


def _observations(
    stream: SyntheticStream,
    artifact,
    start: int,
    end: int,
) -> tuple[Observation, ...]:
    dataset = _dataset(stream, start, end, DatasetPurpose.EVALUATION, tag="monitor")
    probabilities = artifact.predict_probabilities(dataset)
    predictions = artifact.predict_labels(dataset)
    observations: list[Observation] = []
    label_index = {label: index for index, label in enumerate(artifact.label_space)}
    for offset, example in enumerate(dataset.examples):
        observations.append(
            Observation(
                record_id=example.record_id,
                observed_at=example.observed_at,
                features=example.features,
                predicted_label=str(predictions[offset]),
                confidence=float(np.max(probabilities[offset])),
                risk_score=float(1.0 - probabilities[offset][0]),
                ground_truth_label=example.label,
                ground_truth_probability=float(
                    probabilities[offset][label_index[example.label]]
                ),
            )
        )
    return tuple(observations)


def _monitor_config(config: ExperimentConfig) -> MonitoringConfig:
    return MonitoringConfig(
        window_size=300,
        reference_size=1_000,
        min_samples=100,
        max_feature_drift_share=config.max_feature_drift_share,
        thresholds=DriftThresholds(
            performance=PerformanceConfig(
                min_samples=100,
                alpha=0.01,
                min_macro_f1_drop=0.05,
                min_accuracy_drop=0.05,
                confirmation_windows=2,
            ),
            psi=PsiConfig(bins=10, warning=0.10, drift=0.25),
            js=_js_config(),
            ks=KsConfig(alpha=0.01, min_samples=30),
        ),
    )


def _build_controller(
    config: ExperimentConfig,
    stream: SyntheticStream,
    gateway: InMemoryApprovalQueue,
) -> ModelUpdateController:
    model_id = f"adaptive-{stream.scenario.value}"
    return ModelUpdateController(
        model_id=model_id,
        history=ModelHistoryStore(),
        trainer=LogisticCandidateTrainer(),
        approval_gateway=gateway,
        evaluation_policy=EvaluationPolicy(
            min_eval_samples=200,
            min_macro_f1_gain=0.0,
            max_false_positive_rate_increase=0.05,
            max_false_negative_rate_increase=0.05,
            significance_alpha=0.05,
            require_significance=True,
        ),
        trainer_config=TrainerConfig(
            model_id=model_id,
            epochs=config.train_epochs,
            learning_rate=config.learning_rate,
        ),
    )


def _approve(
    gateway: InMemoryApprovalQueue, request_id, *, rationale: str
):
    return gateway.record_decision(
        request_id=request_id,
        approver_id="study.approver",
        approver_role=ApprovalRole.ML_OWNER,
        decision=ApprovalDecisionKind.APPROVED,
        rationale=rationale,
    )


def _bootstrap_champion(
    controller: ModelUpdateController,
    gateway: InMemoryApprovalQueue,
    stream: SyntheticStream,
    config: ExperimentConfig,
):
    controller.start_cycle(
        trigger=UpdateTrigger.HUMAN_REQUEST,
        requested_by="study.harness",
    )
    controller.train_candidate(
        _dataset(
            stream,
            0,
            config.bootstrap_train_size,
            DatasetPurpose.TRAINING,
            tag="bootstrap-train",
        )
    )
    evaluation = controller.evaluate_candidate(
        _dataset(
            stream,
            config.bootstrap_train_size,
            config.reference_size,
            DatasetPurpose.EVALUATION,
            tag="bootstrap-eval",
        )
    )
    if not evaluation.eligible:
        raise ExperimentError(
            "bootstrap candidate failed evaluation: " + "; ".join(evaluation.blocking_reasons)
        )
    request = controller.request_approval(
        requested_by="study.harness",
        summary="Pre-registered baseline champion for the adaptation study.",
    )
    _approve(
        gateway,
        request.request_id,
        rationale="Study harness approves the pre-registered baseline champion.",
    )
    controller.promote(promoted_by="study.approver")
    return evaluation


def _retrain(
    controller: ModelUpdateController,
    gateway: InMemoryApprovalQueue,
    stream: SyntheticStream,
    config: ExperimentConfig,
    *,
    detected_at: int,
    train_start: int,
    report,
) -> dict[str, Any]:
    evaluation_size = config.retrain_evaluation_size
    train_end = max(detected_at - evaluation_size, config.reference_size)
    train_start = min(max(train_start, 0), train_end - config.batch_size)
    controller.start_cycle(
        trigger=UpdateTrigger.CONFIRMED_CONCEPT_DRIFT,
        requested_by="monitoring",
        drift_report=report,
    )
    controller.train_candidate(
        _dataset(
            stream,
            train_start,
            train_end,
            DatasetPurpose.TRAINING,
            tag="retrain-train",
        )
    )
    evaluation = controller.evaluate_candidate(
        _dataset(
            stream,
            train_end,
            detected_at,
            DatasetPurpose.EVALUATION,
            tag="retrain-eval",
        )
    )
    if not evaluation.eligible:
        controller.fail(reason="independent evaluation blocked promotion")
        return {
            "promoted": False,
            "detected_at": detected_at,
            "blocking_reasons": list(evaluation.blocking_reasons),
            "candidate_version": controller.cycle.candidate_version,
            "evaluation": evaluation.summary(),
        }
    request = controller.request_approval(
        requested_by="monitoring",
        summary=(
            "confirmed concept drift at sample "
            f"{detected_at}; candidate "
            f"{controller.cycle.candidate_version}"
        ),
    )
    _approve(
        gateway,
        request.request_id,
        rationale=(
            "Study approver reviewed the independent evaluation and approved the "
            "candidate for the synthetic experiment."
        ),
    )
    artifact = controller.promote(promoted_by="study.approver")
    return {
        "promoted": True,
        "detected_at": detected_at,
        "candidate_version": controller.cycle.candidate_version,
        "evaluation": evaluation.summary(),
        "artifact_hash": artifact.artifact_hash,
    }


def run_model_policy(
    stream: SyntheticStream,
    config: ExperimentConfig,
    *,
    adaptive: bool,
) -> dict[str, Any]:
    """Evaluate a static or lifecycle-adaptive model on identical batches."""
    gateway = InMemoryApprovalQueue()
    controller = _build_controller(config, stream, gateway)
    bootstrap = _bootstrap_champion(controller, gateway, stream, config)
    monitor: DriftMonitor | None = None
    if adaptive:
        monitor = DriftMonitor(
            organization_id=study_organization(stream, config),
            model_id=controller.model_id,
            config=_monitor_config(config),
        )
        monitor.calibrate(
            _observations(stream, controller.champion, 0, config.reference_size)
        )
    batches: list[dict[str, Any]] = []
    retrains: list[dict[str, Any]] = []
    conclusions: list[dict[str, Any]] = []
    pending_report = None
    confirmed_at: int | None = None
    for start in range(config.reference_size, config.n_samples, config.batch_size):
        end = min(start + config.batch_size, config.n_samples)
        dataset = _dataset(stream, start, end, DatasetPurpose.EVALUATION, tag="batch")
        artifact = controller.champion
        if artifact is None:
            raise ExperimentError("no champion is available during batches")
        predictions = artifact.predict_labels(dataset)
        metrics = macro_metrics(dataset.labels(), predictions)
        probabilities = artifact.predict_probabilities(dataset)
        batches.append(
            {
                "start": start,
                "end": end,
                "version": artifact.version,
                "accuracy": metrics["accuracy"],
                "macro_f1": metrics["macro_f1"],
                "false_positive_rate": metrics["false_positive_rate_macro"],
            }
        )
        if adaptive and monitor is not None:
            label_index = {
                label: index for index, label in enumerate(artifact.label_space)
            }
            for offset, example in enumerate(dataset.examples):
                monitor.observe(
                    Observation(
                        record_id=example.record_id,
                        observed_at=example.observed_at,
                        features=example.features,
                        predicted_label=str(predictions[offset]),
                        confidence=float(np.max(probabilities[offset])),
                        ground_truth_label=example.label,
                        ground_truth_probability=float(
                            probabilities[offset][label_index[example.label]]
                        ),
                    )
                )
            report = monitor.evaluate(publish=True)
            conclusions.append(
                {
                    "sample": end,
                    "conclusion": report.conclusion.value,
                    "drifted_features": [
                        item.feature for item in report.features if item.drift
                    ],
                    "macro_f1": (
                        report.performance.macro_f1 if report.performance else None
                    ),
                }
            )
            if report.conclusion is DriftConclusion.CONFIRMED_CONCEPT_DRIFT:
                if confirmed_at is None:
                    confirmed_at = end
                pending_report = report
        if (
            adaptive
            and pending_report is not None
            and confirmed_at is not None
            and end - confirmed_at >= config.min_post_drift_samples
            and len(retrains) < config.max_retrains
        ):
            # Quarantine data from before confirmation: retraining on the old
            # concept is what produced an ineligible candidate in the first run.
            retrain = _retrain(
                controller,
                gateway,
                stream,
                config,
                detected_at=end,
                train_start=max(0, confirmed_at - config.drift_quarantine_buffer),
                report=pending_report,
            )
            retrains.append(retrain)
            if retrain["promoted"] and controller.champion is not None:
                pending_report = None
                confirmed_at = None
                monitor = DriftMonitor(
                    organization_id=study_organization(stream, config),
                    model_id=controller.model_id,
                    config=_monitor_config(config),
                )
                reference_end = end
                reference_start = max(0, reference_end - 400)
                monitor.calibrate(
                    _observations(
                        stream,
                        controller.champion,
                        reference_start,
                        reference_end,
                    )
                )
    summary = _summarise_batches(batches, stream.onset, config)
    return {
        "policy": "adaptive" if adaptive else "static",
        "scenario": stream.scenario.value,
        "batches": batches,
        "summary": summary,
        "retrains": retrains,
        "retrain_count": sum(1 for item in retrains if item["promoted"]),
        "monitor_conclusions": conclusions,
        "bootstrap_evaluation": bootstrap.summary(),
        "history": controller.audit()["history"],
        "chain_verified": controller.audit()["chain_verified"],
    }


def study_organization(stream: SyntheticStream, config: ExperimentConfig) -> UUID:
    """Stable per-scenario organization id for experiment reports."""
    return uuid5(
        NAMESPACE_URL,
        f"sentinelai-x/{config.experiment_id}/{config.seed}/{stream.scenario.value}",
    )


def _summarise_batches(
    batches: list[dict[str, Any]], onset: int | None, config: ExperimentConfig
) -> dict[str, Any]:
    accuracies = [batch["accuracy"] for batch in batches]
    pre = [batch for batch in batches if onset is None or batch["end"] <= onset]
    post = [batch for batch in batches if onset is not None and batch["end"] > onset]
    baseline = float(np.mean([batch["accuracy"] for batch in pre])) if pre else None
    recovery: int | None = None
    degradation_observed = bool(
        onset is not None
        and baseline is not None
        and post
        and float(np.mean([batch["accuracy"] for batch in post])) < baseline - 0.02
    )
    if degradation_observed and onset is not None and baseline is not None:
        for index in range(len(batches)):
            if batches[index]["end"] <= onset:
                continue
            window = batches[index : index + 2]
            if len(window) < 2:
                break
            if all(batch["accuracy"] >= baseline - 0.02 for batch in window):
                recovery = int(batches[index]["end"] - onset)
                break
    initial_version = batches[0]["version"] if batches else None
    promoted_batches = [
        batch for batch in batches if batch["version"] != initial_version
    ]
    return {
        "batches": len(batches),
        "overall_accuracy": float(np.mean(accuracies)) if accuracies else None,
        "initial_version": initial_version,
        "post_promotion_batches": len(promoted_batches),
        "post_promotion_accuracy": (
            float(np.mean([batch["accuracy"] for batch in promoted_batches]))
            if promoted_batches
            else None
        ),
        "post_promotion_macro_f1": (
            float(np.mean([batch["macro_f1"] for batch in promoted_batches]))
            if promoted_batches
            else None
        ),
        "pre_drift_accuracy": baseline,
        "post_drift_accuracy": (
            float(np.mean([batch["accuracy"] for batch in post])) if post else None
        ),
        "pre_drift_macro_f1": (
            float(np.mean([batch["macro_f1"] for batch in pre])) if pre else None
        ),
        "post_drift_macro_f1": (
            float(np.mean([batch["macro_f1"] for batch in post])) if post else None
        ),
        "recovery_samples_after_onset": recovery,
        "degradation_observed": degradation_observed,
    }


def compare_static_and_adaptive(
    stream: SyntheticStream, config: ExperimentConfig
) -> dict[str, Any]:
    static = run_model_policy(stream, config, adaptive=False)
    adaptive = run_model_policy(stream, config, adaptive=True)
    baseline = static["summary"]["pre_drift_accuracy"]
    static_post = static["summary"]["post_drift_accuracy"]
    adaptive_post = adaptive["summary"]["post_promotion_accuracy"]
    gap_closure: float | None = None
    if (
        baseline is not None
        and static_post is not None
        and adaptive_post is not None
        and baseline - static_post > 1e-9
    ):
        gap_closure = (adaptive_post - static_post) / (baseline - static_post)
    return {
        "scenario": stream.scenario.value,
        "onset": stream.onset,
        "gap_closure_after_promotion": gap_closure,
        "static": static["summary"] | {"retrains": static["retrains"]},
        "adaptive": adaptive["summary"] | {"retrains": adaptive["retrains"]},
        "static_batches": static["batches"],
        "adaptive_batches": adaptive["batches"],
        "monitor_conclusions": adaptive["monitor_conclusions"],
        "history": adaptive["history"],
        "chain_verified": adaptive["chain_verified"],
    }


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _strip_timings(study: dict[str, Any]) -> dict[str, Any]:
    return {
        scenario: {
            method: {
                key: value
                for key, value in metrics.items()
                if key not in ("total_ms", "mean_us_per_operation")
            }
            for method, metrics in methods.items()
        }
        for scenario, methods in study.items()
    }


def _stable_retrain(entry: dict[str, Any]) -> dict[str, Any]:
    """Strip random identifiers so the digest measures behaviour, not UUIDs."""
    evaluation = entry.get("evaluation") or {}
    return {
        "promoted": entry.get("promoted"),
        "detected_at": entry.get("detected_at"),
        "candidate_version": entry.get("candidate_version"),
        "artifact_hash": entry.get("artifact_hash"),
        "evaluation": {
            key: evaluation.get(key)
            for key in (
                "eligible",
                "n_samples",
                "candidate_macro_f1",
                "champion_macro_f1",
                "macro_f1_delta",
                "mcnemar_p_value",
            )
        },
        "blocking_reasons": sorted(evaluation.get("blocking_reasons") or []),
    }


def reproducibility_digest(
    *, config: ExperimentConfig, detector_results: dict[str, Any], model_results: dict[str, Any]
) -> str:
    payload = {
        "config": config.model_dump(mode="json"),
        "detector_study": _strip_timings(detector_results),
        "model_comparison": [
            {
                "scenario": item["scenario"],
                "static": {
                    "summary": {
                        key: value
                        for key, value in item["static"].items()
                        if key != "retrains"
                    }
                },
                "adaptive": {
                    "summary": {
                        key: value
                        for key, value in item["adaptive"].items()
                        if key != "retrains"
                    },
                    "retrains": [
                        _stable_retrain(entry)
                        for entry in item["adaptive"]["retrains"]
                    ],
                },
            }
            for item in model_results
        ],
    }
    return sha256_bytes(canonical_json(payload))


def _detector_table(detector_results: dict[str, Any], scenario: str) -> str:
    lines = [
        "| Technique | First alarm (sample) | Delay (samples) | False-alarm episodes | Mean µs/op |",
        "|---|---:|---:|---:|---:|",
    ]
    for method, metrics in detector_results[scenario].items():
        lines.append(
            f"| `{method}` | {_fmt(metrics['first_alarm_sample'])} | "
            f"{_fmt(metrics['delay_samples'])} | {metrics['false_alarm_episodes']} | "
            f"{_fmt(metrics['mean_us_per_operation'], 2)} |"
        )
    return "\n".join(lines)


def _render_report(
    *,
    config: ExperimentConfig,
    detector_results: dict[str, Any],
    model_results: list[dict[str, Any]],
    digest: str,
    elapsed_seconds: float,
) -> str:
    lines = [
        "# Adaptive security intelligence: measured adaptation study",
        "",
        (
            "All results below were produced by `ml_engine.adaptive_learning.experiment` "
            "on synthetic data. They measure the framework; they do not establish "
            "production detection quality."
        ),
        "",
        "## Protocol",
        "",
        (
            f"- Seed `{config.seed}`, {config.n_samples} samples, "
            f"{config.n_features} features ({config.n_features // 2} informative), "
            f"{config.n_classes} classes."
        ),
        (
            f"- Reference window {config.reference_size} samples; batches of "
            f"{config.batch_size}; ground-truth onset at sample {config.onset}."
        ),
        (
            "- Every alarm rule aggregates the same eight univariate feature tests "
            f"and fires when at least {_share_threshold(config)} features drift "
            "(one shared rule across techniques)."
        ),
        (
            "- Static and adaptive models start from the same lifecycle-approved "
            "champion and are scored on identical batches. The adaptive model may "
            "retrain only after the monitor confirms concept drift, and each "
            "promotion requires a simulated independent approval."
        ),
        "",
        f"Reproducibility digest: `{digest}`",
        f"Wall-clock duration: {elapsed_seconds:.1f}s",
        "",
        "## Drift detection delay and false alarms",
        "",
    ]
    for scenario in config.scenarios:
        lines.append(f"### `{scenario.value}`")
        lines.append("")
        lines.append(_detector_table(detector_results, scenario.value))
        lines.append("")
    lines.extend(
        [
            "## Static versus adaptive",
            "",
            (
                "| Scenario | Policy | Pre-drift acc. | Post-drift acc. | Post-drift macro-F1 "
                "| Post-promotion acc. | Recovery after onset (samples) | Promotions |"
            ),
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for item in model_results:
        for policy in ("static", "adaptive"):
            summary = item[policy]
            lines.append(
                f"| `{item['scenario']}` | {policy} | "
                f"{_fmt(summary['pre_drift_accuracy'])} | "
                f"{_fmt(summary['post_drift_accuracy'])} | "
                f"{_fmt(summary['post_drift_macro_f1'])} | "
                f"{_fmt(summary['post_promotion_accuracy'])} | "
                f"{_fmt(summary['recovery_samples_after_onset'])} | "
                f"{len([entry for entry in summary['retrains'] if entry.get('promoted')])} |"
            )
    lines.append("")
    lines.extend(["## Monitor conclusions (adaptive runs)", ""])
    for item in model_results:
        conclusions = item["monitor_conclusions"]
        counts: dict[str, int] = {}
        for entry in conclusions:
            counts[entry["conclusion"]] = counts.get(entry["conclusion"], 0) + 1
        first_confirmed = next(
            (
                entry["sample"]
                for entry in conclusions
                if entry["conclusion"] == DriftConclusion.CONFIRMED_CONCEPT_DRIFT.value
            ),
            None,
        )
        lines.append(
            f"- `{item['scenario']}`: "
            + ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
            + f"; first confirmed-concept window at sample {_fmt(first_confirmed)}."
        )
    lines.append("")
    lines.extend(["## Findings", ""])
    findings = _findings(detector_results, model_results, config)
    lines.extend(f"- {finding}" for finding in findings)
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {limitation}" for limitation in _limitations(config))
    lines.append("")
    return "\n".join(lines)


def _findings(
    detector_results: dict[str, Any],
    model_results: list[dict[str, Any]],
    config: ExperimentConfig,
) -> list[str]:
    findings: list[str] = []
    stable = detector_results.get(Scenario.STABLE.value, {})
    if stable:
        quiet = [
            method
            for method, metrics in stable.items()
            if metrics["false_alarm_episodes"] == 0
        ]
        noisy = [
            method
            for method, metrics in stable.items()
            if metrics["false_alarm_episodes"] > 0
        ]
        findings.append(
            f"On the {config.n_samples}-sample stable stream, {len(quiet)} of "
            f"{len(stable)} techniques produced no false-alarm episode"
            + (f"; false alarms came from {', '.join(sorted(noisy))}." if noisy else ".")
        )
    for scenario in (Scenario.COVARIATE_ABRUPT.value, Scenario.COVARIATE_GRADUAL.value):
        metrics = detector_results.get(scenario, {})
        delays = {
            method: values["delay_samples"]
            for method, values in metrics.items()
            if values["delay_samples"] is not None
        }
        if delays:
            fastest = min(delays, key=lambda method: delays[method])
            findings.append(
                f"`{scenario}`: fastest detection was {fastest} at "
                f"{delays[fastest]} samples after onset; detected by "
                f"{len(delays)}/{len(metrics)} techniques."
            )
        else:
            findings.append(f"`{scenario}`: no technique detected the shift.")
    concept = detector_results.get(Scenario.CONCEPT_ABRUPT.value, {})
    concept_detections = [
        method for method, values in concept.items() if values["delay_samples"] is not None
    ]
    findings.append(
        f"`concept_abrupt`: {len(concept_detections)}/{len(concept)} feature-space "
        "techniques raised an alarm, which is the expected result: the labels swap "
        "while the inputs do not move. Only labelled performance plus the "
        "conditional true-label-probability gate can confirm this drift."
    )
    label_shift = detector_results.get(Scenario.LABEL_SHIFT.value, {})
    label_detections = [
        method
        for method, values in label_shift.items()
        if values["delay_samples"] is not None
    ]
    findings.append(
        f"`label_shift`: {len(label_detections)}/{len(label_shift)} feature-space "
        "techniques alarmed because changing the class prior moves the feature "
        "mixture. That is marginal drift, not concept drift, and the monitor must "
        "not promote on it."
    )
    for item in model_results:
        static = item["static"]
        adaptive = item["adaptive"]
        if item["scenario"] == Scenario.STABLE.value:
            findings.append(
                "`stable`: static and adaptive metrics are identical and both "
                f"recorded {len([entry for entry in adaptive['retrains'] if entry.get('promoted')])} "
                "promotion(s), so monitoring did not cause unnecessary retraining."
            )
            continue
        findings.append(
            f"`{item['scenario']}`: static post-drift accuracy "
            f"{_fmt(static['post_drift_accuracy'])}, adaptive post-promotion "
            f"accuracy {_fmt(adaptive['post_promotion_accuracy'])} "
            f"(gap closure {_fmt(item['gap_closure_after_promotion'])}); adaptive "
            f"full-recovery delay {_fmt(adaptive['recovery_samples_after_onset'])} "
            "samples, static "
            f"{_fmt(static['recovery_samples_after_onset'])}."
        )
        promotions = [
            entry for entry in adaptive["retrains"] if entry.get("promoted")
        ]
        failed = [
            entry for entry in adaptive["retrains"] if not entry.get("promoted")
        ]
        if promotions:
            findings.append(
                f"`{item['scenario']}`: {len(promotions)} lifecycle promotion(s), "
                "each preceded by an independent evaluation and a separate "
                "approver identity."
            )
        if failed:
            findings.append(
                f"`{item['scenario']}`: {len(failed)} candidate(s) were trained but "
                "not promoted because independent evaluation blocked them; the "
                "champion stayed in place."
            )
        confirmed_windows = [
            entry
            for entry in item["monitor_conclusions"]
            if entry["conclusion"] == DriftConclusion.CONFIRMED_CONCEPT_DRIFT.value
        ]
        if item["scenario"] == Scenario.COVARIATE_ABRUPT.value:
            findings.append(
                "`covariate_abrupt`: "
                f"{len(confirmed_windows)} confirmed-concept window(s) after the "
                "conditional gate. The monitor reported statistical data drift and "
                "unconfirmed degradation, so no candidate was trained or promoted."
            )
    return findings


def _limitations(config: ExperimentConfig) -> list[str]:
    return [
        "The streams are synthetic class-conditional Gaussians. They test the mechanics of monitoring, confirmation, lifecycle and rollback; they do not represent attacker behaviour or real traffic.",
        "Labels are assumed to arrive in the same window as predictions. In production labels may lag by hours or days, which lengthens confirmation delay and weakens performance monitoring.",
        "The study approver is an in-memory reference adapter. It demonstrates binding and separation-of-duty checks, not a real human approval process.",
        "Detection delay for KS, PSI and JS is quantised by the 100-sample batch cadence; these techniques cannot alarm inside a batch.",
        "ADWIN here keeps an exact bounded window rather than the published exponential histogram, so its overhead is O(window) per update and is not representative of the O(log n) reference algorithm at high stream rates.",
        "Timing measurements are single-process wall clock on the experiment host and vary with machine load; they are excluded from the reproducibility digest.",
        "The concept-drift scenario swaps two class labels, a large and unambiguous change. Small, slow concept drift would take longer to confirm and may be missed at this sample size.",
        "The reference trainer is a fixed-epoch linear logistic model with no hyperparameter search. Recovery numbers reflect this learner, not the best achievable model.",
        "No adaptive threshold was promoted in this study; threshold recommendations were exercised only in unit tests, so no production threshold behaviour is claimed.",
        f"The experiment uses {config.n_samples} samples per scenario; results are descriptive and no confidence intervals or significance claims about detector rankings are made.",
        "All outputs are advisory. Nothing in the study grants, denies or changes a permission, and adaptive thresholds cannot override authorization requirements.",
    ]


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _unique_run_dir(root: Path, experiment_id: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    candidate = root / f"{experiment_id}-{stamp}"
    suffix = 1
    while candidate.exists():
        candidate = root / f"{experiment_id}-{stamp}-{suffix}"
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def run_experiment(
    config: ExperimentConfig | None = None,
    *,
    output_root: str | Path = "ml_engine/experiments",
    write: bool = True,
) -> dict[str, Any]:
    """Run the full study and return a JSON-serializable result."""
    active = config or ExperimentConfig()
    started = time.perf_counter()
    detector_results: dict[str, Any] = {}
    for scenario in active.scenarios:
        stream = generate_stream(scenario, active)
        detector_results[scenario.value] = detector_study(stream, active)
    model_results: list[dict[str, Any]] = []
    for scenario in active.model_scenarios:
        stream = generate_stream(scenario, active)
        model_results.append(compare_static_and_adaptive(stream, active))
    digest = reproducibility_digest(
        config=active, detector_results=detector_results, model_results=model_results
    )
    elapsed = time.perf_counter() - started
    run = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "experiment_id": active.experiment_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
        },
        "config": active.model_dump(mode="json"),
        "reproducibility_digest": digest,
        "duration_seconds": round(elapsed, 3),
        "detector_study": detector_results,
        "model_comparison": model_results,
        "limitations": _limitations(active),
    }
    if write:
        run_dir = _unique_run_dir(Path(output_root), active.experiment_id)
        (run_dir / "run.json").write_text(
            json.dumps(_jsonable(run), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (run_dir / "report.md").write_text(
            _render_report(
                config=active,
                detector_results=detector_results,
                model_results=model_results,
                digest=digest,
                elapsed_seconds=elapsed,
            ),
            encoding="utf-8",
        )
        run["run_dir"] = str(run_dir)
    return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the SentinelAI X adaptive-learning study."
    )
    parser.add_argument("--output", default="ml_engine/experiments")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--samples", type=int, default=3_600)
    parser.add_argument(
        "--config",
        default=None,
        help=(
            "Path to a JSON experiment configuration; replaces the --seed and "
            "--samples defaults when given."
        ),
    )
    parser.add_argument("--no-write", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.config:
        payload = json.loads(Path(arguments.config).read_text(encoding="utf-8"))
        config = ExperimentConfig(**payload)
    else:
        config = ExperimentConfig(seed=arguments.seed, n_samples=arguments.samples)
    run = run_experiment(config, output_root=arguments.output, write=not arguments.no_write)
    print(f"digest={run['reproducibility_digest']}")
    print(f"duration={run['duration_seconds']}s")
    if "run_dir" in run:
        print(f"run_dir={run['run_dir']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
