"""Tests for the experimental federated-learning module.

These tests cover the mechanics that make the study meaningful rather than its
research conclusions: parameter hashing, sample-weighted averaging, rejection of
untrusted updates, partitioning, local training, round coordination, failure
handling, checkpoint integrity, communication accounting and reproducibility.
No test contacts a network or an external organization.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from ml_engine.federated_learning.aggregation import (
    AggregationError,
    Checkpoint,
    CheckpointStore,
    FedAvgAggregator,
    FederatedWeights,
    ModelUpdate,
    UpdateDecision,
    UpdateExpectation,
    UpdateValidationPolicy,
    ValidationIssue,
    build_update,
    validate_update,
)
from ml_engine.federated_learning.client import (
    FailureKind,
    LocalTrainingConfig,
    evaluate_weights,
    failure_schedule,
    generate_synthetic_dataset,
    partition_dirichlet,
    partition_iid,
    split_train_test,
    train_local,
)
from ml_engine.federated_learning.server import (
    FederatedConfig,
    FederatedScenario,
    FederatedServer,
    ScenarioKind,
    reproducibility_digest,
    run_experiment,
)

LABELS = ("a", "b", "c")
FEATURES = ("f0", "f1", "f2")


def _weights(value: float) -> FederatedWeights:
    return FederatedWeights(
        np.full((3, 3), value, dtype=np.float64),
        np.full(3, value, dtype=np.float64),
    )


def _update(
    client_id: str,
    *,
    weights: FederatedWeights | None = None,
    n_samples: int = 10,
    round_index: int = 0,
    labels: tuple[str, ...] = LABELS,
    features: tuple[str, ...] = FEATURES,
    epochs: int = 1,
) -> ModelUpdate:
    return build_update(
        client_id=client_id,
        round_index=round_index,
        n_samples=n_samples,
        local_epochs=epochs,
        label_space=labels,
        feature_names=features,
        weights=weights or _weights(0.1),
    )


def _expectation(round_index: int = 0) -> UpdateExpectation:
    return UpdateExpectation(
        round_index=round_index,
        label_space=LABELS,
        feature_names=FEATURES,
    )


def _config(**overrides) -> FederatedConfig:
    payload: dict[str, object] = {
        "seed": 5,
        "rounds": 3,
        "local_epochs": 2,
        "n_samples": 600,
        "test_samples": 200,
        "n_features": 6,
        "n_classes": 3,
        "separation": 1.6,
        "target_accuracy": 0.5,
        "keep_last_checkpoints": 2,
        "scenarios": (
            FederatedScenario(
                name="fed4", kind=ScenarioKind.FEDERATED_IID, n_clients=4
            ),
        ),
    }
    payload.update(overrides)
    return FederatedConfig(**payload)


def _dataset():
    pooled = generate_synthetic_dataset(
        seed=3, n_samples=800, n_features=6, n_classes=3, separation=1.6
    )
    return split_train_test(pooled, 200, seed=4)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def test_parameter_hash_is_stable_and_detects_change():
    first = _weights(0.25)
    assert first.digest() == _weights(0.25).digest()
    assert first.digest() != _weights(0.26).digest()
    assert first.n_parameters == 12
    assert first.payload_bytes == 48


def test_fedavg_is_sample_weighted():
    aggregator = FedAvgAggregator()
    result = aggregator.aggregate(
        [
            _update("a", weights=_weights(1.0), n_samples=300),
            _update("b", weights=_weights(3.0), n_samples=100),
        ],
        reference=_weights(0.0),
    )
    assert result.total_samples == 400
    assert np.allclose(result.weights.coefficients, 1.5)
    assert np.allclose(result.weights.intercepts, 1.5)
    assert result.contributing_clients == ("a", "b")
    assert result.max_deviation > 0.0


def _non_finite_update(client_id: str = "a") -> ModelUpdate:
    return ModelUpdate(
        client_id=client_id,
        round_index=0,
        n_samples=10,
        local_epochs=1,
        label_space=LABELS,
        feature_names=FEATURES,
        coefficients=((float("nan"), 1.0, 1.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        intercepts=(0.0, 0.0, 0.0),
        weights_hash="pending",
    ).with_hash()


def _checkpoint(round_index: int) -> Checkpoint:
    weights = FederatedWeights(
        np.asarray([[0.1], [0.2]], dtype=np.float64),
        np.asarray([0.0, 0.1], dtype=np.float64),
    )
    return Checkpoint(
        model_id="m",
        round_index=round_index,
        label_space=("a", "b"),
        feature_names=("f0",),
        coefficients=tuple(tuple(row) for row in weights.coefficients),
        intercepts=tuple(weights.intercepts),
        weights_hash=weights.digest(),
        metrics={"test_accuracy": 0.5},
    ).with_hash()


def test_fedavg_rejects_empty_duplicate_and_non_finite_updates():
    aggregator = FedAvgAggregator()
    with pytest.raises(AggregationError):
        aggregator.aggregate([], reference=_weights(0.0))
    with pytest.raises(AggregationError):
        aggregator.aggregate(
            [_update("a"), _update("a", weights=_weights(0.2))],
            reference=_weights(0.0),
        )
    with pytest.raises(AggregationError):
        aggregator.aggregate(
            [_non_finite_update("b")], reference=_weights(0.0)
        )


def test_validation_accepts_a_genuine_update():
    decision = validate_update(_update("a"), expectation=_expectation())
    assert decision.accepted is True
    assert decision.issues == ()


def test_update_decision_rejects_inconsistent_acceptance():
    issue = ValidationIssue(
        code="hash_mismatch", detail="update content does not match its hash"
    )
    accepted = UpdateDecision(client_id="a", accepted=True, issues=())
    assert accepted.accepted is True
    with pytest.raises(ValueError):
        UpdateDecision(client_id="a", accepted=True, issues=(issue,))
    with pytest.raises(ValueError):
        UpdateDecision(client_id="a", accepted=False, issues=())


def test_validation_rejects_tampered_hash_and_stale_round():
    genuine = _update("a")
    tampered = genuine.model_copy(
        update={"coefficients": ((9.0, 9.0, 9.0),) * 3}
    )
    assert validate_update(tampered, expectation=_expectation()).codes() == (
        "hash_mismatch",
    )
    stale = _update("a", round_index=2)
    assert "stale_round" in validate_update(
        stale, expectation=_expectation(round_index=3)
    ).codes()


def test_validation_rejects_schema_drift_and_non_finite_values():
    wrong_labels = _update("a", labels=("a", "b"))
    assert "schema_mismatch" in validate_update(
        wrong_labels, expectation=_expectation()
    ).codes()
    codes = validate_update(
        _non_finite_update(), expectation=_expectation()
    ).codes()
    assert "non_finite" in codes
    assert "hash_mismatch" not in codes


def test_validation_rejects_out_of_scale_updates():
    scaled = _update("a", weights=_weights(10_000.0))
    decision = validate_update(
        scaled,
        expectation=_expectation(),
        policy=UpdateValidationPolicy(max_abs_weight=25.0),
    )
    assert decision.accepted is False
    assert "weight_norm_exceeded" in decision.codes()


# ---------------------------------------------------------------------------
# Clients and partitioning
# ---------------------------------------------------------------------------


def test_iid_partition_covers_each_row_once():
    train, _ = _dataset()
    shards = partition_iid(train, n_clients=5, seed=9)
    assert len(shards) == 5
    combined = np.sort(np.concatenate([shard.features[:, 0] for shard in shards]))
    assert np.allclose(combined, np.sort(train.features[:, 0]))
    assert sum(shard.n_samples for shard in shards) == len(train)
    assert all(shard.feature_names == train.feature_names for shard in shards)


def test_dirichlet_partition_is_deterministic_and_label_skewed():
    train, _ = _dataset()
    first = partition_dirichlet(train, n_clients=6, alpha=0.05, seed=11)
    second = partition_dirichlet(train, n_clients=6, alpha=0.05, seed=11)
    assert [shard.n_samples for shard in first] == [
        shard.n_samples for shard in second
    ]
    assert sum(shard.n_samples for shard in first) == len(train)
    assert max(shard.majority_share for shard in first) > 0.5
    assert any(shard.missing_labels for shard in first)
    assert all(shard.n_samples >= 10 for shard in first)


def test_local_training_improves_on_the_zero_model():
    train, test = _dataset()
    zeros = FederatedWeights.zeros(3, 6)
    before = evaluate_weights(
        weights=zeros,
        features=test.features,
        labels=test.labels,
        label_space=train.label_space,
    )
    trained = train_local(
        weights=zeros,
        features=train.features,
        labels=train.labels,
        label_space=train.label_space,
        config=LocalTrainingConfig(epochs=40, learning_rate=0.5),
    )
    after = evaluate_weights(
        weights=trained,
        features=test.features,
        labels=test.labels,
        label_space=train.label_space,
    )
    assert before["accuracy"] is not None and before["accuracy"] < 0.5
    assert after["accuracy"] is not None and after["accuracy"] > 0.7


def test_failure_schedule_is_deterministic_and_rate_aware():
    schedule = failure_schedule(
        ["c0", "c1", "c2", "c3"], rounds=20, rate=0.25, seed=2
    )
    assert schedule == failure_schedule(
        ["c0", "c1", "c2", "c3"], rounds=20, rate=0.25, seed=2
    )
    scheduled = sum(len(value) for value in schedule.values())
    assert 0 < scheduled < 6 * 20
    assert failure_schedule(["c0"], rounds=5, rate=0.0, seed=1)["c0"] == frozenset()


# ---------------------------------------------------------------------------
# Coordination, failures and checkpoints
# ---------------------------------------------------------------------------


def test_round_produces_checkpoint_chain_and_verified_hashes(tmp_path):
    config = _config(rounds=4)
    server = FederatedServer(
        config=config, scenario=config.scenarios[0], checkpoint_root=tmp_path
    )
    run = server.run()
    assert run.completed_rounds == 4
    assert run.failed_rounds == 0
    paths = server.store.listing()
    assert len(paths) == config.keep_last_checkpoints
    checkpoints = [server.store.verify(path) for path in paths]
    for checkpoint in checkpoints:
        assert checkpoint.weights_hash == checkpoint.weights().digest()
    assert checkpoints[-1].parent_hash is not None
    assert run.final_weights_hash == checkpoints[-1].weights_hash


def test_client_crash_is_skipped_and_round_completes(tmp_path):
    scenario = FederatedScenario(
        name="crash",
        kind=ScenarioKind.FEDERATED_FAILURE,
        n_clients=6,
        failure_rate=0.4,
        failure_kind=FailureKind.CRASH,
    )
    config = _config(rounds=4, min_successful_clients=2, scenarios=(scenario,))
    server = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    )
    run = server.run()
    assert run.client_failures > 0
    assert run.completed_rounds == 4
    assert all(
        "client_crash" in item.errors for item in run.rounds if item.failed
    )


def test_corrupt_update_is_rejected_before_aggregation(tmp_path):
    scenario = FederatedScenario(
        name="corrupt",
        kind=ScenarioKind.FEDERATED_FAILURE,
        n_clients=6,
        failure_rate=0.5,
        failure_kind=FailureKind.CORRUPT,
    )
    config = _config(rounds=3, scenarios=(scenario,))
    server = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    )
    run = server.run()
    assert run.rejected_updates > 0
    codes = {
        code
        for item in run.rounds
        for decision in item.rejected
        for code in decision.codes()
    }
    assert "weight_norm_exceeded" in codes
    assert run.final_accuracy is not None


def test_round_fails_closed_when_no_client_succeeds(tmp_path):
    scenario = FederatedScenario(
        name="down",
        kind=ScenarioKind.FEDERATED_FAILURE,
        n_clients=4,
        failure_rate=1.0,
        failure_kind=FailureKind.CRASH,
    )
    config = _config(rounds=3, min_successful_clients=1, scenarios=(scenario,))
    server = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    )
    run = server.run()
    assert run.failed_rounds == 3
    assert run.completed_rounds == 0
    hashes = {item.weights_hash for item in run.rounds}
    assert len(hashes) == 1
    assert server.store.listing() == []
    assert "insufficient_successful_clients" in run.rounds[0].errors


def test_participation_fraction_selects_a_deterministic_subset(tmp_path):
    scenario = FederatedScenario(
        name="partial",
        kind=ScenarioKind.FEDERATED_IID,
        n_clients=8,
        participation_fraction=0.5,
    )
    config = _config(rounds=2, scenarios=(scenario,))
    server = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    )
    first = server.select_participants(0)
    second = server.select_participants(0)
    assert first == second
    assert len(first) == 4
    assert set(first) <= {client.client_id for client in server.clients}


def test_checkpoint_store_prunes_and_rejects_tampering(tmp_path):
    store = CheckpointStore(tmp_path / "ckpt")
    for round_index in range(4):
        store.save(_checkpoint(round_index))
    assert len(store.listing()) == 4
    removed = store.prune(2)
    assert len(removed) == 2
    kept = store.listing()
    assert len(kept) == 2
    payload = json.loads(kept[0].read_text(encoding="utf-8"))
    payload["coefficients"][0][0] = 9.99
    kept[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        store.load(kept[0])


def test_checkpoint_loading_rejects_an_edited_file(tmp_path):
    """Integrity is enforced when a checkpoint crosses the storage boundary.

    ``model_copy`` is a Pydantic fast path that skips validation, so the honest
    test is an edited file on disk rather than an in-memory copy.
    """
    store = CheckpointStore(tmp_path / "ckpt")
    path = store.save(_checkpoint(1))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["metrics"]["test_accuracy"] = 0.99
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        store.load(path)
    with pytest.raises(ValueError):
        store.verify(path)


# ---------------------------------------------------------------------------
# Communication accounting and reproducibility
# ---------------------------------------------------------------------------


def test_communication_accounting_separates_payload_and_envelope(tmp_path):
    scenario = FederatedScenario(
        name="bytes", kind=ScenarioKind.FEDERATED_IID, n_clients=4
    )
    config = _config(rounds=2, scenarios=(scenario,))
    server = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    )
    run = server.run()
    payload_per_message = 3 * 6 * 4 + 3 * 4
    expected_payload = 2 * config.rounds * scenario.n_clients * payload_per_message
    assert run.model_payload_bytes == expected_payload
    assert run.bytes_total == run.bytes_up + run.bytes_down
    assert run.envelope_bytes == run.bytes_total - run.model_payload_bytes
    assert run.envelope_bytes > 0
    assert run.bytes_total == sum(item.bytes_total for item in run.rounds)


def test_centralized_scenario_has_no_communication(tmp_path):
    scenario = FederatedScenario(
        name="central", kind=ScenarioKind.CENTRALIZED, n_clients=1
    )
    config = _config(rounds=2, scenarios=(scenario,))
    run = FederatedServer(
        config=config, scenario=scenario, checkpoint_root=tmp_path
    ).run()
    assert run.bytes_total == 0
    assert run.iid is False


def test_experiment_is_reproducible_and_config_is_committed():
    config = _config(rounds=2)
    first = run_experiment(config, write=False)
    second = run_experiment(config, write=False)
    assert first["reproducibility_digest"] == second["reproducibility_digest"]
    assert first["runs"][0]["final_weights_hash"] == second["runs"][0][
        "final_weights_hash"
    ]
    path = Path(__file__).resolve().parents[1] / "configs" / "federated_v1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert FederatedConfig(**payload) == FederatedConfig()
    assert reproducibility_digest(config, []) == reproducibility_digest(
        config, []
    )


def test_weights_artifact_exposes_only_parameters():
    """The transmitted envelope must not carry client records or shard metadata."""
    update = _update("a")
    payload = json.loads(update.model_dump_json())
    assert set(payload) == {
        "schema_version",
        "client_id",
        "round_index",
        "n_samples",
        "local_epochs",
        "label_space",
        "feature_names",
        "coefficients",
        "intercepts",
        "weights_hash",
        "trained_ms",
    }
    assert "features" not in payload
    assert isinstance(update.weights(), FederatedWeights)
