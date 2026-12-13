# tests/quality — static analysis & code quality controls

Owner: GitHub Copilot (verification/CI scope).

- `run_quality.py` — executes the configured toolchain (ruff lint +
  format, mypy per area, frontend tsc/eslint/prettier/build) and writes
  `docs/developer/code-quality-report.md` + `results/latest.json`
  (git-ignored). Classifies violations as existing / introduced-on-branch
  / uncommitted-WIP using the newest merge-base across local branches.
- `test_quality_config.py` — contract tests asserting the shared configs
  (pyproject ruff+mypy, .editorconfig, .pre-commit-config.yaml, pytest
  ini files, frontend toolchain) exist and declare the expected rules.

Configuration lives at repo root: `pyproject.toml` ([tool.ruff],
[tool.mypy]), `.editorconfig`, `.pre-commit-config.yaml`. Per-service
scoped configs (e.g. `digital_twin/ruff.toml`) take precedence locally.

Run: `python -m tests.quality.run_quality [--skip-mypy] [--with-build]`.
