"""Adapter for the centralized versus federated study (8)."""

from __future__ import annotations

import time
from typing import Any

from ml_engine.federated_learning.server import (
    FederatedConfig,
)
from ml_engine.federated_learning.server import (
    run_experiment as run_federated,
)
from ml_engine.research_evaluation.adapters.shared import federated_metrics
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    system_record,
    trial_record,
)


def run_experiment_8(seed: int, settings: Any) -> dict[str, Any]:
    """Centralized training versus IID, non-IID and failure federations."""
    started = time.perf_counter()
    config = FederatedConfig(
        experiment_id="exp08-centralized-vs-federated",
        seed=seed,
        rounds=12,
        local_epochs=8,
        n_samples=2_400,
        test_samples=1_200,
        n_features=24,
        n_classes=6,
        noise=1.0,
        separation=1.3,
    )
    record = run_federated(config, write=False)
    systems: dict[str, dict[str, Any]] = {}
    for run in record.get("runs", []):
        scenario = str(run["scenario"])
        system_id = f"federated:{scenario}"
        systems[system_id] = system_record(
            system_id,
            federated_metrics(run),
            meta={
                "scenario": scenario,
                "kind": run.get("kind"),
                "n_clients": run.get("n_clients"),
                "iid": run.get("iid"),
                "dirichlet_alpha": run.get("dirichlet_alpha"),
                "participation_fraction": run.get("participation_fraction"),
                "failure_rate": run.get("failure_rate"),
                "failure_kind": run.get("failure_kind"),
                "completed_rounds": run.get("completed_rounds"),
                "rounds": run.get("rounds"),
                "label_skew": run.get("label_skew"),
                "client_accuracy": run.get("client_accuracy"),
            },
        )
    required = (
        "federated:centralized",
        "federated:federated_iid_4",
        "federated:federated_noniid_4_a0.3",
    )
    missing = [system_id for system_id in required if system_id not in systems]
    if missing:
        raise ExperimentSkipped(
            "federated run is missing scenarios: " + ", ".join(missing)
        )
    return trial_record(
        experiment_id="exp08-centralized-vs-federated",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "config": record.get("config"),
            "config_fingerprint": record.get("config_fingerprint"),
            "reproducibility_digest": record.get("reproducibility_digest"),
            "environment": record.get("environment"),
            "limitations": record.get("limitations"),
            "communication_note": (
                "bytes_up and bytes_down are zero in this local in-process "
                "simulation; they are reported as measured rather than modeled "
                "as network traffic."
            ),
        },
    )


EXP8 = ExperimentSpec(
    experiment_id="exp08-centralized-vs-federated",
    title="Experiment 8 - Centralized versus federated training",
    hypothesis=(
        "Federated training will approach centralized accuracy under IID "
        "partitioning, degrade under non-IID partitioning, and degrade further "
        "under client failures."
    ),
    default_seeds=tuple(range(101, 111)),
    quick_seeds=(101, 102),
    run_trial=run_experiment_8,
    order=8,
    comparisons=(
        (
            "federated:centralized",
            "federated:federated_iid_4",
            "f1_macro",
            "Centralized minus federated IID (4 clients)",
        ),
        (
            "federated:centralized",
            "federated:federated_noniid_4_a0.3",
            "f1_macro",
            "Centralized minus federated non-IID (4 clients, alpha 0.3)",
        ),
        (
            "federated:federated_iid_4",
            "federated:federated_noniid_4_a0.3",
            "f1_macro",
            "Federated IID minus federated non-IID",
        ),
        (
            "federated:centralized",
            "federated:federated_failure_8_rate0.1",
            "f1_macro",
            "Centralized minus federated failure scenario",
        ),
    ),
    protocol={
        "data": "2,400 synthetic samples, 24 features, 6 classes.",
        "training": (
            "12 rounds, 8 local epochs, learning rate 0.4, L2 0.0001, full "
            "client participation except the explicit partial-participation "
            "scenario."
        ),
        "scenarios": (
            "Centralized, IID federations (4/8/16 clients), non-IID "
            "federations (4/8/16 at alpha 0.3 and 8 at alpha 0.05), partial "
            "participation, and a client-failure scenario."
        ),
        "primary_metric": "final macro-F1 and final accuracy",
        "secondary_metrics": (
            "convergence round, completed rounds, client failures, rejected "
            "updates, wall time and measured communication bytes"
        ),
    },
    limitations=(
        "The federation is simulated in-process; it does not exercise network "
        "transport, authentication or a real distributed deployment.",
        "All clients and labels are synthetic.",
        "Communication byte counters are zero because no network envelopes are "
        "created in this local simulation.",
    ),
)
