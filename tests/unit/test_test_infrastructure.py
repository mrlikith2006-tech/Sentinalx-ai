"""Test-infrastructure presence gate.

Meta-checks that the verification surface itself exists and is non-empty:
every owner test directory is present with collectible tests, the GitHub
automation files are populated (the Phase 7 stubs were 0-byte files), and
the root pytest configuration exists.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

OWNER_TEST_DIRS = [
    "backend/tests",
    "security/tests",
    "ml_engine/tests",
    "knowledge_security/tests",
    "digital_twin/tests",
    "tests",
]

GITHUB_FILES = [
    ".github/workflows/ci.yml",
    ".github/workflows/backend-tests.yml",
    ".github/workflows/frontend-tests.yml",
    ".github/workflows/security-scan.yml",
    ".github/workflows/code-quality.yml",
    ".github/workflows/dependency-check.yml",
    ".github/workflows/cd.yml",
    ".github/dependabot.yml",
    ".github/CODEOWNERS",
    ".github/copilot-instructions.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
]


class TestOwnerTestDirs:
    @pytest.mark.parametrize("test_dir", OWNER_TEST_DIRS)
    def test_test_dir_exists_and_has_tests(self, test_dir: str) -> None:
        path = REPO_ROOT / test_dir
        assert path.is_dir(), f"missing test directory: {test_dir}"
        python_files = list(path.rglob("test_*.py")) + list(path.rglob("*.test.ts")) + list(path.rglob("*.test.tsx"))
        assert python_files, f"no test files found under {test_dir}"

    @pytest.mark.parametrize("test_dir", [d for d in OWNER_TEST_DIRS if d != "tests"])
    def test_owner_suite_collects(self, test_dir: str) -> None:
        """Each Python owner suite must at least collect under pytest."""
        if not list((REPO_ROOT / test_dir).rglob("test_*.py")):
            pytest.skip(f"{test_dir} has no pytest files")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", test_dir, "--collect-only", "-q"],
            check=False,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, (
            f"collection failed for {test_dir}:\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
        )
        tail = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
        assert "tests collected" in tail or "test collected" in tail, (
            f"unexpected collect output for {test_dir}: {tail!r}"
        )


class TestGithubSurface:
    @pytest.mark.parametrize("rel", GITHUB_FILES)
    def test_github_file_populated(self, rel: str) -> None:
        path = REPO_ROOT / rel
        assert path.is_file(), f"missing {rel}"
        assert path.stat().st_size > 0, f"{rel} is empty (stub)"

    def test_workflow_yaml_parses(self) -> None:
        import yaml

        for rel in GITHUB_FILES:
            if not rel.endswith((".yml", ".yaml")):
                continue
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            docs = list(yaml.safe_load_all(text))
            assert docs and docs[0], f"{rel} parsed to empty document"

    def test_issue_templates_exist(self) -> None:
        issue_dir = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"
        assert issue_dir.is_dir()
        templates = [p for p in issue_dir.iterdir() if p.suffix == ".md"]
        assert len(templates) >= 2, "expected bug_report and feature_request templates"


class TestPytestConfig:
    def test_pytest_ini_exists(self) -> None:
        assert (REPO_ROOT / "pytest.ini").is_file()

    def test_developer_docs_exist(self) -> None:
        dev_docs = REPO_ROOT / "docs" / "developer"
        assert dev_docs.is_dir()
        for name in (
            "README.md",
            "qa-architecture.md",
            "testing-strategy.md",
            "dependency-assessment.md",
            "implementation-roadmap.md",
        ):
            assert (dev_docs / name).is_file(), f"missing docs/developer/{name}"
