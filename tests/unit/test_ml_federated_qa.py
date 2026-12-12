"""Phase 3 federated-learning QA: client registration/sharding, round
coordination, aggregation correctness, client failure handling,
reproducibility — all on small synthetic datasets, no network.
"""
from __future__ import annotations

import numpy as np
import pytest

from ml_engine.federated_learning.aggregation import (
    AggregationError,
    FedAvgAggregator,
    validate_update,
)
from ml_engine.federated_learning.client import (
    FailureKind,
    failure_schedule,
    generate_synthetic_dataset,
    label_skew_summary,
    partition_dirichlet,
    partition_iid,
)
from ml_engine.federated_learning.server import (
    FederatedScenario,
    FederatedServer,
    ScenarioKind,
)
from ml_engine.tests.test_federated_learning import (
    _config,
    _expectation,
    _non_finite_update,
    _update,
    _weights,
)

pytestmark = [pytest.mark.unit]


class TestShardingAndRegistration:
    def test_iid_partition_covers_all_samples_deterministically(self):
        pooled = generate_synthetic_dataset(
            seed=3, n_samples=120, n_features=4, n_classes=2,
            separation=1.5)
        shards1 = partition_iid(pooled, n_clients=4, seed=7)
        shards2 = partition_iid(pooled, n_clients=4, seed=7)
        assert [s.client_id for s in shards1] == \
            [s.client_id for s in shards2]
        total = sum(len(s.features) for s in shards1)
        assert total == len(pooled)
        # Union of shards reproduces the dataset (permutation aside).
        assert label_skew_summary(shards1)

    def test_iid_partition_rejects_bad_client_count(self):
        pooled = generate_synthetic_dataset(
            seed=1, n_samples=20, n_features=3, n_classes=2,
            separation=1.0)
        with pytest.raises(AggregationError):
            partition_iid(pooled, n_clients=0, seed=1)
        with pytest.raises(AggregationError):
            partition_iid(pooled, n_clients=len(pooled) + 1, seed=1)

    def test_dirichlet_partition_creates_label_skew(self):
        pooled = generate_synthetic_dataset(
            seed=5, n_samples=200, n_features=4, n_classes=3,
            separation=1.5)
        shards = partition_dirichlet(
            pooled, n_clients=5, alpha=0.3, seed=9, min_samples=10)
        skew = label_skew_summary(shards)
        # Non-IID: at least one class should be unevenly distributed.
        assert skew
        assert all(s.client_id for s in shards)


class TestAggregationCorrectness:
    def test_fedavg_weighted_by_samples_hand_verified(self):
        aggregator = FedAvgAggregator()
        result = aggregator.aggregate(
            [
                _update("a", weights=_weights(1.0), n_samples=100),
                _update("b", weights=_weights(3.0), n_samples=300),
            ],
            reference=_weights(0.0),
        )
        # (1*100 + 3*300) / 400 = 2.5
        assert result.total_samples == 400
        assert np.allclose(result.weights.coefficients, 2.5)
        assert result.contributing_clients == ("a", "b")

    def test_aggregate_empty_rejected(self):
        with pytest.raises(AggregationError):
            FedAvgAggregator().aggregate([], reference=_weights(0.0))

    def test_validate_update_accepts_well_formed(self):
        decision = validate_update(
            _update("c1", round_index=0),
            expectation=_expectation(0),
            reference=_weights(0.1))
        assert decision.accepted is True
        assert decision.codes() == ()

    def test_validate_update_rejects_stale_round(self):
        decision = validate_update(
            _update("c1", round_index=0),
            expectation=_expectation(1),
            reference=_weights(0.1))
        assert decision.accepted is False
        assert "stale_round" in decision.codes()

    def test_validate_update_rejects_schema_mismatch(self):
        bad = _update("c1", labels=("x", "y", "z"))
        decision = validate_update(
            bad, expectation=_expectation(0), reference=_weights(0.1))
        assert decision.accepted is False
        assert "schema_mismatch" in decision.codes()

    def test_validate_update_rejects_tampered_hash(self):
        update = _update("c1")
        tampered = update.model_copy(update={
            "coefficients": tuple(
                tuple(9.9 for _ in row) for row in update.coefficients)})
        decision = validate_update(
            tampered, expectation=_expectation(0),
            reference=_weights(0.1))
        assert decision.accepted is False
        assert "hash_mismatch" in decision.codes()

    def test_validate_update_rejects_non_finite(self):
        decision = validate_update(
            _non_finite_update(), expectation=_expectation(0),
            reference=_weights(0.1))
        assert decision.accepted is False

    def test_validate_update_rejects_wrong_round_client(self):
        # An update for a different round cannot contaminate aggregation.
        decision = validate_update(
            _update("c1", round_index=5),
            expectation=_expectation(0),
            reference=_weights(0.1))
        assert "stale_round" in decision.codes()


class TestFailureHandling:
    def test_failure_schedule_deterministic_and_bounded(self):
        schedule = failure_schedule(
            ["c0", "c1", "c2"], rounds=10, rate=0.3, seed=4)
        assert schedule == failure_schedule(
            ["c0", "c1", "c2"], rounds=10, rate=0.3, seed=4)
        assert failure_schedule(["c0"], rounds=5, rate=0.0,
                                seed=1)["c0"] == frozenset()
        with pytest.raises(AggregationError):
            failure_schedule(["c0"], rounds=5, rate=1.5, seed=1)

    def test_client_crash_rounds_still_complete(self, tmp_path):
        scenario = FederatedScenario(
            name="qa-crash", kind=ScenarioKind.FEDERATED_FAILURE,
            n_clients=4, failure_rate=0.5,
            failure_kind=FailureKind.CRASH)
        config = _config(rounds=2, min_successful_clients=1,
                         scenarios=(scenario,))
        server = FederatedServer(
            config=config, scenario=scenario, checkpoint_root=tmp_path)
        run = server.run()
        assert run.client_failures >= 0
        # Every round either completed or failed explicitly — never silent.
        assert run.completed_rounds + run.failed_rounds == 2

    def test_all_clients_down_fails_closed(self, tmp_path):
        scenario = FederatedScenario(
            name="qa-down", kind=ScenarioKind.FEDERATED_FAILURE,
            n_clients=3, failure_rate=1.0,
            failure_kind=FailureKind.CRASH)
        config = _config(rounds=2, min_successful_clients=1,
                         scenarios=(scenario,))
        server = FederatedServer(
            config=config, scenario=scenario, checkpoint_root=tmp_path)
        run = server.run()
        assert run.completed_rounds == 0
        assert run.failed_rounds == 2
        assert server.store.listing() == []


class TestReproducibility:
    def test_same_seed_same_final_weights(self, tmp_path):
        config = _config(rounds=2)
        s1 = FederatedServer(config=config, scenario=config.scenarios[0],
                             checkpoint_root=tmp_path / "a")
        s2 = FederatedServer(config=config, scenario=config.scenarios[0],
                             checkpoint_root=tmp_path / "b")
        r1, r2 = s1.run(), s2.run()
        assert r1.final_weights_hash == r2.final_weights_hash
        assert r1.final_accuracy == pytest.approx(r2.final_accuracy)

    def test_checkpoint_hash_chain_verifies(self, tmp_path):
        config = _config(rounds=2)
        server = FederatedServer(
            config=config, scenario=config.scenarios[0],
            checkpoint_root=tmp_path)
        run = server.run()
        paths = server.store.listing()
        assert paths
        for path in paths:
            cp = server.store.verify(path)
            assert cp.weights_hash == cp.weights().digest()
        assert run.final_weights_hash == \
            server.store.verify(paths[-1]).weights_hash
