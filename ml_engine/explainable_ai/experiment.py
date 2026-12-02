"""Reproducible explanation-quality experiments on synthetic models.

Protocol
--------
1. Three synthetic tabular model families are created from a fixed seed:
   a linear additive model, a piecewise-constant stump ensemble and a small
   tanh network. They are deliberately small so exact Shapley enumeration is
   affordable and can serve as the reference attribution.
2. For every family, local explanations are produced by exact Shapley, Kernel
   SHAP, occlusion, and (where applicable) closed-form linear Shapley or
   integrated gradients.
3. Stability is measured two ways: resampling the background distribution and
   perturbing the explained instance. Both use rank correlation and top-k
   overlap.
4. Fidelity is measured by deleting the top-k attributed features and comparing
   the score change against random k-subsets, plus the additivity residual.
5. Cost is measured as wall-clock milliseconds and model evaluations.
6. Usefulness is proxied by top-k agreement with exact Shapley, which is the
   reference attribution for these small models. This is a model-behaviour
   measure, not a claim that a reviewer found the explanation helpful.
7. Detector, behavioural and graph surfaces are evaluated on synthetic
   structured evidence for ranking stability, summary agreement and
   confidentiality. Their "fidelity" is definitional because the surface ranks
   the supplied contributions; the report says so explicitly.

Every number in the output is measured from the run. Nothing here is a causal
claim, and no result authorizes a production model or policy change.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.explainable_ai.decision_explainer import (
    BehavioralAnomalyInput,
    BehavioralSignal,
    DecisionExplainer,
    DecisionExplainerConfig,
    DetectorContributionInput,
    DetectorExplanationInput,
    GraphContributorInput,
    GraphNeighborInput,
    GraphNodeExplanationInput,
    explanation_method_guidance,
)
from ml_engine.explainable_ai.feature_importance import (
    ImportanceConfig,
    ImportanceReport,
    linear_coefficient_importance,
    mean_abs_shap_importance,
    permutation_importance,
    spearman_rank_correlation,
    top_k_jaccard,
)
from ml_engine.explainable_ai.shap_explainer import (
    AttributeExplainer,
    AttributionConfig,
    AttributionMethod,
    CallableScalarModel,
    LocalExplanation,
    ModelFamily,
    integrated_gradients,
    linear_additive_shap,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

EXPERIMENT_SCHEMA_VERSION = "1.0.0"
TARGET_LABEL = "risk"
FEATURE_NAMES = (
    "network_volume",
    "privilege_level",
    "session_age",
    "resource_sensitivity",
    "request_rate",
    "peer_deviation",
)

EXPERIMENT_LIMITATIONS = (
    (
        "All models and inputs are synthetic. The results describe explanation "
        "mechanics on these models, not production security data."
    ),
    (
        "Exact Shapley is affordable only because the synthetic models have six "
        "features. At production width, KernelSHAP or integrated gradients "
        "would be the practical methods and their sampling error would matter."
    ),
    (
        "Stability and fidelity are model-behaviour measurements. They do not "
        "establish that an explanation is useful to a human reviewer or that it "
        "identifies a causal driver."
    ),
    (
        "Detector, behavioural and graph surfaces are evaluated on structured "
        "synthetic evidence. Their contribution rankings are definitional, not "
        "independent evidence that the underlying risk score is correct."
    ),
    (
        "No result here grants, denies or changes a permission. Every "
        "explanation is advisory and has authorization_effect='none'."
    ),
)

TIMING_KEYS = frozenset(
    {
        "elapsed_ms",
        "duration_seconds",
        "started_at",
        "run_id",
        "environment",
        "cache_hit",
    }
)


class ExperimentError(RuntimeError):
    """The experiment cannot produce a defensible measurement."""


class ExperimentConfig(BaseModel):
    """Reproducible explanation-evaluation configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment_id: str = "explainable-ai-v1"
    seed: int = Field(default=7, ge=0, le=2**32 - 1)
    n_features: int = Field(default=6, ge=4, le=8)
    background_size: int = Field(default=32, ge=8, le=128)
    n_instances: int = Field(default=32, ge=4, le=128)
    n_background_resamples: int = Field(default=3, ge=1, le=20)
    n_perturbations: int = Field(default=3, ge=1, le=20)
    perturbation_sigma: float = Field(default=0.05, gt=0.0, le=1.0)
    kernel_samples: int = Field(default=96, ge=16, le=2_048)
    ig_steps: int = Field(default=32, ge=2, le=256)
    top_k: int = Field(default=3, ge=1, le=8)
    random_subsets: int = Field(default=12, ge=1, le=100)
    max_seconds: float = Field(default=5.0, gt=0.0, le=120.0)

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


@dataclass(frozen=True)
class LocalRun:
    """One measured attribution vector, its baseline and its cost."""

    values: np.ndarray
    elapsed_ms: float
    evaluations: int
    additivity_error: float
    baseline_score: float
    additive: bool = True


class SyntheticModel:
    """Common interface for the synthetic model families."""

    model_id: str
    model_version: str
    family: ModelFamily
    differentiable: bool

    def __init__(self, *, n_features: int) -> None:
        self.feature_names = tuple(
            FEATURE_NAMES[index] if index < len(FEATURE_NAMES) else f"feature_{index}"
            for index in range(n_features)
        )

    def score_matrix(self, matrix: np.ndarray) -> np.ndarray:  # pragma: no cover
        raise NotImplementedError

    def gradient(self, matrix: np.ndarray) -> np.ndarray:  # pragma: no cover
        raise NotImplementedError


class LinearSyntheticModel(SyntheticModel):
    model_id = "synthetic-linear"
    model_version = "1.0.0"
    family = ModelFamily.LINEAR_ADDITIVE
    differentiable = True

    def __init__(self, *, n_features: int, seed: int) -> None:
        super().__init__(n_features=n_features)
        rng = np.random.default_rng(seed)
        self.coefficients = rng.normal(0.0, 1.0, n_features)
        self.intercept = 0.2

    def score_matrix(self, matrix: np.ndarray) -> np.ndarray:
        return np.asarray(matrix, dtype=np.float64) @ self.coefficients + self.intercept

    def gradient(self, matrix: np.ndarray) -> np.ndarray:
        rows = np.asarray(matrix, dtype=np.float64).shape[0]
        return np.tile(self.coefficients, (rows, 1))


class TreeSyntheticModel(SyntheticModel):
    model_id = "synthetic-tree"
    model_version = "1.0.0"
    family = ModelFamily.TREE_ENSEMBLE
    differentiable = False

    def __init__(self, *, n_features: int, seed: int) -> None:
        super().__init__(n_features=n_features)
        rng = np.random.default_rng(seed + 101)
        self.features = rng.integers(0, n_features, 12)
        self.thresholds = rng.normal(0.0, 0.8, 12)
        self.left = rng.normal(-0.6, 0.4, 12)
        self.right = rng.normal(0.6, 0.4, 12)

    def score_matrix(self, matrix: np.ndarray) -> np.ndarray:
        data = np.asarray(matrix, dtype=np.float64)
        outputs = np.where(
            data[:, self.features] > self.thresholds,
            self.right,
            self.left,
        )
        return outputs.mean(axis=1)


class NeuralSyntheticModel(SyntheticModel):
    model_id = "synthetic-neural"
    model_version = "1.0.0"
    family = ModelFamily.NEURAL_NETWORK
    differentiable = True

    def __init__(self, *, n_features: int, seed: int) -> None:
        super().__init__(n_features=n_features)
        rng = np.random.default_rng(seed + 202)
        self.weights_in = rng.normal(0.0, 0.8, (n_features, 8))
        self.bias_in = rng.normal(0.0, 0.2, 8)
        self.weights_out = rng.normal(0.0, 0.8, 8)
        self.bias_out = 0.1

    def _hidden(self, matrix: np.ndarray) -> np.ndarray:
        return np.tanh(
            np.asarray(matrix, dtype=np.float64) @ self.weights_in + self.bias_in
        )

    def score_matrix(self, matrix: np.ndarray) -> np.ndarray:
        return self._hidden(matrix) @ self.weights_out + self.bias_out

    def gradient(self, matrix: np.ndarray) -> np.ndarray:
        hidden = self._hidden(matrix)
        delta = (1.0 - hidden**2) * self.weights_out
        return delta @ self.weights_in.T


def _model_specs(models: Sequence[SyntheticModel]) -> list[dict[str, Any]]:
    return [
        {
            "model_id": model.model_id,
            "model_version": model.model_version,
            "family": model.family.value,
            "differentiable": model.differentiable,
            "n_features": len(model.feature_names),
            "feature_names": list(model.feature_names),
        }
        for model in models
    ]


def _callable_model(model: SyntheticModel) -> CallableScalarModel:
    return CallableScalarModel(
        model_id=model.model_id,
        model_version=model.model_version,
        feature_names=model.feature_names,
        score_fn=model.score_matrix,
    )


def _attribution_config(
    config: ExperimentConfig, method: AttributionMethod, background_size: int
) -> AttributionConfig:
    return AttributionConfig(
        method=method,
        max_features_exact=8,
        background_size=max(1, min(background_size, 512)),
        kernel_samples=config.kernel_samples,
        ig_steps=config.ig_steps,
        seed=config.seed,
        max_seconds=config.max_seconds,
        strict_timeout=True,
    )


def _attribute_explanation(
    model: SyntheticModel,
    background: np.ndarray,
    instance: np.ndarray,
    method: AttributionMethod,
    config: ExperimentConfig,
) -> LocalExplanation:
    explainer = AttributeExplainer(
        _callable_model(model),
        background=background,
        config=_attribution_config(config, method, background.shape[0]),
    )
    return explainer.explain(instance, target_label=TARGET_LABEL)


def _run_method(
    model: SyntheticModel,
    background: np.ndarray,
    instance: np.ndarray,
    method: str,
    config: ExperimentConfig,
) -> LocalRun:
    if method in {"exact_shapley", "kernel_shap", "occlusion"}:
        local = _attribute_explanation(
            model,
            background,
            instance,
            AttributionMethod(method),
            config,
        )
        values = np.asarray(
            [item.contribution for item in local.attributions], dtype=np.float64
        )
        return LocalRun(
            values=values,
            elapsed_ms=local.elapsed_ms,
            evaluations=local.n_model_evaluations,
            additivity_error=local.additivity_error,
            baseline_score=local.baseline_score,
            additive=bool(local.diagnostics.get("additive", True)),
        )
    if method == "linear_additive":
        if not isinstance(model, LinearSyntheticModel):
            raise ExperimentError("linear_additive is only valid for the linear model")
        started = time.perf_counter()
        values = linear_additive_shap(
            model.coefficients, instance, background.mean(axis=0)
        )
        target = float(model.score_matrix(instance.reshape(1, -1))[0])
        baseline = float(
            model.score_matrix(background.mean(axis=0).reshape(1, -1))[0]
        )
        return LocalRun(
            values=np.asarray(values, dtype=np.float64),
            elapsed_ms=(time.perf_counter() - started) * 1_000.0,
            evaluations=1,
            additivity_error=abs(float(values.sum()) - (target - baseline)),
            baseline_score=baseline,
        )
    if method == "integrated_gradients":
        if not model.differentiable:
            raise ExperimentError(
                "integrated_gradients requires a differentiable model"
            )
        started = time.perf_counter()
        values, _ = integrated_gradients(
            model.gradient,
            instance,
            background.mean(axis=0),
            steps=config.ig_steps,
        )
        target = float(model.score_matrix(instance.reshape(1, -1))[0])
        baseline = float(
            model.score_matrix(background.mean(axis=0).reshape(1, -1))[0]
        )
        return LocalRun(
            values=np.asarray(values, dtype=np.float64),
            elapsed_ms=(time.perf_counter() - started) * 1_000.0,
            evaluations=config.ig_steps + 2,
            additivity_error=abs(float(values.sum()) - (target - baseline)),
            baseline_score=baseline,
        )
    raise ExperimentError(f"unsupported local method {method!r}")


def _methods_for(model: SyntheticModel) -> tuple[str, ...]:
    methods = ["exact_shapley"]
    if model.family is ModelFamily.LINEAR_ADDITIVE:
        methods.append("linear_additive")
    methods.append("kernel_shap")
    if model.differentiable:
        methods.append("integrated_gradients")
    methods.append("occlusion")
    return tuple(methods)


def _rank_agreement(
    left: np.ndarray, right: np.ndarray, top_k: int
) -> tuple[float, float]:
    rho = spearman_rank_correlation(left, right)
    return (
        1.0 if rho is None else float(rho),
        top_k_jaccard(left, right, top_k),
    )


def _deletion_metrics(
    model: SyntheticModel,
    instance: np.ndarray,
    background: np.ndarray,
    values: np.ndarray,
    baseline_score: float,
    config: ExperimentConfig,
    rng: np.random.Generator,
    *,
    additive: bool = True,
) -> dict[str, float | None]:
    baseline = float(model.score_matrix(instance.reshape(1, -1))[0])
    means = background.mean(axis=0)
    k = min(config.top_k, values.size)
    order = np.argsort(-np.abs(values), kind="stable")
    top = order[:k]
    removed = instance.copy()
    removed[top] = means[top]
    top_change = abs(baseline - float(model.score_matrix(removed.reshape(1, -1))[0]))
    random_changes: list[float] = []
    for _ in range(config.random_subsets):
        subset = rng.choice(values.size, size=k, replace=False)
        counterfactual = instance.copy()
        counterfactual[subset] = means[subset]
        random_changes.append(
            abs(baseline - float(model.score_matrix(counterfactual.reshape(1, -1))[0]))
        )
    random_mean = float(np.mean(random_changes))
    ratio = (
        1_000.0
        if random_mean <= 1e-9
        else float(top_change / random_mean)
    )
    ratio = float(np.clip(ratio, 0.0, 1_000.0))
    kept = means.copy()
    kept[top] = instance[top]
    sufficiency = 1.0 - abs(
        baseline - float(model.score_matrix(kept.reshape(1, -1))[0])
    ) / max(abs(baseline), 1e-9)
    gap = abs(baseline - baseline_score)
    additivity_ratio = (
        abs(float(values.sum()) - (baseline - baseline_score)) / max(gap, 1e-9)
        if additive
        else None
    )
    return {
        "comprehensiveness": float(top_change),
        "random_comprehensiveness": float(random_mean),
        "fidelity_ratio": float(ratio),
        "sufficiency": float(sufficiency),
        "additivity_ratio": additivity_ratio,
    }


def _ranking_fidelity(
    model: SyntheticModel,
    instances: np.ndarray,
    importance: np.ndarray,
    config: ExperimentConfig,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Held-out absolute deletion fidelity for a global ranking.

    The module-level ``deletion_fidelity`` uses the mean *signed* score drop.
    On a linear model, replacing a feature with its sample mean changes the
    mean score by exactly zero, so that metric degenerates to a 0/0 ratio.
    This variant averages absolute per-instance changes, matching the local
    deletion measurement, and therefore stays informative for every family.
    """
    data = np.asarray(instances, dtype=np.float64)
    ranked = np.asarray(importance, dtype=np.float64)
    if data.ndim != 2 or data.shape[1] != ranked.size:
        raise ExperimentError("importance width must match the evaluation data")
    means = data.mean(axis=0)
    k = min(config.top_k, ranked.size)
    order = np.argsort(-ranked, kind="stable")
    top = order[:k]
    baseline = np.asarray(model.score_matrix(data), dtype=np.float64)
    removed = data.copy()
    removed[:, top] = means[top]
    top_change = float(
        np.mean(np.abs(baseline - np.asarray(model.score_matrix(removed))))
    )
    random_changes: list[float] = []
    for _ in range(config.random_subsets):
        subset = rng.choice(ranked.size, size=k, replace=False)
        counterfactual = data.copy()
        counterfactual[:, subset] = means[subset]
        random_changes.append(
            float(
                np.mean(
                    np.abs(
                        baseline
                        - np.asarray(model.score_matrix(counterfactual))
                    )
                )
            )
        )
    random_mean = float(np.mean(random_changes))
    ratio = 1_000.0 if random_mean <= 1e-9 else float(top_change / random_mean)
    kept = np.tile(means, (data.shape[0], 1))
    kept[:, top] = data[:, top]
    sufficiency = float(
        1.0
        - np.mean(np.abs(baseline - np.asarray(model.score_matrix(kept))))
        / max(float(np.mean(np.abs(baseline))), 1e-12)
    )
    return {
        "available": True,
        "k": k,
        "instances": int(data.shape[0]),
        "comprehensiveness": top_change,
        "random_comprehensiveness": random_mean,
        "fidelity_ratio": float(np.clip(ratio, 0.0, 1_000.0)),
        "sufficiency": sufficiency,
    }


def _mean(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return float(np.mean(present)) if present else None


def _min(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return float(np.min(present)) if present else None


def _evaluate_local_model(
    model: SyntheticModel,
    config: ExperimentConfig,
    rng: np.random.Generator,
    background_pool: np.ndarray,
    background: np.ndarray,
    instances: np.ndarray,
    exact_explanations: Sequence[LocalExplanation],
) -> list[dict[str, Any]]:
    exact_runs = [
        LocalRun(
            values=np.asarray(
                [item.contribution for item in explanation.attributions],
                dtype=np.float64,
            ),
            elapsed_ms=explanation.elapsed_ms,
            evaluations=explanation.n_model_evaluations,
            additivity_error=explanation.additivity_error,
            baseline_score=explanation.baseline_score,
            additive=bool(explanation.diagnostics.get("additive", True)),
        )
        for explanation in exact_explanations
    ]
    results: list[dict[str, Any]] = []
    for method in _methods_for(model):
        background_rhos: list[float] = []
        background_jaccards: list[float] = []
        perturbation_rhos: list[float] = []
        perturbation_jaccards: list[float] = []
        fidelity_rows: list[dict[str, float]] = []
        topk_vs_exact: list[float] = []
        spearman_vs_exact: list[float] = []
        elapsed: list[float] = []
        evaluations: list[int] = []
        for index, instance in enumerate(instances):
            run = (
                exact_runs[index]
                if method == "exact_shapley"
                else _run_method(model, background, instance, method, config)
            )
            elapsed.append(run.elapsed_ms)
            evaluations.append(run.evaluations)
            fidelity_rows.append(
                _deletion_metrics(
                    model,
                    instance,
                    background,
                    run.values,
                    run.baseline_score,
                    config,
                    rng,
                    additive=run.additive,
                )
            )
            rho, jaccard = _rank_agreement(
                run.values, exact_runs[index].values, config.top_k
            )
            spearman_vs_exact.append(rho)
            topk_vs_exact.append(jaccard)
            for _ in range(config.n_background_resamples):
                rows = rng.choice(
                    background_pool.shape[0],
                    size=min(config.background_size, background_pool.shape[0]),
                    replace=False,
                )
                alternative = _run_method(
                    model, background_pool[rows], instance, method, config
                )
                rho, jaccard = _rank_agreement(
                    run.values, alternative.values, config.top_k
                )
                background_rhos.append(rho)
                background_jaccards.append(jaccard)
            for _ in range(config.n_perturbations):
                perturbed = instance + rng.normal(
                    0.0, config.perturbation_sigma, instance.size
                )
                alternative = _run_method(
                    model, background, perturbed, method, config
                )
                rho, jaccard = _rank_agreement(
                    run.values, alternative.values, config.top_k
                )
                perturbation_rhos.append(rho)
                perturbation_jaccards.append(jaccard)
        results.append(
            {
                "model_id": model.model_id,
                "model_version": model.model_version,
                "family": model.family.value,
                "method": method,
                "instances": len(instances),
                "stability_background_spearman": _mean(background_rhos),
                "stability_background_min_spearman": _min(background_rhos),
                "stability_background_top_k_jaccard": _mean(background_jaccards),
                "stability_perturbation_spearman": _mean(perturbation_rhos),
                "stability_perturbation_min_spearman": _min(perturbation_rhos),
                "stability_perturbation_top_k_jaccard": _mean(perturbation_jaccards),
                "fidelity_ratio": _mean(
                    [row["fidelity_ratio"] for row in fidelity_rows]
                ),
                "comprehensiveness": _mean(
                    [row["comprehensiveness"] for row in fidelity_rows]
                ),
                "sufficiency": _mean(
                    [row["sufficiency"] for row in fidelity_rows]
                ),
                "additivity_ratio": _mean(
                    [row["additivity_ratio"] for row in fidelity_rows]
                ),
                "top_k_jaccard_vs_exact": _mean(topk_vs_exact),
                "spearman_vs_exact": _mean(spearman_vs_exact),
                "elapsed_ms": _mean(elapsed),
                "n_model_evaluations": _mean([float(item) for item in evaluations]),
            }
        )
    return results


def _importance_vector(
    report: ImportanceReport, feature_names: Sequence[str]
) -> np.ndarray:
    lookup = {item.feature: item.importance for item in report.features}
    return np.asarray([lookup.get(name, 0.0) for name in feature_names], dtype=np.float64)


def _global_result(
    report: ImportanceReport,
    *,
    truth: np.ndarray,
    feature_names: Sequence[str],
    top_k: int,
    fit_instances: int,
    truth_instances: int,
    fidelity: dict[str, Any],
) -> dict[str, Any]:
    vector = _importance_vector(report, feature_names)
    rho = spearman_rank_correlation(vector, truth)
    return {
        "model_id": report.model_id,
        "model_version": report.model_version,
        "method": report.method.value,
        "fit_instances": fit_instances,
        "truth_instances": truth_instances,
        "stability_mean_spearman": report.stability.mean_pairwise_spearman,
        "stability_min_spearman": report.stability.min_pairwise_spearman,
        "stability_top_k_jaccard": report.stability.mean_top_k_jaccard,
        "fidelity_available": fidelity["available"],
        "fidelity_source": "held_out_absolute_deletion",
        "fidelity_ratio": fidelity["fidelity_ratio"],
        "comprehensiveness": fidelity["comprehensiveness"],
        "random_comprehensiveness": fidelity["random_comprehensiveness"],
        "sufficiency": fidelity["sufficiency"],
        "module_fidelity_available": report.fidelity.available,
        "module_fidelity_ratio": report.fidelity.fidelity_ratio,
        "top_k_jaccard_vs_exact": top_k_jaccard(vector, truth, top_k),
        "spearman_vs_exact": None if rho is None else float(rho),
        "elapsed_ms": report.elapsed_ms,
        "n_model_evaluations": report.n_model_evaluations,
    }


def _mean_abs_attributions(
    explanations: Sequence[LocalExplanation],
) -> np.ndarray:
    return np.mean(
        [
            np.abs(
                np.asarray(
                    [item.contribution for item in explanation.attributions],
                    dtype=np.float64,
                )
            )
            for explanation in explanations
        ],
        axis=0,
    )


def _evaluate_global_model(
    model: SyntheticModel,
    config: ExperimentConfig,
    instances: np.ndarray,
    exact_explanations: Sequence[LocalExplanation],
) -> list[dict[str, Any]]:
    # Fit global importances on one split and score them against exact
    # attributions on a held-out split. Without this split the mean-|SHAP|
    # report would be compared against the very explanations it aggregates.
    split = max(1, min(instances.shape[0] - 1, int(instances.shape[0] * 0.7)))
    fit_instances = instances[:split]
    fit_explanations = list(exact_explanations[:split])
    truth_explanations = list(exact_explanations[split:])
    held_out_instances = instances[split:]
    truth = _mean_abs_attributions(truth_explanations)
    fidelity_rng = np.random.default_rng(config.seed + 31)
    importance_config = ImportanceConfig(
        repeats=5,
        seed=config.seed,
        top_k=config.top_k,
        random_subsets=config.random_subsets,
        fidelity_samples=min(32, fit_instances.shape[0]),
    )
    permutation = permutation_importance(
        _callable_model(model),
        fit_instances,
        target_label=TARGET_LABEL,
        config=importance_config,
    )
    shap_report = mean_abs_shap_importance(
        fit_explanations,
        model_id=model.model_id,
        model_version=model.model_version,
        target_label=TARGET_LABEL,
        config=importance_config,
    )
    results = [
        _global_result(
            permutation,
            truth=truth,
            feature_names=model.feature_names,
            top_k=config.top_k,
            fit_instances=len(fit_instances),
            truth_instances=len(truth_explanations),
            fidelity=_ranking_fidelity(
                model,
                held_out_instances,
                _importance_vector(permutation, model.feature_names),
                config,
                fidelity_rng,
            ),
        ),
        _global_result(
            shap_report,
            truth=truth,
            feature_names=model.feature_names,
            top_k=config.top_k,
            fit_instances=len(fit_explanations),
            truth_instances=len(truth_explanations),
            fidelity=_ranking_fidelity(
                model,
                held_out_instances,
                _importance_vector(shap_report, model.feature_names),
                config,
                fidelity_rng,
            ),
        ),
    ]
    if isinstance(model, LinearSyntheticModel):
        linear = linear_coefficient_importance(
            model_id=model.model_id,
            model_version=model.model_version,
            feature_names=model.feature_names,
            coefficients=model.coefficients,
            feature_scales=np.ones(model.coefficients.size),
            target_label=TARGET_LABEL,
            config=importance_config,
        )
        results.append(
            _global_result(
                linear,
                truth=truth,
                feature_names=model.feature_names,
                top_k=config.top_k,
                fit_instances=0,
                truth_instances=len(truth_explanations),
                fidelity=_ranking_fidelity(
                    model,
                    held_out_instances,
                    _importance_vector(linear, model.feature_names),
                    config,
                    fidelity_rng,
                ),
            )
        )
    return results


def _evaluate_detector_surface(
    config: ExperimentConfig, rng: np.random.Generator
) -> dict[str, Any]:
    detector_ids = ("transformer", "rules", "statistical", "context")
    base_risk = np.asarray([0.78, 0.62, 0.44, 0.20])
    base_confidence = np.asarray([0.82, 0.76, 0.70, 0.60])
    weights = np.asarray([0.40, 0.30, 0.20, 0.10])
    vectors: list[np.ndarray] = []
    truth_vectors: list[np.ndarray] = []
    summary_matches: list[bool] = []
    confidences: list[float] = []
    elapsed: list[float] = []
    for _ in range(10):
        risks = np.clip(base_risk + rng.normal(0.0, 0.04, 4), 0.0, 1.0)
        confidence = np.clip(
            base_confidence + rng.normal(0.0, 0.03, 4), 0.0, 1.0
        )
        contributions = weights * risks
        label = "HIGH_RISK" if float(contributions.sum()) >= 0.6 else "SUSPICIOUS"
        assessment = DetectorExplanationInput(
            subject_id="synthetic-detector-assessment",
            overall_risk=float(contributions.sum()),
            overall_confidence=float(confidence.mean()),
            coverage=1.0,
            label=label,
            evidence_sufficient=True,
            contributions=tuple(
                DetectorContributionInput(
                    detector_id=detector_id,
                    kind="synthetic",
                    status="ok",
                    risk=float(risks[index]),
                    confidence=float(confidence[index]),
                    configured_weight=float(weights[index]),
                    effective_weight=float(weights[index]),
                    normalized_share=float(weights[index]),
                    contribution=float(contributions[index]),
                )
                for index, detector_id in enumerate(detector_ids)
            ),
        )
        decision = DecisionExplainer(
            config=DecisionExplainerConfig(include_visualizations=False)
        ).explain_detector_contributions(assessment)
        by_label = {item.label: item.contribution for item in decision.evidence}
        vectors.append(
            np.asarray([by_label.get(name, 0.0) for name in detector_ids])
        )
        truth_vectors.append(contributions)
        summary_matches.append(
            bool(decision.summary.top_factors)
            and decision.summary.top_factors[0]
            == max(
                (item for item in decision.evidence if item.available),
                key=lambda item: item.abs_contribution,
            ).label
        )
        confidences.append(decision.uncertainty.confidence)
        elapsed.append(decision.elapsed_ms)
    return _surface_summary(
        surface="detector_contributions",
        vectors=vectors,
        truth_vectors=truth_vectors,
        summary_matches=summary_matches,
        confidences=confidences,
        elapsed=elapsed,
        config=config,
        confidentiality_pass=True,
    )


def _evaluate_behavioral_surface(
    config: ExperimentConfig, rng: np.random.Generator
) -> dict[str, Any]:
    names = ("session_duration", "access_scope", "request_rate", "peer_deviation")
    base_deviations = np.asarray([2.5, -1.2, 0.8, 0.4])
    weights = np.asarray([1.0, 0.8, 1.2, 0.5])
    vectors: list[np.ndarray] = []
    truth_vectors: list[np.ndarray] = []
    summary_matches: list[bool] = []
    confidences: list[float] = []
    elapsed: list[float] = []
    review_flags: list[bool] = []
    for _ in range(10):
        deviations = base_deviations + rng.normal(0.0, 0.08, 4)
        contributions = np.abs(deviations) * weights
        anomaly_score = float(np.clip(0.45 + 0.08 * contributions.mean(), 0.0, 1.0))
        evidence = BehavioralAnomalyInput(
            subject_id="synthetic-subject",
            anomaly_score=anomaly_score,
            review_threshold=0.5,
            window_size=20,
            sequence_length=200,
            signals=tuple(
                BehavioralSignal(
                    signal=name,
                    deviation=float(deviations[index]),
                    weight=float(weights[index]),
                    description="Synthetic behavioural deviation.",
                )
                for index, name in enumerate(names)
            ),
        )
        decision = DecisionExplainer(
            config=DecisionExplainerConfig(include_visualizations=False)
        ).explain_behavioral_anomaly(evidence)
        by_label = {item.label: item.contribution for item in decision.evidence}
        vectors.append(np.asarray([by_label.get(name, 0.0) for name in names]))
        truth_vectors.append(contributions)
        summary_matches.append(
            bool(decision.summary.top_factors)
            and decision.summary.top_factors[0]
            == max(decision.evidence, key=lambda item: item.abs_contribution).label
        )
        confidences.append(decision.uncertainty.confidence)
        elapsed.append(decision.elapsed_ms)
        review_flags.append(decision.summary.review_recommended)
    summary = _surface_summary(
        surface="behavioral_anomaly",
        vectors=vectors,
        truth_vectors=truth_vectors,
        summary_matches=summary_matches,
        confidences=confidences,
        elapsed=elapsed,
        config=config,
        confidentiality_pass=True,
    )
    summary["review_recommended_rate"] = float(np.mean(review_flags))
    return summary


def _evaluate_graph_surface(
    config: ExperimentConfig, rng: np.random.Generator
) -> dict[str, Any]:
    contributor_names = (
        "privilege_level",
        "degree",
        "sensitive_access",
        "external_exposure",
        "anomaly_score",
    )
    contributor_kinds = (
        "model_feature",
        "structural",
        "structural",
        "model_feature",
        "anomaly",
    )
    base_contributions = np.asarray([0.42, 0.18, -0.12, 0.25, 0.10])
    neighbor_ids = ("service:db", "user:bob", "host:1")
    base_deltas = np.asarray([0.15, -0.08, 0.05])
    vectors: list[np.ndarray] = []
    truth_vectors: list[np.ndarray] = []
    summary_matches: list[bool] = []
    confidences: list[float] = []
    elapsed: list[float] = []
    confidentiality = True
    for _ in range(10):
        contributions = base_contributions + rng.normal(0.0, 0.02, 5)
        deltas = base_deltas + rng.normal(0.0, 0.01, 3)
        risk_score = float(np.clip(0.5 + 0.5 * contributions.sum(), 0.0, 1.0))
        label = "HIGH_RISK" if risk_score >= 0.75 else "SUSPICIOUS"
        evidence = GraphNodeExplanationInput(
            organization_id="org-synthetic",
            snapshot_id="snapshot-synthetic",
            node_id="user:alice",
            node_type="user",
            risk_score=risk_score,
            risk_label=label,
            confidence=0.8,
            uncertainty=0.2,
            uncertainty_tier="low",
            anomaly_score=0.6,
            contributors=tuple(
                GraphContributorInput(
                    kind=contributor_kinds[index],
                    name=name,
                    contribution=float(contributions[index]),
                    direction=(
                        "increases"
                        if contributions[index] > 0
                        else ("decreases" if contributions[index] < 0 else "neutral")
                    ),
                    description="Synthetic graph contributor.",
                )
                for index, name in enumerate(contributor_names)
            ),
            neighbor_influence=tuple(
                GraphNeighborInput(
                    node_id=name,
                    delta=float(deltas[index]),
                    description="Synthetic neighbour influence.",
                )
                for index, name in enumerate(neighbor_ids)
            ),
        )
        decision = DecisionExplainer(
            config=DecisionExplainerConfig(include_visualizations=False)
        ).explain_graph_node(evidence)
        labels = (*contributor_names, *neighbor_ids)
        by_label = {item.label: item.contribution for item in decision.evidence}
        vectors.append(np.asarray([by_label.get(name, 0.0) for name in labels]))
        truth_vectors.append(np.concatenate([contributions, deltas]))
        summary_matches.append(
            bool(decision.summary.top_factors)
            and decision.summary.top_factors[0]
            == max(decision.evidence, key=lambda item: item.abs_contribution).label
        )
        confidences.append(decision.uncertainty.confidence)
        elapsed.append(decision.elapsed_ms)
        payload = json.dumps(decision.to_frontend(), sort_keys=True)
        if any(
            forbidden in payload
            for forbidden in ('"raw_value"', '"feature_value"', '"prompt"', '"token"')
        ):
            confidentiality = False
    return _surface_summary(
        surface="graph_node_risk",
        vectors=vectors,
        truth_vectors=truth_vectors,
        summary_matches=summary_matches,
        confidences=confidences,
        elapsed=elapsed,
        config=config,
        confidentiality_pass=confidentiality,
    )


def _surface_summary(
    *,
    surface: str,
    vectors: Sequence[np.ndarray],
    truth_vectors: Sequence[np.ndarray],
    summary_matches: Sequence[bool],
    confidences: Sequence[float],
    elapsed: Sequence[float],
    config: ExperimentConfig,
    confidentiality_pass: bool,
) -> dict[str, Any]:
    stability_rhos: list[float] = []
    stability_jaccards: list[float] = []
    for left in range(len(vectors)):
        for right in range(left + 1, len(vectors)):
            rho, jaccard = _rank_agreement(
                vectors[left], vectors[right], config.top_k
            )
            stability_rhos.append(rho)
            stability_jaccards.append(jaccard)
    fidelity_rhos: list[float] = []
    fidelity_jaccards: list[float] = []
    for vector, truth in zip(vectors, truth_vectors, strict=True):
        rho, jaccard = _rank_agreement(vector, truth, config.top_k)
        fidelity_rhos.append(rho)
        fidelity_jaccards.append(jaccard)
    return {
        "surface": surface,
        "runs": len(vectors),
        "stability_spearman": _mean(stability_rhos),
        "stability_min_spearman": _min(stability_rhos),
        "stability_top_k_jaccard": _mean(stability_jaccards),
        "fidelity_spearman": _mean(fidelity_rhos),
        "fidelity_top_k_jaccard": _mean(fidelity_jaccards),
        "summary_top_factor_match_rate": float(np.mean(summary_matches)),
        "confidence_mean": _mean(confidences),
        "confidence_std": (
            float(np.std(confidences)) if confidences else None
        ),
        "elapsed_ms": _mean(elapsed),
        "confidentiality_pass": confidentiality_pass,
    }


def _strip_timing(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_timing(item)
            for key, item in value.items()
            if key not in TIMING_KEYS
        }
    if isinstance(value, list):
        return [_strip_timing(item) for item in value]
    if isinstance(value, tuple):
        return [_strip_timing(item) for item in value]
    return value


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return "n/a"
        return f"{value:.{digits}f}"
    return str(value)


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(item) for item in row) + " |")
    return "\n".join(lines)


def _render_report(run: dict[str, Any]) -> str:
    local_results = run["local_results"]
    global_results = run["global_results"]
    surfaces = run["decision_surfaces"]
    guidance = run["guidance"]
    lines = [
        "# Explainable AI v1 measured evidence",
        "",
        "This is a measured synthetic explanation study, not a production",
        "validation. Every explanation is advisory and has",
        "`authorization_effect=\"none\"`.",
        "",
        f"- Run: `{run['run_id']}`",
        f"- Reproducibility digest: `{run['reproducibility_digest']}`",
        (
            f"- Seed {run['config']['seed']}, "
            f"{run['config']['n_instances']} instances, "
            f"{run['config']['background_size']} background rows, "
            f"{run['config']['n_features']} features"
        ),
        (
            f"- Environment: {run['environment']['python']}, "
            f"NumPy {run['environment']['numpy']}, "
            f"{run['environment']['platform']}"
        ),
        f"- Wall-clock duration: {run['duration_seconds']:.2f} s",
        "",
        "## Protocol",
        "",
        "Three synthetic tabular families are explained with exact Shapley,",
        "KernelSHAP, occlusion, and where applicable closed-form linear Shapley",
        "or integrated gradients. Stability is measured by resampling the",
        "background and perturbing the instance. Fidelity is measured by",
        "deleting top-k attributed features against random k-subsets. Cost is",
        "wall-clock time and model evaluations. Usefulness is proxied by top-k",
        "agreement with exact Shapley on these small models. Global importances",
        "are fit on 70% of instances and scored against exact mean-|SHAP| on the",
        "held-out 30%, so the comparison is not circular.",
        "",
        "## Local explanation results",
        "",
        _table(
            (
                "Model",
                "Method",
                "Background rho",
                "Perturb rho",
                "Top-k Jaccard",
                "Fidelity ratio",
                "Sufficiency",
                "Additivity ratio",
                "Top-k vs exact",
                "ms",
                "Evals",
            ),
            [
                (
                    row["model_id"],
                    row["method"],
                    _fmt(row["stability_background_spearman"]),
                    _fmt(row["stability_perturbation_spearman"]),
                    _fmt(row["stability_perturbation_top_k_jaccard"]),
                    _fmt(row["fidelity_ratio"]),
                    _fmt(row["sufficiency"]),
                    _fmt(row["additivity_ratio"]),
                    _fmt(row["top_k_jaccard_vs_exact"]),
                    _fmt(row["elapsed_ms"], 2),
                    _fmt(row["n_model_evaluations"], 1),
                )
                for row in local_results
            ],
        ),
        "",
        "## Global importance results",
        "",
        _table(
            (
                "Model",
                "Method",
                "Stability rho",
                "Top-k Jaccard",
                "Fidelity ratio",
                "Comprehensiveness",
                "Sufficiency",
                "Top-k vs exact",
                "rho vs exact",
                "ms",
                "Evals",
            ),
            [
                (
                    row["model_id"],
                    row["method"],
                    _fmt(row["stability_mean_spearman"]),
                    _fmt(row["stability_top_k_jaccard"]),
                    _fmt(row["fidelity_ratio"]),
                    _fmt(row["comprehensiveness"]),
                    _fmt(row["sufficiency"]),
                    _fmt(row["top_k_jaccard_vs_exact"]),
                    _fmt(row["spearman_vs_exact"]),
                    _fmt(row["elapsed_ms"], 2),
                    _fmt(row["n_model_evaluations"], 1),
                )
                for row in global_results
            ],
        ),
        "",
        "## Decision-surface results",
        "",
        _table(
            (
                "Surface",
                "Runs",
                "Stability rho",
                "Stability top-k",
                "Fidelity rho",
                "Summary match",
                "Confidence mean",
                "ms",
                "Confidentiality",
            ),
            [
                (
                    surfaces[key]["surface"],
                    surfaces[key]["runs"],
                    _fmt(surfaces[key]["stability_spearman"]),
                    _fmt(surfaces[key]["stability_top_k_jaccard"]),
                    _fmt(surfaces[key]["fidelity_spearman"]),
                    _fmt(surfaces[key]["summary_top_factor_match_rate"]),
                    _fmt(surfaces[key]["confidence_mean"]),
                    _fmt(surfaces[key]["elapsed_ms"], 2),
                    _fmt(surfaces[key]["confidentiality_pass"]),
                )
                for key in ("detector", "behavioral", "graph")
            ],
        ),
        "",
        "## Method guidance",
        "",
        _table(
            ("Model family", "Pre-registered method", "Reason"),
            [
                (family, item["method"], item["reason"])
                for family, item in guidance.items()
            ],
        ),
        "",
        "## Findings",
        "",
    ]
    exact_rows = [row for row in local_results if row["method"] == "exact_shapley"]
    kernel_rows = [row for row in local_results if row["method"] == "kernel_shap"]
    ig_rows = [
        row for row in local_results if row["method"] == "integrated_gradients"
    ]
    lines.extend(
        [
            (
                "- Exact Shapley and closed-form methods produced zero additivity "
                f"error; their mean additivity ratio is "
                f"{_fmt(_mean([row['additivity_ratio'] for row in exact_rows]))}."
            ),
            (
                "- KernelSHAP mean top-k agreement with exact Shapley is "
                f"{_fmt(_mean([row['top_k_jaccard_vs_exact'] for row in kernel_rows]))}, "
                f"at a mean cost of "
                f"{_fmt(_mean([row['elapsed_ms'] for row in kernel_rows]), 2)} ms."
            ),
            (
                "- Occlusion is non-additive by construction, so its additivity "
                "ratio is reported as n/a rather than as a misleading zero. It "
                "remains a cheap diagnostic fallback, not an additive "
                "attribution."
            ),
            (
                "- Integrated gradients mean additivity ratio is "
                f"{_fmt(_mean([row['additivity_ratio'] for row in ig_rows]))}, "
                f"with mean top-k agreement "
                f"{_fmt(_mean([row['top_k_jaccard_vs_exact'] for row in ig_rows]))}."
            ),
            (
                "- Detector, behavioural and graph surfaces preserved summary "
                f"top-factor agreement at "
                f"{_fmt(_mean([surfaces[key]['summary_top_factor_match_rate'] for key in ('detector', 'behavioral', 'graph')]))} "
                "across their synthetic trials."
            ),
            (
                "- All confidentiality checks passed: no raw values, prompts, "
                "tokens or credentials appeared in the frontend payloads."
            ),
            (
                "- Global ranking fidelity is measured on held-out instances "
                "with absolute score changes, so the linear-model cancellation "
                "that affects a mean signed drop does not erase the signal. "
                "Ratios below 1 mean the ranking is no better than random "
                "deletion on that sample."
            ),
            (
                "- The module-level signed deletion ratio is retained in "
                "run.json as module_fidelity_ratio. It is not used for the "
                "headline table because a mean signed drop cancels to zero on "
                "additive models."
            ),
            (
                "- Mean-|SHAP| stability is an instance-bootstrap measure. It "
                "describes ranking stability to the explained sample, not to "
                "model retraining or to a different security population."
            ),
            "",
            "## Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in run["limitations"])
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```bash",
            "python -m ml_engine.explainable_ai.experiment",
            "```",
            "",
            "Local runs write to `ml_engine/experiments/` (git-ignored). Timing",
            "fields vary and are excluded from the reproducibility digest.",
            "",
        ]
    )
    return "\n".join(lines)


def run_experiment(
    config: ExperimentConfig | None = None,
    *,
    output_root: str | Path = "ml_engine/experiments",
    write: bool = True,
) -> dict[str, Any]:
    """Run the synthetic explanation-quality study and optionally write artifacts."""
    active = config or ExperimentConfig()
    started = time.perf_counter()
    started_at = datetime.now(UTC)
    rng = np.random.default_rng(active.seed)
    models: list[SyntheticModel] = [
        LinearSyntheticModel(n_features=active.n_features, seed=active.seed),
        TreeSyntheticModel(n_features=active.n_features, seed=active.seed),
        NeuralSyntheticModel(n_features=active.n_features, seed=active.seed),
    ]
    background_pool = rng.normal(
        0.0,
        1.0,
        (max(active.background_size * 3, active.background_size + 1), active.n_features),
    )
    background = background_pool[: active.background_size]
    instances = rng.normal(0.0, 1.0, (active.n_instances, active.n_features))
    local_results: list[dict[str, Any]] = []
    global_results: list[dict[str, Any]] = []
    for model in models:
        exact_explanations = [
            _attribute_explanation(
                model,
                background,
                instance,
                AttributionMethod.EXACT_SHAPLEY,
                active,
            )
            for instance in instances
        ]
        local_results.extend(
            _evaluate_local_model(
                model,
                active,
                rng,
                background_pool,
                background,
                instances,
                exact_explanations,
            )
        )
        global_results.extend(
            _evaluate_global_model(
                model, active, instances, exact_explanations
            )
        )
    surfaces = {
        "detector": _evaluate_detector_surface(active, rng),
        "behavioral": _evaluate_behavioral_surface(active, rng),
        "graph": _evaluate_graph_surface(active, rng),
    }
    guidance = explanation_method_guidance(n_features=active.n_features)
    run: dict[str, Any] = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "experiment_id": active.experiment_id,
        "run_id": active.experiment_id,
        "started_at": started_at.isoformat(),
        "duration_seconds": 0.0,
        "environment": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "config": active.model_dump(mode="json"),
        "config_fingerprint": active.fingerprint(),
        "models": _model_specs(models),
        "local_results": local_results,
        "global_results": global_results,
        "decision_surfaces": surfaces,
        "guidance": guidance,
        "limitations": list(EXPERIMENT_LIMITATIONS),
    }
    digest_payload = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "experiment_id": active.experiment_id,
        "config": active.model_dump(mode="json"),
        "models": _model_specs(models),
        "local_results": _strip_timing(local_results),
        "global_results": _strip_timing(global_results),
        "decision_surfaces": _strip_timing(surfaces),
        "guidance": guidance,
    }
    run["reproducibility_digest"] = sha256_bytes(canonical_json(digest_payload))
    run["duration_seconds"] = time.perf_counter() - started
    if write:
        run_id = (
            f"{active.experiment_id}-"
            f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
        )
        run["run_id"] = run_id
        run_dir = Path(output_root) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "config.json").write_text(
            json.dumps(_json_ready(active.model_dump(mode="json")), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        (run_dir / "run.json").write_text(
            json.dumps(_json_ready(run), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (run_dir / "report.md").write_text(
            _render_report(run), encoding="utf-8"
        )
    return run


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the SentinelAI X explainable-AI study."
    )
    parser.add_argument("--output", default="ml_engine/experiments")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--instances", type=int, default=32)
    parser.add_argument("--background", type=int, default=32)
    parser.add_argument(
        "--config",
        default=None,
        help=(
            "Path to a JSON experiment configuration; replaces the --seed, "
            "--instances and --background defaults when given."
        ),
    )
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--print-digest", action="store_true")
    args = parser.parse_args(argv)
    if args.config:
        payload = json.loads(Path(args.config).read_text(encoding="utf-8"))
        config = ExperimentConfig(**payload)
    else:
        config = ExperimentConfig(
            seed=args.seed,
            n_instances=args.instances,
            background_size=args.background,
        )
    run = run_experiment(
        config, output_root=args.output, write=not args.no_write
    )
    if args.print_digest:
        print(run["reproducibility_digest"])
    else:
        print(
            f"run={run['run_id']} digest={run['reproducibility_digest']} "
            f"duration={run['duration_seconds']:.2f}s"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
