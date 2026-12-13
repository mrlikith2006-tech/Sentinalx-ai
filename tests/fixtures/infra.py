"""Shared helpers for infrastructure QA — static config analysis only."""
from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
INFRA = REPO_ROOT / "infrastructure"
TESTS_DIR = REPO_ROOT / "tests"

COMPOSE_FILES = [
    INFRA / "docker" / "docker-compose.dev.yml",
    INFRA / "docker" / "docker-compose.test.yml",
    INFRA / "docker" / "docker-compose.prod.yml",
    INFRA / "mlflow" / "docker-compose.mlflow.yml",
]

DOCKERFILES = [
    REPO_ROOT / "backend" / "Dockerfile",
    REPO_ROOT / "security" / "Dockerfile",
    REPO_ROOT / "ml_engine" / "Dockerfile",
    REPO_ROOT / "knowledge_security" / "Dockerfile",
    REPO_ROOT / "digital_twin" / "Dockerfile",
    REPO_ROOT / "frontend" / "Dockerfile",
]

# Dev/test-only literal credentials that are explicitly documented as
# throwaway. They are permitted ONLY in the dev/test compose files.
DEV_ONLY_LITERALS = {"sentinel", "test", "admin-dev"}


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_all_yaml(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return [doc for doc in yaml.safe_load_all(fh) if doc]
