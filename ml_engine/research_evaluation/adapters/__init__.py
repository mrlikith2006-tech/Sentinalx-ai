"""Experiment adapters for the Phase 3 research evaluation."""

from __future__ import annotations

from ml_engine.research_evaluation.adapters.agent_adapter import EXP4, EXP7
from ml_engine.research_evaluation.adapters.classifier_adapter import EXP1, EXP10
from ml_engine.research_evaluation.adapters.federated_adapter import EXP8
from ml_engine.research_evaluation.adapters.frozen_adapter import EXP2, EXP3
from ml_engine.research_evaluation.adapters.structural_adapter import EXP5, EXP6
from ml_engine.research_evaluation.adapters.xai_adapter import EXP9
from ml_engine.research_evaluation.common import ExperimentSpec

SPECS: tuple[ExperimentSpec, ...] = (
    EXP1,
    EXP2,
    EXP3,
    EXP4,
    EXP5,
    EXP6,
    EXP7,
    EXP8,
    EXP9,
    EXP10,
)


def build_specs() -> tuple[ExperimentSpec, ...]:
    """Return all adapters in protocol order."""
    return tuple(sorted(SPECS, key=lambda item: item.order))


def spec_by_id() -> dict[str, ExperimentSpec]:
    return {spec.experiment_id: spec for spec in SPECS}


__all__ = ["SPECS", "build_specs", "spec_by_id"]
