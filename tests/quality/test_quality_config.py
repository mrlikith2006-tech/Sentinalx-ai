"""Contract tests for the static-analysis quality configuration.

Validates that the shared configs exist, parse, and declare the expected
tooling — without executing the tools themselves (that is run_quality.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration]

ROOT = Path(__file__).resolve().parents[2]


def test_pyproject_parses_and_configures_ruff_mypy():
    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    tool = data["tool"]
    assert tool["ruff"]["target-version"] == "py311"  # matches local interpreter
    assert "F" in tool["ruff"]["lint"]["select"]  # pyflakes
    assert "I" in tool["ruff"]["lint"]["select"]  # import organization
    assert "S" in tool["ruff"]["lint"]["select"]  # security patterns
    assert "E501" in tool["ruff"]["lint"]["ignore"]
    assert "mypy" in tool
    assert tool["mypy"]["python_version"] == "3.11"


def test_per_file_ignores_are_scoped_not_blanket():
    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    ignores = data["tool"]["ruff"]["lint"]["per-file-ignores"]
    # No blanket "**" ignore that would suppress everything.
    assert "**" not in ignores
    for pattern, rules in ignores.items():
        assert pattern != "*"
        # Approved exceptions must be narrow rule sets, not "ALL".
        assert "ALL" not in rules


def test_editorconfig_present_and_minimal():
    text = (ROOT / ".editorconfig").read_text("utf-8")
    assert text.startswith(("#", "root")) or "root = true" in text
    assert "[*.{py,pyi}]" in text or "[*.py]" in text


def test_precommit_config_parses():
    import yaml

    data = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text("utf-8"))
    repos = {r["repo"] for r in data["repos"]}
    assert any("ruff" in r for r in repos)


def test_pytest_configs_intact():
    root_ini = (ROOT / "pytest.ini").read_text("utf-8")
    assert "asyncio_mode" in root_ini
    tests_ini = (ROOT / "tests" / "pytest.ini").read_text("utf-8")
    assert "testpaths" in tests_ini


def test_frontend_quality_configs_exist():
    fe = ROOT / "frontend"
    pkg = (fe / "package.json").read_text("utf-8")
    for script in ("typecheck", "lint", "format:check", "build"):
        assert f'"{script}"' in pkg
    tsconfig = (fe / "tsconfig.json").read_text("utf-8")
    assert '"strict": true' in tsconfig or '"strict":true' in tsconfig
    eslint = (fe / "eslint.config.mjs").read_text("utf-8")
    assert "typescript-eslint" in eslint
