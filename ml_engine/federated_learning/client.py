"""Simulated federated clients over synthetic, locally held partitions.

Every client in this module is an in-process simulation. No network, socket,
device or external organization is contacted, and no dataset leaves the process
except as an aggregate model update.

The module provides:

* a seeded synthetic classification dataset;
* IID and label-skewed (Dirichlet) partitioning of that dataset;
* deterministic local full-batch training from the global parameters;
* local evaluation;
* deterministic client failure injection (crash, timeout, corrupt update).

Training uses the same multinomial-logistic objective as the centralized
baseline so a comparison isolates data locality and aggregation rather than
model capacity.
"""
from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

import numpy as np

from ml_engine.adaptive_learning.model_update import macro_metrics
from ml_engine.federated_learning.aggregation import (
    AggregationError,
    FederatedWeights,
    ModelUpdate,
    build_update,
)


class FederatedClientError(RuntimeError):
    """A simulated client could not produce a valid update."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


class FailureKind(str, Enum):
    """Deterministic simulated failure modes for robustness testing."""

    NONE = "none"
    CRASH = "crash"
    TIMEOUT = "timeout"
    CORRUPT = "corrupt"


# ---------------------------------------------------------------------------
# Synthetic data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SyntheticDataset:
    """Seeded synthetic classification data held in memory."""

    features: np.ndarray
    labels: np.ndarray
    label_space: tuple[str, ...]
    feature_names: tuple[str, ...]

    def __post_init__(self) -> None:
        features = np.asarray(self.features, dtype=np.float64)
        labels = np.asarray(self.labels, dtype=object)
        if features.ndim != 2 or labels.ndim != 1:
            raise AggregationError("features must be a matrix and labels a vector")
        if features.shape[0] != labels.shape[0]:
            raise AggregationError("one label is required per feature row")
        object.__setattr__(self, "features", features)
        object.__setattr__(self, "labels", labels)

    def __len__(self) -> int:
        return int(self.features.shape[0])


def generate_synthetic_dataset(
    *,
    seed: int,
    n_samples: int,
    n_features: int,
    n_classes: int,
    noise: float = 1.0,
    separation: float = 2.6,
) -> SyntheticDataset:
    """Generate a class-conditional Gaussian problem.

    Class centres are fixed unit directions scaled by ``separation``; labels are
    uniform. The problem is linearly separable at this noise level, so accuracy
    differences reflect the training protocol rather than model capacity.
    """
    if n_samples < 10 or n_features < 2 or n_classes < 2:
        raise AggregationError("dataset needs >=10 samples, >=2 features, >=2 classes")
    direction_rng = np.random.default_rng(seed + 7_919)
    centres = np.zeros((n_classes, n_features), dtype=np.float64)
    for index in range(n_classes):
        direction = direction_rng.normal(size=n_features)
        direction /= max(float(np.linalg.norm(direction)), 1e-12)
        centres[index] = direction * (separation + 0.25 * index)
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, n_classes, size=n_samples)
    features = centres[indices] + rng.normal(0.0, noise, size=(n_samples, n_features))
    label_space = tuple(f"class_{index}" for index in range(n_classes))
    labels = np.asarray([label_space[index] for index in indices], dtype=object)
    return SyntheticDataset(
        features=features,
        labels=labels,
        label_space=label_space,
        feature_names=tuple(f"f{index}" for index in range(n_features)),
    )


# ---------------------------------------------------------------------------
# Partitioning
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClientShard:
    """One client's local data and its measured label skew."""

    client_id: str
    feature_names: tuple[str, ...]
    features: np.ndarray
    labels: np.ndarray
    label_counts: dict[str, int]

    @property
    def n_samples(self) -> int:
        return int(self.features.shape[0])

    @property
    def missing_labels(self) -> tuple[str, ...]:
        return tuple(
            label for label, count in self.label_counts.items() if count == 0
        )

    @property
    def majority_share(self) -> float:
        if not self.n_samples:
            return 0.0
        return max(self.label_counts.values()) / self.n_samples

    def normalised_entropy(self) -> float:
        """Label entropy divided by the maximum entropy (1.0 = IID-like)."""
        counts = np.asarray(
            [count for count in self.label_counts.values() if count > 0],
            dtype=np.float64,
        )
        if counts.size <= 1:
            return 0.0
        probabilities = counts / counts.sum()
        entropy = float(-np.sum(probabilities * np.log(probabilities)))
        return entropy / math.log(len(self.label_counts))


def _shard(
    client_id: str,
    features: np.ndarray,
    labels: np.ndarray,
    label_space: Sequence[str],
    feature_names: Sequence[str],
) -> ClientShard:
    counts = {label: 0 for label in label_space}
    for label in labels.tolist():
        counts[str(label)] = counts.get(str(label), 0) + 1
    return ClientShard(
        client_id=client_id,
        feature_names=tuple(feature_names),
        features=features,
        labels=labels,
        label_counts=counts,
    )


def split_train_test(
    dataset: SyntheticDataset, test_samples: int, *, seed: int
) -> tuple[SyntheticDataset, SyntheticDataset]:
    """Hold out a global test partition that no client ever receives."""
    if not 0 < test_samples < len(dataset):
        raise AggregationError("test_samples must leave at least one training row")
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(dataset))
    test_index = order[:test_samples]
    train_index = order[test_samples:]
    return (
        SyntheticDataset(
            dataset.features[train_index],
            dataset.labels[train_index],
            dataset.label_space,
            dataset.feature_names,
        ),
        SyntheticDataset(
            dataset.features[test_index],
            dataset.labels[test_index],
            dataset.label_space,
            dataset.feature_names,
        ),
    )


def partition_iid(
    dataset: SyntheticDataset, *, n_clients: int, seed: int
) -> list[ClientShard]:
    """Split uniformly at random; label proportions stay close to the global prior."""
    if n_clients < 1 or n_clients > len(dataset):
        raise AggregationError("n_clients must be between 1 and the dataset size")
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(dataset))
    chunks = np.array_split(order, n_clients)
    return [
        _shard(
            f"client-{index:02d}",
            dataset.features[chunk],
            dataset.labels[chunk],
            dataset.label_space,
            dataset.feature_names,
        )
        for index, chunk in enumerate(chunks)
    ]


def partition_dirichlet(
    dataset: SyntheticDataset,
    *,
    n_clients: int,
    alpha: float,
    seed: int,
    min_samples: int = 10,
) -> list[ClientShard]:
    """Label-skewed split: per-class proportions drawn from Dirichlet(alpha).

    Small ``alpha`` concentrates each class on few clients, producing the
    non-IID regime federated averaging is known to handle poorly. Clients below
    ``min_samples`` are topped up deterministically from the largest client so
    every participant can train.
    """
    if n_clients < 2 or n_clients > len(dataset):
        raise AggregationError("n_clients must be between 2 and the dataset size")
    if alpha <= 0.0:
        raise AggregationError("alpha must be positive")
    rng = np.random.default_rng(seed)
    buckets: list[list[int]] = [[] for _ in range(n_clients)]
    for label in dataset.label_space:
        indices = np.flatnonzero(dataset.labels == label)
        if indices.size == 0:
            continue
        rng.shuffle(indices)
        proportions = rng.dirichlet(np.full(n_clients, alpha))
        # floor allocation, then distribute the remainder by largest fraction
        raw = proportions * indices.size
        counts = np.floor(raw).astype(int)
        remainder = indices.size - int(counts.sum())
        if remainder > 0:
            order = np.argsort(-(raw - counts))
            for position in order[:remainder]:
                counts[int(position)] += 1
        start = 0
        for client_index, count in enumerate(counts.tolist()):
            if count:
                buckets[client_index].extend(indices[start : start + count].tolist())
            start += count

    for _ in range(n_clients * 4):
        sizes = [len(bucket) for bucket in buckets]
        smallest = int(np.argmin(sizes))
        if sizes[smallest] >= min_samples:
            break
        largest = int(np.argmax(sizes))
        if sizes[largest] <= min_samples or largest == smallest:
            break
        move = min(min_samples - sizes[smallest], sizes[largest] - min_samples)
        moved = buckets[largest][:move]
        del buckets[largest][:move]
        buckets[smallest].extend(moved)

    shards: list[ClientShard] = []
    for index, bucket in enumerate(buckets):
        order = np.asarray(bucket, dtype=np.int64)
        if order.size == 0:
            raise AggregationError(
                f"client {index} received no samples; raise min_samples or alpha"
            )
        shards.append(
            _shard(
                f"client-{index:02d}",
                dataset.features[order],
                dataset.labels[order],
                dataset.label_space,
                dataset.feature_names,
            )
        )
    return shards


def label_skew_summary(shards: Sequence[ClientShard]) -> dict[str, float]:
    """Aggregate skew diagnostics for a partition."""
    shares = [shard.majority_share for shard in shards]
    entropies = [shard.normalised_entropy() for shard in shards]
    missing = sum(1 for shard in shards if shard.missing_labels)
    return {
        "mean_majority_share": float(np.mean(shares)),
        "max_majority_share": float(np.max(shares)),
        "mean_normalised_entropy": float(np.mean(entropies)),
        "clients_with_missing_labels": float(missing),
        "min_client_samples": float(min(shard.n_samples for shard in shards)),
        "max_client_samples": float(max(shard.n_samples for shard in shards)),
    }


# ---------------------------------------------------------------------------
# Local training and evaluation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LocalTrainingConfig:
    """Local optimiser settings, identical on every client."""

    epochs: int = 2
    learning_rate: float = 0.5
    l2: float = 1e-4

    def __post_init__(self) -> None:
        if self.epochs < 1:
            raise AggregationError("local epochs must be at least 1")
        if self.learning_rate <= 0.0:
            raise AggregationError("learning rate must be positive")


def label_indices(labels: Sequence[str], label_space: Sequence[str]) -> np.ndarray:
    mapping = {label: index for index, label in enumerate(label_space)}
    unknown = sorted({str(label) for label in labels} - set(mapping))
    if unknown:
        raise AggregationError(f"labels outside the global label space: {unknown}")
    return np.asarray([mapping[str(label)] for label in labels], dtype=np.int64)


def predict_proba(weights: FederatedWeights, features: np.ndarray) -> np.ndarray:
    matrix = np.asarray(features, dtype=np.float64)
    if matrix.ndim != 2 or matrix.shape[1] != weights.n_features:
        raise AggregationError("feature matrix does not match the model")
    logits = matrix @ weights.coefficients.T + weights.intercepts
    logits -= logits.max(axis=1, keepdims=True)
    exponentials = np.exp(logits)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def train_local(
    *,
    weights: FederatedWeights,
    features: np.ndarray,
    labels: np.ndarray,
    label_space: Sequence[str],
    config: LocalTrainingConfig,
) -> FederatedWeights:
    """Run ``config.epochs`` full-batch SGD epochs starting from ``weights``.

    The function is deterministic: there is no shuffling, dropout or random
    initialisation. Given the same global parameters and shard it always
    returns the same update, which is what makes the study reproducible.
    """
    matrix = np.asarray(features, dtype=np.float64)
    if matrix.shape[0] == 0:
        raise AggregationError("a client shard cannot be empty")
    if matrix.shape[1] != weights.n_features:
        raise AggregationError("shard features do not match the global model")
    targets = np.eye(len(label_space))[label_indices(labels, label_space)]
    coefficients = weights.coefficients.copy()
    intercepts = weights.intercepts.copy()
    for _ in range(config.epochs):
        probabilities = _softmax(matrix @ coefficients.T + intercepts)
        error = probabilities - targets
        gradient_w = error.T @ matrix / matrix.shape[0] + config.l2 * coefficients
        gradient_b = error.mean(axis=0)
        coefficients -= config.learning_rate * gradient_w
        intercepts -= config.learning_rate * gradient_b
    return FederatedWeights(coefficients, intercepts)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exponentials = np.exp(shifted)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def evaluate_weights(
    *,
    weights: FederatedWeights,
    features: np.ndarray,
    labels: np.ndarray,
    label_space: Sequence[str],
) -> dict[str, float | int | None]:
    """Accuracy and macro metrics for one held-out slice."""
    probabilities = predict_proba(weights, features)
    predicted = np.asarray(label_space, dtype=object)[np.argmax(probabilities, axis=1)]
    truth = np.asarray(labels, dtype=object)
    metrics = macro_metrics(truth, predicted)
    return {
        "n_samples": int(truth.size),
        "accuracy": metrics.get("accuracy"),
        "macro_f1": metrics.get("macro_f1"),
        "false_positive_rate_macro": metrics.get("false_positive_rate_macro"),
    }


# ---------------------------------------------------------------------------
# Client simulation
# ---------------------------------------------------------------------------


def failure_schedule(
    client_ids: Sequence[str],
    *,
    rounds: int,
    rate: float,
    seed: int,
) -> dict[str, frozenset[int]]:
    """Deterministic per-client failing rounds for a given failure rate."""
    if not 0.0 <= rate <= 1.0:
        raise AggregationError("failure rate must be in [0, 1]")
    if rate == 0.0:
        return {client_id: frozenset() for client_id in client_ids}
    schedule: dict[str, frozenset[int]] = {}
    for position, client_id in enumerate(client_ids):
        rng = np.random.default_rng(seed + 104_729 * (position + 1))
        schedule[client_id] = frozenset(
            round_index for round_index in range(rounds) if rng.random() < rate
        )
    return schedule


class FederatedClient:
    """One simulated participant with a fixed local shard.

    A client never receives another client's records, the global test set or
    the server's checkpoints. It sees only the global parameters and its own
    data, which is the minimum needed for local training.
    """

    def __init__(
        self,
        *,
        shard: ClientShard,
        training: LocalTrainingConfig,
        failure_kind: FailureKind = FailureKind.NONE,
        fail_rounds: frozenset[int] = frozenset(),
    ) -> None:
        self.shard = shard
        self.training = training
        self.failure_kind = failure_kind
        self.fail_rounds = fail_rounds
        self.train_calls = 0
        self.failed_calls = 0

    @property
    def client_id(self) -> str:
        return self.shard.client_id

    def _maybe_fail(self, round_index: int) -> None:
        if round_index not in self.fail_rounds:
            return
        self.failed_calls += 1
        if self.failure_kind is FailureKind.CRASH:
            raise FederatedClientError(
                f"{self.client_id} crashed in round {round_index}",
                code="client_crash",
            )
        if self.failure_kind is FailureKind.TIMEOUT:
            raise FederatedClientError(
                f"{self.client_id} timed out in round {round_index}",
                code="client_timeout",
            )
        if self.failure_kind is FailureKind.CORRUPT:
            return

    def train(
        self,
        global_weights: FederatedWeights,
        *,
        round_index: int,
        label_space: Sequence[str],
    ) -> ModelUpdate | None:
        """Train locally and return a signed update, or ``None`` on timeout."""
        self.train_calls += 1
        self._maybe_fail(round_index)
        if round_index in self.fail_rounds and self.failure_kind is FailureKind.TIMEOUT:
            return None
        started = time.perf_counter()
        local = train_local(
            weights=global_weights,
            features=self.shard.features,
            labels=self.shard.labels,
            label_space=label_space,
            config=self.training,
        )
        elapsed_ms = (time.perf_counter() - started) * 1_000.0
        if round_index in self.fail_rounds and self.failure_kind is FailureKind.CORRUPT:
            # A well-formed envelope whose parameters are wildly out of scale:
            # structurally valid, numerically implausible.
            local = FederatedWeights(
                local.coefficients * 10_000.0, local.intercepts * 10_000.0
            )
        return build_update(
            client_id=self.client_id,
            round_index=round_index,
            n_samples=self.shard.n_samples,
            local_epochs=self.training.epochs,
            label_space=label_space,
            feature_names=self.shard.feature_names,
            weights=local,
            trained_ms=elapsed_ms,
        )

    def evaluate(
        self, weights: FederatedWeights, *, label_space: Sequence[str]
    ) -> dict[str, float | int | None]:
        """Evaluate the global model on this client's local shard."""
        return evaluate_weights(
            weights=weights,
            features=self.shard.features,
            labels=self.shard.labels,
            label_space=label_space,
        )


__all__ = [
    "ClientShard",
    "FailureKind",
    "FederatedClient",
    "FederatedClientError",
    "LocalTrainingConfig",
    "SyntheticDataset",
    "evaluate_weights",
    "failure_schedule",
    "generate_synthetic_dataset",
    "label_indices",
    "label_skew_summary",
    "partition_dirichlet",
    "partition_iid",
    "predict_proba",
    "split_train_test",
    "train_local",
]
