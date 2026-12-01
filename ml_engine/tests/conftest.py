"""Shared fixtures for baseline-model tests."""
from __future__ import annotations

import pytest

from ml_engine.models.baseline.config import ExperimentConfig, default_experiment_config
from ml_engine.models.baseline.data import BaselineDataset, load_synthetic_dataset


@pytest.fixture(scope="session")
def baseline_experiment_config() -> ExperimentConfig:
    return default_experiment_config()


@pytest.fixture(scope="session")
def baseline_dataset() -> BaselineDataset:
    return load_synthetic_dataset()
