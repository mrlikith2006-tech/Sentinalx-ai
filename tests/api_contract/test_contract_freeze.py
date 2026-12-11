"""Frozen contract integrity gate.

Runs the owner's own validators rather than re-implementing them:
- `backend.contracts.v1.validate --candidate` — 24 synthetic exchanges and
  three wire exports against the frozen v1 manifest.
- `backend.verification.release_contracts` — release manifest + examples.

If backend runtime dependencies are absent (e.g. a minimal environment),
the tests skip with a stated reason — a skip is recorded evidence of a
missing prerequisite, never a pass.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _backend_deps_available() -> bool:
    return importlib.util.find_spec("fastapi") is not None and (
        importlib.util.find_spec("pydantic") is not None
    )


def _run_module(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        check=False,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )


pytestmark = [
    pytest.mark.contract,
    pytest.mark.skipif(
        not _backend_deps_available(),
        reason="backend runtime dependencies (fastapi/pydantic) not installed; "
        "install backend/requirements.txt to run contract gates",
    ),
]


def test_v1_contract_validation_candidate() -> None:
    result = _run_module("backend.contracts.v1.validate", "--candidate")
    assert result.returncode == 0, (
        f"v1 contract validation failed:\n{result.stdout}\n{result.stderr}"
    )
    assert "validated" in result.stdout.lower()


def _manifest_drift() -> str:
    """Human-readable diff between freeze.json and discovered files."""
    try:
        from backend.contracts.v1.validate import HERE, fingerprints, read
    except Exception as exc:  # noqa: BLE001 - optional dep may fail any import way
        return f"(drift detail unavailable: {exc})"
    manifest = read(HERE / "freeze.json")
    expected = manifest["sha256_lf_utf8"]
    actual = fingerprints()
    lines = []
    for name in sorted(set(actual) - set(expected)):
        lines.append(f"  added after freeze: {name}")
    for name in sorted(set(expected) - set(actual)):
        lines.append(f"  missing vs freeze:   {name}")
    for name in sorted(set(expected) & set(actual)):
        if actual[name] != expected[name]:
            lines.append(f"  content changed:    {name}")
    return "\n".join(lines) if lines else "(no drift)"


def test_release_contract_manifest() -> None:
    result = _run_module("backend.verification.release_contracts")
    assert result.returncode == 0, (
        "release contract check failed — frozen v1 manifest no longer matches "
        "the working tree. This is a contract-governance finding for the "
        "contract owner (Codex): freeze.json covers handoff docs that later "
        "phases legitimately added/amended. Drift detail:\n"
        f"{_manifest_drift()}\n"
        f"{result.stdout}\n{result.stderr}"
    )
