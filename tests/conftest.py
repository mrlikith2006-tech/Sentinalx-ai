"""Cross-project acceptance suite — SentinelAI X Phase 7 (GitHub Copilot).

These tests verify repository-level invariants that no single service owner
can own: frozen contract integrity, configuration validity, test
infrastructure presence, and committed-file hygiene.

Policy (docs/developer/testing-strategy.md):
- Synthetic data and loopback only; no network, no real credentials.
- A missing prerequisite is a reported skip, never a pass.
- Owner unit suites are NOT re-run here; they execute in their own CI jobs.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

SERVICE_TEST_DIRS = {
    "backend": "backend/tests",
    "security": "security/tests",
    "ml_engine": "ml_engine/tests",
    "knowledge_security": "knowledge_security/tests",
    "digital_twin": "digital_twin/tests",
}

# Directories never scanned for secrets or YAML validity.
EXCLUDED_DIRS = {
    ".git",
    "node_modules",
    ".next",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    "coverage",
    ".test-dist",
    "experiments",  # ml_engine frozen research artifacts (large/binary-ish)
}

TEXT_SUFFIXES = {
    ".py", ".pyi", ".md", ".txt", ".cfg", ".ini", ".toml", ".json",
    ".yaml", ".yml", ".xml", ".html", ".css", ".ts", ".tsx", ".js",
    ".mjs", ".cjs", ".sh", ".ps1", ".env", ".example", ".cff", ".bib",
}


def iter_repo_files(*, suffixes: set[str] | None = None) -> list[Path]:
    """Yield repository files, excluding VCS/dependency/cache directories."""
    files: list[Path] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(REPO_ROOT).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts):
            continue
        if suffixes is not None and path.suffix.lower() not in suffixes:
            continue
        files.append(path)
    return files


def run_python_module(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m <module> <args>` from the repository root."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT
