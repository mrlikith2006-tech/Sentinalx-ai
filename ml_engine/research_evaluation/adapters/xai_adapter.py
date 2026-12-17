"""Adapter for the explainability fidelity, stability and overhead study (9)."""

from __future__ import annotations

import time
from typing import Any

from ml_engine.explainable_ai.experiment import (
    ExperimentConfig as XaiConfig,
)
from ml_engine.explainable_ai.experiment import (
    run_experiment as run_xai,
)
from ml_engine.research_evaluation.adapters.shared import (
    aggregate_global_xai,
    aggregate_local_xai,
)
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    system_record,
    trial_record,
)


def run_experiment_9(seed: int, settings: Any) -> dict[str, Any]:
    """Local and global explanation methods on synthetic model families."""
    started = time.perf_counter()
    config = XaiConfig(
        experiment_id="exp09-xai-fidelity-stability-overhead",
        seed=seed,
        n_features=6,
        background_size=16,
        n_instances=8,
        n_background_resamples=2,
        n_perturbations=2,
        perturbation_sigma=0.05,
        kernel_samples=64,
        ig_steps=8,
        top_k=3,
        random_subsets=4,
        max_seconds=5.0,
    )
    record = run_xai(config, write=False)
    local = aggregate_local_xai(record.get("local_results", []))
    global_results = aggregate_global_xai(record.get("global_results", []))
    systems: dict[str, dict[str, Any]] = {}
    for method, metrics in local.items():
        system_id = f"local:{method}"
        systems[system_id] = system_record(
            system_id,
            metrics,
            meta={
                "scope": "local",
                "method": method,
                "n_models": metrics.get("n_models"),
            },
        )
    for method, metrics in global_results.items():
        system_id = f"global:{method}"
        systems[system_id] = system_record(
            system_id,
            metrics,
            meta={
                "scope": "global",
                "method": method,
                "n_models": metrics.get("n_models"),
            },
        )
    if not systems:
        raise ExperimentSkipped("XAI run produced no explanation results")
    return trial_record(
        experiment_id="exp09-xai-fidelity-stability-overhead",
        seed=seed,
        status="completed",
        systems=systems,
        duration_seconds=time.perf_counter() - started,
        meta={
            "config": record.get("config"),
            "config_fingerprint": record.get("config_fingerprint"),
            "run_id": record.get("run_id"),
            "guidance": record.get("guidance"),
            "models": record.get("models"),
            "decision_surface_names": sorted(
                (record.get("decision_surfaces") or {}).keys()
            ),
            "limitations": record.get("limitations"),
            "local_result_count": len(record.get("local_results", [])),
            "global_result_count": len(record.get("global_results", [])),
        },
    )


EXP9 = ExperimentSpec(
    experiment_id="exp09-xai-fidelity-stability-overhead",
    title="Experiment 9 - Explanation fidelity, stability and overhead",
    hypothesis=(
        "Exact Shapley will be the most faithful local method but will cost "
        "more than gradient, occlusion or linear approximations; stability will "
        "vary by model family and perturbation source."
    ),
    default_seeds=tuple(range(101, 111)),
    quick_seeds=(101, 102),
    run_trial=run_experiment_9,
    order=9,
    comparisons=(
        (
            "local:exact_shapley",
            "local:kernel_shap",
            "fidelity_ratio_median",
            "Exact Shapley minus KernelSHAP (median fidelity ratio)",
        ),
        (
            "local:exact_shapley",
            "local:kernel_shap",
            "elapsed_ms_mean",
            "Exact Shapley minus KernelSHAP (elapsed ms)",
        ),
        (
            "local:exact_shapley",
            "local:integrated_gradients",
            "elapsed_ms_mean",
            "Exact Shapley minus integrated gradients (elapsed ms)",
        ),
        (
            "local:exact_shapley",
            "local:occlusion",
            "fidelity_ratio_median",
            "Exact Shapley minus occlusion (median fidelity ratio)",
        ),
        (
            "global:permutation",
            "global:mean_abs_shap",
            "fidelity_ratio_mean",
            "Permutation minus mean-absolute SHAP (global fidelity)",
        ),
    ),
    protocol={
        "models": "Synthetic linear-additive, tree-ensemble and neural families.",
        "local_methods": (
            "Exact Shapley, linear coefficients, KernelSHAP, integrated "
            "gradients and occlusion where applicable."
        ),
        "global_methods": "Permutation importance, mean-absolute SHAP and linear coefficients.",
        "configuration": (
            "6 features, 16 background samples, 8 explained instances, 64 "
            "KernelSHAP samples, 8 integrated-gradient steps and 4 random "
            "subsets."
        ),
        "primary_metrics": (
            "Fidelity ratio, background and perturbation stability, top-k "
            "Jaccard, elapsed milliseconds and model evaluations."
        ),
        "interpretation": (
            "Fidelity and stability measure model behaviour. They do not show "
            "that an explanation is useful to a human reviewer or causally "
            "correct."
        ),
    },
    limitations=(
        "The synthetic models have only six features, which makes exact Shapley "
        "affordable; production-width models would need sampling methods.",
        "Explanation quality is measured by deletion and perturbation tests, "
        "not by human usefulness.",
        "No SHAP, transformers or matplotlib packages are available in this "
        "environment; the study uses the module's own implementations.",
    ),
)
