"""Federated training coordination, federated evaluation and the research study.

This module simulates a cross-silo federated learning deployment entirely in one
process. It owns the global model, client participation, round scheduling,
aggregation, checkpointing, failure handling and evaluation. No network socket
is opened and no external organization or device is contacted.

The study compares centralized training against federated averaging under IID
and label-skewed partitions, for several client counts, with and without
simulated client failures. It measures convergence, classification performance,
communication volume and wall-clock compute.

Federated averaging is **not** a privacy guarantee. Updates are transmitted in
the clear, no differential privacy or secure aggregation is applied, and model
updates are known to leak information about the records that produced them.
See ``docs/federated_learning.md`` for the full statement of assumptions.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import tempfile
import time
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.federated_learning.aggregation import (
    AggregationError,
    Checkpoint,
    CheckpointStore,
    FedAvgAggregator,
    FederatedWeights,
    UpdateDecision,
    UpdateExpectation,
    UpdateValidationPolicy,
    validate_update,
)
from ml_engine.federated_learning.client import (
    ClientShard,
    FailureKind,
    FederatedClient,
    FederatedClientError,
    LocalTrainingConfig,
    SyntheticDataset,
    evaluate_weights,
    failure_schedule,
    generate_synthetic_dataset,
    label_skew_summary,
    partition_dirichlet,
    partition_iid,
    split_train_test,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

EXPERIMENT_SCHEMA_VERSION = "1.0.0"


class FederatedError(RuntimeError):
    """The federated study is misconfigured or cannot run."""


class ScenarioKind(str, Enum):
    CENTRALIZED = "centralized"
    FEDERATED_IID = "federated_iid"
    FEDERATED_NON_IID = "federated_non_iid"
    FEDERATED_FAILURE = "federated_failure"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class FederatedScenario(BaseModel):
    """One measured configuration in the study."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=64)
    kind: ScenarioKind
    n_clients: int = Field(ge=1, le=128)
    iid: bool = True
    dirichlet_alpha: float = Field(default=0.3, gt=0.0)
    participation_fraction: float | None = Field(default=None, gt=0.0, le=1.0)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    failure_kind: FailureKind = FailureKind.CRASH

    @model_validator(mode="after")
    def _consistent(self) -> FederatedScenario:
        if self.kind is ScenarioKind.CENTRALIZED and self.n_clients != 1:
            raise ValueError("a centralized scenario has exactly one data holder")
        if self.kind is ScenarioKind.FEDERATED_IID and not self.iid:
            raise ValueError("federated IID scenarios must use IID partitioning")
        if self.kind is ScenarioKind.FEDERATED_NON_IID and self.iid:
            raise ValueError("non-IID scenarios must disable IID partitioning")
        if self.kind is ScenarioKind.FEDERATED_FAILURE and self.failure_rate <= 0.0:
            raise ValueError("a failure scenario needs a positive failure rate")
        return self


def _default_scenarios() -> tuple[FederatedScenario, ...]:
    return (
        FederatedScenario(
            name="centralized",
            kind=ScenarioKind.CENTRALIZED,
            n_clients=1,
        ),
        *(
            FederatedScenario(
                name=f"federated_iid_{clients}",
                kind=ScenarioKind.FEDERATED_IID,
                n_clients=clients,
            )
            for clients in (4, 8, 16)
        ),
        *(
            FederatedScenario(
                name=f"federated_noniid_{clients}_a0.3",
                kind=ScenarioKind.FEDERATED_NON_IID,
                n_clients=clients,
                iid=False,
                dirichlet_alpha=0.3,
            )
            for clients in (4, 8, 16)
        ),
        FederatedScenario(
            name="federated_noniid_8_a0.05",
            kind=ScenarioKind.FEDERATED_NON_IID,
            n_clients=8,
            iid=False,
            dirichlet_alpha=0.05,
        ),
        FederatedScenario(
            name="federated_iid_16_partial0.5",
            kind=ScenarioKind.FEDERATED_IID,
            n_clients=16,
            participation_fraction=0.5,
        ),
        FederatedScenario(
            name="federated_failure_8_rate0.1",
            kind=ScenarioKind.FEDERATED_FAILURE,
            n_clients=8,
            iid=False,
            dirichlet_alpha=0.3,
            failure_rate=0.1,
            failure_kind=FailureKind.CRASH,
        ),
    )


class FederatedConfig(BaseModel):
    """Reproducible configuration for the local federated study."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment_id: str = "federated-learning-v1"
    seed: int = Field(default=17, ge=0, le=2**32 - 1)
    rounds: int = Field(default=12, ge=1, le=500)
    local_epochs: int = Field(default=8, ge=1, le=50)
    learning_rate: float = Field(default=0.4, gt=0.0, le=5.0)
    l2: float = Field(default=1e-4, ge=0.0, le=1.0)
    n_samples: int = Field(default=2_400, ge=200, le=100_000)
    test_samples: int = Field(default=1_200, ge=100, le=100_000)
    n_features: int = Field(default=24, ge=2, le=128)
    n_classes: int = Field(default=6, ge=2, le=20)
    noise: float = Field(default=1.0, gt=0.0, le=10.0)
    separation: float = Field(default=1.3, gt=0.0, le=20.0)
    participation_fraction: float = Field(default=1.0, gt=0.0, le=1.0)
    min_successful_clients: int = Field(default=1, ge=1, le=128)
    max_client_retries: int = Field(default=1, ge=0, le=5)
    min_client_samples: int = Field(default=10, ge=2)
    target_accuracy: float = Field(default=0.73, gt=0.0, le=1.0)
    max_abs_weight: float = Field(default=25.0, gt=0.0)
    keep_last_checkpoints: int = Field(default=2, ge=1, le=100)
    scenarios: tuple[FederatedScenario, ...] = Field(
        default_factory=_default_scenarios
    )

    @model_validator(mode="after")
    def _participation(self) -> FederatedConfig:
        if self.min_successful_clients > max(
            scenario.n_clients for scenario in self.scenarios
        ):
            raise ValueError("min_successful_clients exceeds every scenario's clients")
        return self

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


class RoundResult(BaseModel):
    """Audit record for one federated (or centralized) round."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    round_index: int = Field(ge=0)
    status: Literal["completed", "failed"]
    participants: tuple[str, ...] = ()
    successful: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    rejected: tuple[UpdateDecision, ...] = ()
    attempts: int = Field(default=0, ge=0)
    aggregated_samples: int = Field(default=0, ge=0)
    max_deviation: float | None = None
    test_accuracy: float | None = None
    test_macro_f1: float | None = None
    mean_client_train_ms: float = Field(default=0.0, ge=0.0)
    aggregation_ms: float = Field(default=0.0, ge=0.0)
    bytes_up: int = Field(default=0, ge=0)
    bytes_down: int = Field(default=0, ge=0)
    weights_hash: str | None = None
    checkpoint_hash: str | None = None
    errors: tuple[str, ...] = ()

    @property
    def bytes_total(self) -> int:
        return self.bytes_up + self.bytes_down


class FederatedRun(BaseModel):
    """One complete scenario: convergence, quality, cost and audit trail."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scenario: str
    kind: ScenarioKind
    n_clients: int = Field(ge=1)
    iid: bool
    dirichlet_alpha: float | None = None
    participation_fraction: float = Field(default=1.0, gt=0.0, le=1.0)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    failure_kind: FailureKind = FailureKind.NONE
    rounds: tuple[RoundResult, ...] = ()
    convergence_round: int | None = None
    best_round: int | None = None
    best_accuracy: float | None = None
    final_accuracy: float | None = None
    final_macro_f1: float | None = None
    completed_rounds: int = Field(default=0, ge=0)
    failed_rounds: int = Field(default=0, ge=0)
    client_failures: int = Field(default=0, ge=0)
    rejected_updates: int = Field(default=0, ge=0)
    bytes_up: int = Field(default=0, ge=0)
    bytes_down: int = Field(default=0, ge=0)
    model_payload_bytes: int = Field(default=0, ge=0)
    envelope_bytes: int = Field(default=0, ge=0)
    mean_client_train_ms: float = Field(default=0.0, ge=0.0)
    total_client_train_seconds: float = Field(default=0.0, ge=0.0)
    total_aggregation_seconds: float = Field(default=0.0, ge=0.0)
    wall_seconds: float = Field(default=0.0, ge=0.0)
    checkpoint_count: int = Field(default=0, ge=0)
    final_weights_hash: str
    label_skew: dict[str, float] = Field(default_factory=dict)
    client_accuracy: dict[str, float | None] = Field(default_factory=dict)

    @property
    def bytes_total(self) -> int:
        return self.bytes_up + self.bytes_down


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------


def _envelope(direction: str, **fields: Any) -> int:
    """Serialized size of one protocol envelope, excluding the parameters."""
    return len(canonical_json({"direction": direction, **fields}))


class FederatedServer:
    """Simulated aggregation server for one scenario.

    The server only sees client updates and its own global test partition. It
    never sees a client's records, and clients never see the test partition.
    """

    def __init__(
        self,
        *,
        config: FederatedConfig,
        scenario: FederatedScenario,
        checkpoint_root: str | Path,
    ) -> None:
        if scenario.n_clients > config.n_samples:
            raise FederatedError("a scenario has more clients than training rows")
        self.config = config
        self.scenario = scenario
        self.training = LocalTrainingConfig(
            epochs=config.local_epochs,
            learning_rate=config.learning_rate,
            l2=config.l2,
        )
        pooled = generate_synthetic_dataset(
            seed=config.seed,
            n_samples=config.n_samples + config.test_samples,
            n_features=config.n_features,
            n_classes=config.n_classes,
            noise=config.noise,
            separation=config.separation,
        )
        train, test = split_train_test(
            pooled, config.test_samples, seed=config.seed + 1
        )
        self.train_dataset: SyntheticDataset = train
        self.test_dataset: SyntheticDataset = test
        self.label_space = train.label_space
        self.feature_names = train.feature_names
        self.clients = self._build_clients()
        self.aggregator = FedAvgAggregator(
            UpdateValidationPolicy(max_abs_weight=config.max_abs_weight)
        )
        self.store = CheckpointStore(Path(checkpoint_root) / scenario.name)
        self.label_skew = label_skew_summary([client.shard for client in self.clients])
        self._payload_bytes = 0
        self._envelope_bytes = 0

    # -- setup ------------------------------------------------------------

    def _build_clients(self) -> list[FederatedClient]:
        scenario = self.scenario
        if scenario.kind is ScenarioKind.CENTRALIZED:
            shard = ClientShard(
                client_id="centralized",
                feature_names=self.train_dataset.feature_names,
                features=self.train_dataset.features,
                labels=self.train_dataset.labels,
                label_counts={
                    label: int(np.sum(self.train_dataset.labels == label))
                    for label in self.label_space
                },
            )
            return [FederatedClient(shard=shard, training=self.training)]
        if scenario.iid:
            shards = partition_iid(
                self.train_dataset,
                n_clients=scenario.n_clients,
                seed=self.config.seed + 11,
            )
        else:
            shards = partition_dirichlet(
                self.train_dataset,
                n_clients=scenario.n_clients,
                alpha=scenario.dirichlet_alpha,
                seed=self.config.seed + 11,
                min_samples=self.config.min_client_samples,
            )
        schedule = failure_schedule(
            [shard.client_id for shard in shards],
            rounds=self.config.rounds,
            rate=scenario.failure_rate,
            seed=self.config.seed + 23,
        )
        return [
            FederatedClient(
                shard=shard,
                training=self.training,
                failure_kind=scenario.failure_kind,
                fail_rounds=schedule[shard.client_id],
            )
            for shard in shards
        ]

    # -- participation ----------------------------------------------------

    def select_participants(self, round_index: int) -> tuple[str, ...]:
        """Deterministic subset selection for one round."""
        identifiers = sorted(client.client_id for client in self.clients)
        fraction = (
            self.scenario.participation_fraction
            if self.scenario.participation_fraction is not None
            else self.config.participation_fraction
        )
        count = max(1, math.ceil(fraction * len(identifiers)))
        if count >= len(identifiers):
            return tuple(identifiers)
        rng = np.random.default_rng(self.config.seed * 10_007 + round_index)
        chosen = rng.choice(np.asarray(identifiers), size=count, replace=False)
        return tuple(sorted(str(item) for item in chosen.tolist()))

    # -- accounting -------------------------------------------------------

    def _message_bytes(
        self,
        *,
        direction: str,
        round_index: int,
        client_id: str,
        weights: FederatedWeights,
        n_samples: int | None = None,
    ) -> int:
        metadata: dict[str, Any] = {
            "schema_version": "1.0",
            "model_id": self.config.experiment_id,
            "round_index": round_index,
            "client_id": client_id,
            "weights_hash": weights.digest(),
            "n_parameters": weights.n_parameters,
            "label_space": list(self.label_space),
            "feature_names": list(self.feature_names),
        }
        if n_samples is not None:
            metadata["n_samples"] = n_samples
        return weights.payload_bytes + _envelope(direction, **metadata)

    # -- one round --------------------------------------------------------

    def run_round(
        self, weights: FederatedWeights, round_index: int, parent_hash: str | None
    ) -> tuple[FederatedWeights, RoundResult | None, Checkpoint | None]:
        participants = self.select_participants(round_index)
        expectation = UpdateExpectation(
            round_index=round_index,
            label_space=tuple(self.label_space),
            feature_names=tuple(self.feature_names),
        )
        accepted = []
        rejected: list[UpdateDecision] = []
        failed: list[str] = []
        errors: list[str] = []
        attempts = 0
        bytes_up = 0
        bytes_down = 0
        payload_bytes = 0
        envelope_bytes = 0
        train_ms: list[float] = []
        started_aggregation = time.perf_counter()

        federated = self.scenario.kind is not ScenarioKind.CENTRALIZED
        for client_id in participants:
            client = next(
                item for item in self.clients if item.client_id == client_id
            )
            for _ in range(self.config.max_client_retries + 1):
                attempts += 1
                if federated:
                    down = self._message_bytes(
                        direction="down",
                        round_index=round_index,
                        client_id=client_id,
                        weights=weights,
                    )
                    bytes_down += down
                    payload_bytes += weights.payload_bytes
                    envelope_bytes += down - weights.payload_bytes
                try:
                    update = client.train(
                        weights,
                        round_index=round_index,
                        label_space=self.label_space,
                    )
                except FederatedClientError as error:
                    failed.append(client_id)
                    errors.append(error.code)
                    break
                if update is None:
                    failed.append(client_id)
                    errors.append("client_timeout")
                    break
                if federated:
                    sent = update.weights()
                    up = self._message_bytes(
                        direction="up",
                        round_index=round_index,
                        client_id=client_id,
                        weights=sent,
                        n_samples=update.n_samples,
                    )
                    bytes_up += up
                    payload_bytes += sent.payload_bytes
                    envelope_bytes += up - sent.payload_bytes
                decision = validate_update(
                    update,
                    expectation=expectation,
                    policy=self.aggregator.policy,
                    reference=weights,
                )
                if not decision.accepted:
                    rejected.append(decision)
                    errors.extend(decision.codes())
                    break
                accepted.append(update)
                train_ms.append(update.trained_ms)
                break
            else:  # pragma: no cover - loop always breaks
                failed.append(client_id)

        aggregation_seconds = time.perf_counter() - started_aggregation
        aggregate = None
        status: Literal["completed", "failed"] = "completed"
        if len(accepted) < self.config.min_successful_clients:
            status = "failed"
            errors.append("insufficient_successful_clients")
        else:
            try:
                aggregate = self.aggregator.aggregate(accepted, reference=weights)
            except AggregationError as error:
                status = "failed"
                errors.append(f"aggregation_error:{error}")

        updated = weights if aggregate is None else aggregate.weights
        metrics = evaluate_weights(
            weights=updated,
            features=self.test_dataset.features,
            labels=self.test_dataset.labels,
            label_space=self.label_space,
        )
        checkpoint: Checkpoint | None = None
        checkpoint_hash: str | None = None
        if status == "completed":
            checkpoint = Checkpoint(
                model_id=self.config.experiment_id,
                round_index=round_index,
                label_space=tuple(self.label_space),
                feature_names=tuple(self.feature_names),
                coefficients=tuple(
                    tuple(float(value) for value in row)
                    for row in updated.coefficients
                ),
                intercepts=tuple(float(value) for value in updated.intercepts),
                weights_hash=updated.digest(),
                parent_hash=parent_hash,
                metrics={
                    "test_accuracy": metrics.get("accuracy"),
                    "test_macro_f1": metrics.get("macro_f1"),
                },
                contributing_clients=(
                    aggregate.contributing_clients if aggregate is not None else ()
                ),
            ).with_hash()
            self.store.save(checkpoint)
            checkpoint_hash = checkpoint.checkpoint_hash

        result = RoundResult(
            round_index=round_index,
            status=status,
            participants=tuple(participants),
            successful=tuple(update.client_id for update in accepted),
            failed=tuple(sorted(set(failed))),
            rejected=tuple(rejected),
            attempts=attempts,
            aggregated_samples=(
                aggregate.total_samples if aggregate is not None else 0
            ),
            max_deviation=aggregate.max_deviation if aggregate is not None else None,
            test_accuracy=metrics.get("accuracy"),
            test_macro_f1=metrics.get("macro_f1"),
            mean_client_train_ms=float(np.mean(train_ms)) if train_ms else 0.0,
            aggregation_ms=aggregation_seconds * 1_000.0,
            bytes_up=bytes_up,
            bytes_down=bytes_down,
            weights_hash=updated.digest(),
            checkpoint_hash=checkpoint_hash,
            errors=tuple(sorted(set(errors))),
        )
        self._payload_bytes = payload_bytes
        self._envelope_bytes = envelope_bytes
        return updated, result, checkpoint

    # -- full scenario ----------------------------------------------------

    def run(self) -> FederatedRun:
        started = time.perf_counter()
        weights = FederatedWeights.zeros(
            len(self.label_space), len(self.feature_names)
        )
        rounds: list[RoundResult] = []
        parent_hash: str | None = None
        payload_bytes = 0
        envelope_bytes = 0
        for round_index in range(self.config.rounds):
            weights, result, checkpoint = self.run_round(
                weights, round_index, parent_hash
            )
            if result is None:  # pragma: no cover - run_round always returns one
                raise FederatedError("round produced no audit record")
            rounds.append(result)
            payload_bytes += self._payload_bytes
            envelope_bytes += self._envelope_bytes
            if checkpoint is not None:
                parent_hash = checkpoint.checkpoint_hash
        wall_seconds = time.perf_counter() - started

        accuracies = [
            (result.round_index, result.test_accuracy)
            for result in rounds
            if result.test_accuracy is not None
        ]
        best_round, best_accuracy = (
            max(accuracies, key=lambda item: item[1]) if accuracies else (None, None)
        )
        convergence = next(
            (
                result.round_index
                for result in rounds
                if result.test_accuracy is not None
                and result.test_accuracy >= self.config.target_accuracy
            ),
            None,
        )
        final = rounds[-1]
        client_accuracy: dict[str, float | None] = {}
        if self.scenario.kind is not ScenarioKind.CENTRALIZED:
            for client in self.clients:
                client_accuracy[client.client_id] = client.evaluate(
                    weights, label_space=self.label_space
                ).get("accuracy")
        paths = self.store.listing()
        self.store.prune(self.config.keep_last_checkpoints)
        return FederatedRun(
            scenario=self.scenario.name,
            kind=self.scenario.kind,
            n_clients=self.scenario.n_clients,
            iid=(
                self.scenario.iid
                if self.scenario.kind is not ScenarioKind.CENTRALIZED
                else False
            ),
            dirichlet_alpha=(
                self.scenario.dirichlet_alpha
                if not self.scenario.iid
                and self.scenario.kind is not ScenarioKind.CENTRALIZED
                else None
            ),
            participation_fraction=(
                self.scenario.participation_fraction
                if self.scenario.participation_fraction is not None
                else self.config.participation_fraction
            ),
            failure_rate=self.scenario.failure_rate,
            failure_kind=(
                self.scenario.failure_kind
                if self.scenario.failure_rate > 0.0
                else FailureKind.NONE
            ),
            rounds=tuple(rounds),
            convergence_round=convergence,
            best_round=best_round,
            best_accuracy=best_accuracy,
            final_accuracy=final.test_accuracy,
            final_macro_f1=final.test_macro_f1,
            completed_rounds=sum(1 for item in rounds if item.status == "completed"),
            failed_rounds=sum(1 for item in rounds if item.status == "failed"),
            client_failures=sum(len(item.failed) for item in rounds),
            rejected_updates=sum(len(item.rejected) for item in rounds),
            bytes_up=sum(item.bytes_up for item in rounds),
            bytes_down=sum(item.bytes_down for item in rounds),
            model_payload_bytes=payload_bytes,
            envelope_bytes=envelope_bytes,
            mean_client_train_ms=float(
                np.mean(
                    [
                        item.mean_client_train_ms
                        for item in rounds
                        if item.mean_client_train_ms > 0.0
                    ]
                    or [0.0]
                )
            ),
            total_client_train_seconds=float(
                sum(item.mean_client_train_ms * len(item.successful) for item in rounds)
                / 1_000.0
            ),
            total_aggregation_seconds=float(
                sum(item.aggregation_ms for item in rounds) / 1_000.0
            ),
            wall_seconds=wall_seconds,
            checkpoint_count=len(paths),
            final_weights_hash=weights.digest(),
            label_skew=self.label_skew,
            client_accuracy=client_accuracy,
        )


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------


def _digest_payload(
    config: FederatedConfig, runs: list[FederatedRun]
) -> dict[str, Any]:
    """Metrics that must reproduce exactly; timings are deliberately excluded."""
    return {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "config": config.model_dump(mode="json"),
        "runs": [
            {
                "scenario": run.scenario,
                "kind": run.kind.value,
                "n_clients": run.n_clients,
                "iid": run.iid,
                "dirichlet_alpha": run.dirichlet_alpha,
                "failure_rate": run.failure_rate,
                "convergence_round": run.convergence_round,
                "best_round": run.best_round,
                "best_accuracy": run.best_accuracy,
                "final_accuracy": run.final_accuracy,
                "final_macro_f1": run.final_macro_f1,
                "completed_rounds": run.completed_rounds,
                "failed_rounds": run.failed_rounds,
                "client_failures": run.client_failures,
                "rejected_updates": run.rejected_updates,
                "bytes_up": run.bytes_up,
                "bytes_down": run.bytes_down,
                "model_payload_bytes": run.model_payload_bytes,
                "envelope_bytes": run.envelope_bytes,
                "final_weights_hash": run.final_weights_hash,
                "accuracy_curve": [item.test_accuracy for item in run.rounds],
            }
            for run in runs
        ],
    }


def reproducibility_digest(config: FederatedConfig, runs: list[FederatedRun]) -> str:
    return sha256_bytes(canonical_json(_digest_payload(config, runs)))


def run_experiment(
    config: FederatedConfig | None = None,
    *,
    output_root: str | Path = "ml_engine/experiments",
    write: bool = True,
) -> dict[str, Any]:
    """Run every scenario and return a JSON-serializable record."""
    active = config or FederatedConfig()
    started = time.perf_counter()
    if write:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path(output_root) / f"{active.experiment_id}-{stamp}"
        suffix = 1
        while run_dir.exists():
            run_dir = Path(output_root) / f"{active.experiment_id}-{stamp}-{suffix}"
            suffix += 1
        run_dir.mkdir(parents=True, exist_ok=False)
    else:
        run_dir = None
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if run_dir is not None:
        checkpoint_root = run_dir / "checkpoints"
    else:
        temporary = tempfile.TemporaryDirectory(prefix="sentinelai-federated-")
        checkpoint_root = Path(temporary.name)
    runs: list[FederatedRun] = []
    try:
        for scenario in active.scenarios:
            server = FederatedServer(
                config=active,
                scenario=scenario,
                checkpoint_root=checkpoint_root,
            )
            runs.append(server.run())
    finally:
        if temporary is not None:
            temporary.cleanup()
    digest = reproducibility_digest(active, runs)
    elapsed = time.perf_counter() - started
    record: dict[str, Any] = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "experiment_id": active.experiment_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
            "cpu_count": os.cpu_count(),
        },
        "config": active.model_dump(mode="json"),
        "config_fingerprint": active.fingerprint(),
        "reproducibility_digest": digest,
        "duration_seconds": round(elapsed, 3),
        "runs": [run.model_dump(mode="json") for run in runs],
        "limitations": _limitations(),
    }
    if run_dir is not None:
        (run_dir / "run.json").write_text(
            json.dumps(record, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        (run_dir / "config.json").write_text(
            json.dumps(active.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (run_dir / "report.md").write_text(
            render_report(active, runs, digest=digest, elapsed=elapsed),
            encoding="utf-8",
        )
        record["run_dir"] = str(run_dir)
    return record


def _limitations() -> list[str]:
    return [
        "All clients are simulated in one process; no network, device or external organization participates.",
        "Synthetic class-conditional Gaussian data with a linearly separable structure; it does not represent real security telemetry.",
        "Federated averaging is not a privacy guarantee: updates are sent in the clear and carry information about local records.",
        "No differential privacy, secure aggregation, or trusted execution environment is applied.",
        "The model is a small multinomial-logistic reference learner; convergence behaviour will differ for deeper models.",
        "Client failures are injected deterministically as crash, timeout or corrupt-update events, not taken from real infrastructure.",
        "Timing and byte counts use a float32 payload plus a JSON envelope model; they exclude TLS, framing and retransmission overhead.",
        "One seed and one synthetic problem per scenario; comparisons are descriptive and not significance tests.",
        "Adaptive thresholds, authorization and policy decisions are outside this module and are never modified by it.",
    ]


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _fmt(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def _find(runs: list[FederatedRun], name: str) -> FederatedRun | None:
    return next((run for run in runs if run.scenario == name), None)


def render_report(
    config: FederatedConfig,
    runs: list[FederatedRun],
    *,
    digest: str,
    elapsed: float,
) -> str:
    centralized = _find(runs, "centralized")
    iid = [run for run in runs if run.kind is ScenarioKind.FEDERATED_IID]
    non_iid = [run for run in runs if run.kind is ScenarioKind.FEDERATED_NON_IID]
    failure = [run for run in runs if run.kind is ScenarioKind.FEDERATED_FAILURE]
    federated = [run for run in runs if run.kind is not ScenarioKind.CENTRALIZED]

    lines = [
        "# Federated learning study (federated-learning-v1)",
        "",
        f"Reproducibility digest: `{digest}`",
        f"Wall-clock duration: {elapsed:.1f}s",
        "",
        "Synthetic research evidence only. Every client is simulated locally, no",
        "external organization or device is contacted, and nothing here changes a",
        "security policy or authorization decision.",
        "",
        "## Protocol",
        "",
        (
            f"- Seed {config.seed}, {config.n_samples} training samples, "
            f"{config.test_samples} global test samples, "
            f"{config.n_features} features, {config.n_classes} classes."
        ),
        (
            f"- {config.rounds} rounds, {config.local_epochs} local full-batch "
            f"epochs, learning rate {config.learning_rate}, L2 {config.l2}."
        ),
        (
            f"- Participation fraction {config.participation_fraction}; "
            f"min successful clients {config.min_successful_clients}; "
            f"retries {config.max_client_retries}."
        ),
        f"- Target accuracy for convergence: {config.target_accuracy}.",
        "- Centralized baseline uses one data holder, the identical optimizer and",
        "  the same round/epoch schedule; it differs only in data locality and the",
        "  absence of aggregation.",
        "",
        "## Centralized versus federated",
        "",
        "| Scenario | Clients | Final acc. | Final macro-F1 | Rounds to target | Best acc. |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for run in ([centralized] if centralized is not None else []) + iid:
        if run is None:
            continue
        lines.append(
            f"| {run.scenario} | {run.n_clients} | {_fmt(run.final_accuracy)} | "
            f"{_fmt(run.final_macro_f1)} | "
            f"{run.convergence_round if run.convergence_round is not None else 'not reached'} | "
            f"{_fmt(run.best_accuracy)} |"
        )

    lines += [
        "",
        "## IID versus non-IID",
        "",
        "| Scenario | Clients | Alpha | Mean label share | Missing labels | Final acc. | Final macro-F1 | Worst client acc. |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in iid + non_iid:
        worst = min(
            (value for value in run.client_accuracy.values() if value is not None),
            default=None,
        )
        lines.append(
            f"| {run.scenario} | {run.n_clients} | "
            f"{_fmt(run.dirichlet_alpha, 2) if run.dirichlet_alpha is not None else 'n/a'} | "
            f"{_fmt(run.label_skew.get('mean_majority_share'))} | "
            f"{int(run.label_skew.get('clients_with_missing_labels', 0))} | "
            f"{_fmt(run.final_accuracy)} | {_fmt(run.final_macro_f1)} | {_fmt(worst)} |"
        )

    lines += [
        "",
        "## Client-count and participation scaling",
        "",
        "| Scenario | Clients | Participation | Final acc. | Convergence round | Bytes total | Round time (s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in sorted(federated, key=lambda item: (item.kind.value, item.n_clients)):
        round_time = (
            run.wall_seconds / config.rounds if config.rounds else 0.0
        )
        lines.append(
            f"| {run.scenario} | {run.n_clients} | "
            f"{run.participation_fraction:.0%} | {_fmt(run.final_accuracy)} | "
            f"{run.convergence_round if run.convergence_round is not None else 'not reached'} | "
            f"{run.bytes_total / 1024.0:.1f} KiB | {round_time:.3f} |"
        )

    lines += [
        "",
        "## Client failure handling",
        "",
        "| Scenario | Failure rate | Client failures | Failed rounds | Rejected updates | Final acc. |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for run in failure:
        lines.append(
            f"| {run.scenario} | {run.failure_rate:.2f} | {run.client_failures} | "
            f"{run.failed_rounds} | {run.rejected_updates} | {_fmt(run.final_accuracy)} |"
        )

    lines += [
        "",
        "## Communication and compute",
        "",
        "| Scenario | Payload (KiB) | Envelope (KiB) | Total (KiB) | Per round (KiB) | Client train (ms) | Aggregation (s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in federated:
        per_round = run.bytes_total / max(config.rounds, 1) / 1024.0
        lines.append(
            f"| {run.scenario} | {run.model_payload_bytes / 1024.0:.1f} | "
            f"{run.envelope_bytes / 1024.0:.1f} | {run.bytes_total / 1024.0:.1f} | "
            f"{per_round:.2f} | {run.mean_client_train_ms:.2f} | "
            f"{run.total_aggregation_seconds:.3f} |"
        )

    lines += ["", "## Measured findings", ""]
    lines += _findings(config, centralized, iid, non_iid, failure, federated)
    lines += [
        "",
        "## Privacy limitations",
        "",
        "- **Federated averaging does not guarantee privacy.** It avoids sending raw",
        "  records, but each update is a function of the client's local data.",
        "- No differential privacy noise, secure aggregation, or confidential",
        "  computing is applied here. A server, or any observer of the channel,",
        "  sees each client's parameter update.",
        "- Model updates can leak training examples through gradient inversion and",
        "  membership-inference attacks, especially with small models and many",
        "  rounds. Update validation checks integrity and scale, not privacy.",
        "- Deterministic training and full participation make linkage easier. The",
        "  study does not measure leakage; it only documents the assumption.",
        "- The module is optional research code and is not wired into gateway",
        "  authorization, policy decisions or production model promotion.",
        "",
        "## Reproduction",
        "",
        "```bash",
        (
            "python -m ml_engine.federated_learning.server "
            "--config ml_engine/configs/federated_v1.json"
        ),
        "```",
        "",
        "The configuration is committed; the digest reproduces exactly, while",
        "timing fields legitimately vary between runs.",
        "",
        "## Limitations",
        "",
    ]
    lines += [f"- {item}" for item in _limitations()]
    return "\n".join(lines) + "\n"


def _findings(
    config: FederatedConfig,
    centralized: FederatedRun | None,
    iid: list[FederatedRun],
    non_iid: list[FederatedRun],
    failure: list[FederatedRun],
    federated: list[FederatedRun],
) -> list[str]:
    findings: list[str] = []
    full_iid = [run for run in iid if run.participation_fraction >= 1.0]
    partial_iid = [run for run in iid if run.participation_fraction < 1.0]
    if centralized is not None and full_iid:
        best_iid = max(full_iid, key=lambda run: run.final_accuracy or 0.0)
        delta = (best_iid.final_accuracy or 0.0) - (centralized.final_accuracy or 0.0)
        findings.append(
            f"- Centralized final accuracy was {_fmt(centralized.final_accuracy)}; "
            f"the best full-participation federated IID run ({best_iid.scenario}) "
            f"reached {_fmt(best_iid.final_accuracy)}, a difference of "
            f"{delta:+.4f}."
        )
    if iid and non_iid:
        iid_mean = float(np.mean([run.final_accuracy or 0.0 for run in iid]))
        non_iid_mean = float(
            np.mean([run.final_accuracy or 0.0 for run in non_iid])
        )
        findings.append(
            f"- Mean final accuracy across IID runs was {iid_mean:.4f} and across "
            f"label-skewed runs {non_iid_mean:.4f} "
            f"({non_iid_mean - iid_mean:+.4f})."
        )
        worst = min(non_iid, key=lambda run: run.final_accuracy or 0.0)
        findings.append(
            f"- The weakest non-IID configuration was {worst.scenario} "
            f"(alpha {worst.dirichlet_alpha}) at {_fmt(worst.final_accuracy)} with "
            f"mean majority-label share "
            f"{_fmt(worst.label_skew.get('mean_majority_share'))}."
        )
    if full_iid:
        ordered = sorted(full_iid, key=lambda run: run.n_clients)
        findings.append(
            "- Full-participation IID accuracy by client count: "
            + ", ".join(
                f"{run.n_clients} clients {_fmt(run.final_accuracy)}"
                for run in ordered
            )
            + "."
        )
    for run in partial_iid:
        baseline = next(
            (
                item
                for item in full_iid
                if item.n_clients == run.n_clients and item.iid == run.iid
            ),
            None,
        )
        findings.append(
            f"- At {run.participation_fraction:.0%} participation "
            f"({run.scenario}) final accuracy was {_fmt(run.final_accuracy)}"
            + (
                f" versus {_fmt(baseline.final_accuracy)} at full participation."
                if baseline is not None
                else "."
            )
        )
    if failure:
        run = failure[0]
        baseline = next(
            (
                item
                for item in non_iid + iid
                if item.n_clients == run.n_clients
                and item.iid == run.iid
                and (item.dirichlet_alpha or 0.0) == (run.dirichlet_alpha or 0.0)
            ),
            None,
        )
        if baseline is not None:
            findings.append(
                f"- With {run.failure_rate:.0%} simulated crashes, "
                f"{run.client_failures} client-round failures and "
                f"{run.failed_rounds} failed rounds occurred; final accuracy "
                f"was {_fmt(run.final_accuracy)} versus "
                f"{_fmt(baseline.final_accuracy)} for {baseline.scenario} "
                "without failures."
            )
    if federated:
        total_bytes = sum(run.bytes_total for run in federated)
        envelope = sum(run.envelope_bytes for run in federated)
        findings.append(
            f"- The study moved {total_bytes / 1024.0:.1f} KiB of simulated traffic "
            f"across {len(federated)} federated scenarios; "
            f"{100.0 * envelope / max(total_bytes, 1):.1f}% was JSON envelope "
            "rather than parameter payload."
        )
        findings.append(
            f"- Largest model payload was {federated[0].model_payload_bytes} bytes "
            f"per direction for {config.n_classes} classes x {config.n_features} "
            "features plus intercepts."
        )
    return findings


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the SentinelAI X simulated federated-learning study."
    )
    parser.add_argument("--output", default="ml_engine/experiments")
    parser.add_argument(
        "--config",
        default=None,
        help="Path to a JSON configuration; defaults match the code defaults.",
    )
    parser.add_argument("--no-write", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.config:
        payload = json.loads(Path(arguments.config).read_text(encoding="utf-8"))
        config = FederatedConfig(**payload)
    else:
        config = FederatedConfig()
    record = run_experiment(
        config, output_root=arguments.output, write=not arguments.no_write
    )
    print(f"digest={record['reproducibility_digest']}")
    print(f"duration={record['duration_seconds']}s")
    for run in record["runs"]:
        print(
            f"{run['scenario']}: acc={run['final_accuracy']} "
            f"f1={run['final_macro_f1']} bytes={run['bytes_up'] + run['bytes_down']}"
        )
    if "run_dir" in record:
        print(f"run_dir={record['run_dir']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "EXPERIMENT_SCHEMA_VERSION",
    "FederatedConfig",
    "FederatedError",
    "FederatedRun",
    "FederatedScenario",
    "FederatedServer",
    "RoundResult",
    "ScenarioKind",
    "main",
    "render_report",
    "reproducibility_digest",
    "run_experiment",
]
