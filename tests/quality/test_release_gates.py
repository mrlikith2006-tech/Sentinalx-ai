"""Contract and unit tests for the release quality-gate framework."""

from __future__ import annotations

import json
from pathlib import Path

from tests.quality import release_gates as rg
from tests.quality.gate_io import write_result


def _write_obs(results_dir: Path, gate: str, status: str = "success", **kw):
    return write_result(gate, status, out_dir=results_dir, **kw)


# ---------------------------------------------------------------- registry --

def test_all_gate_ids_unique():
    ids = [g.id for g in rg.GATES]
    assert len(ids) == len(set(ids))


def test_gate_states_cover_required_vocabulary():
    assert {s.value for s in rg.GateState} == {
        "PASSED", "FAILED", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE",
    }


def test_required_quality_areas_have_gates():
    ids = set(rg.GATE_BY_ID)
    for required in (
        "G-PY-SYNTAX", "G-PY-LINT", "G-PY-FORMAT", "G-PY-TYPING",
        "G-TS-TYPECHECK", "G-ESLINT", "G-PRETTIER", "G-DEP-CONSISTENCY",
        "G-API-CONTRACT", "G-SEC-INVARIANTS", "G-CONFIG-REQUIRED",
        "G-HANDOFF-REPORTS", "G-DOCS-COMPLETENESS", "G-BUILD-FRONTEND",
    ):
        assert required in ids, required


def test_coverage_targets_match_spec_per_component():
    expected = {
        "G-COV-BACKEND": 85, "G-COV-AUTHORIZATION": 90,
        "G-COV-ML": 85, "G-COV-KNOWLEDGE": 85,
        "G-COV-PRIVACY-RETRIEVAL": 90, "G-COV-TWIN": 85,
        "G-COV-FRONTEND": 85,
    }
    for gid, target in expected.items():
        gate = rg.GATE_BY_ID[gid]
        assert gate.enforcement == rg.Enforcement.PROPOSED
        assert gate.target == target
        assert gate.coverage_paths or gid == "G-COV-FRONTEND"


def test_no_aggregate_coverage_gate():
    # every python coverage gate must scope to its own component paths
    for g in rg.GATES:
        if g.id.startswith("G-COV-") and g.coverage_paths:
            assert len(g.coverage_paths) >= 1
            assert not any(p in ("", "/", ".") for p in g.coverage_paths)


def test_phase8_gates_marked_system():
    system = [g for g in rg.GATES if g.phase == rg.Phase.SYSTEM]
    assert {g.id for g in system} >= {"G-E2E-ACCEPTANCE", "G-INTEGRATED-CONTRACTS"}


def test_mandatory_invariants_are_hard_gates():
    for gid in ("G-SEC-INVARIANTS", "G-API-CONTRACT"):
        assert rg.GATE_BY_ID[gid].enforcement == rg.Enforcement.GATE


# -------------------------------------------------------------- evaluator --

def test_missing_observation_is_not_run(tmp_path):
    results = rg.evaluate(tmp_path)
    assert all(r.state == rg.GateState.NOT_RUN for r in results
               if r.gate.phase == rg.Phase.COMPONENT)


def test_success_and_failure_map_to_states(tmp_path):
    _write_obs(tmp_path, "G-PY-LINT", "success")
    _write_obs(tmp_path, "G-ESLINT", "failure", detail="2 problems")
    _write_obs(tmp_path, "G-PRETTIER", "skipped")
    results = {r.gate.id: r for r in rg.evaluate(tmp_path)}
    assert results["G-PY-LINT"].state == rg.GateState.PASSED
    assert results["G-ESLINT"].state == rg.GateState.FAILED
    assert results["G-PRETTIER"].state == rg.GateState.NOT_RUN


def test_phase8_gates_not_run_without_flag(tmp_path):
    results = {r.gate.id: r for r in rg.evaluate(tmp_path)}
    assert results["G-E2E-ACCEPTANCE"].state == rg.GateState.NOT_RUN
    results8 = {r.gate.id: r for r in rg.evaluate(tmp_path, phase8_enabled=True)}
    assert results8["G-E2E-ACCEPTANCE"].state == rg.GateState.NOT_RUN  # still no obs


def test_coverage_gate_uses_per_file_paths(tmp_path):
    covdir = tmp_path / "cov"
    covdir.mkdir()
    cov = {
        "files": {
            "D:/repo/backend/core/a.py": {"summary": {
                "covered_lines": 90, "num_statements": 100}},
            "D:/repo/backend/tests/test_a.py": {"summary": {
                "covered_lines": 0, "num_statements": 50}},
            "D:/repo/security/auth.py": {"summary": {
                "covered_lines": 10, "num_statements": 100}},
        }
    }
    (covdir / "coverage.json").write_text(json.dumps(cov))
    _write_obs(tmp_path, "COVRAW-backend", coverage_json="cov/coverage.json")
    results = {r.gate.id: r for r in rg.evaluate(tmp_path)}
    # backend gate: test files are excluded → only a.py counts → 90%
    backend = results["G-COV-BACKEND"]
    assert backend.actual == "90.0%"
    assert backend.state == rg.GateState.PASSED
    # authorization gate sees only security/ → 10% → FAILED
    assert results["G-COV-AUTHORIZATION"].actual == "10.0%"


def test_strict_mode_only_counts_gate_enforcement(tmp_path):
    _write_obs(tmp_path, "G-PY-LINT", "failure")
    # proposed coverage failures must not trip strict mode
    results = rg.evaluate(tmp_path)
    s = rg.summarize(results)
    assert "G-PY-LINT" in s["phase7_blocking_failures"]
    # proposed gates absent from blocking list
    assert not any(g.startswith("G-COV-") for g in s["phase7_blocking_failures"])


def test_report_renders_all_sections(tmp_path):
    _write_obs(tmp_path, "G-PY-LINT", "success")
    results = rg.evaluate(tmp_path)
    report = rg.render_report(results, "2025-01-01T00:00:00+00:00")
    for section in ("Phase 7", "Phase 8", "Proposed release quality targets",
                    "PASSED", "NOT_RUN", "Verdict"):
        assert section in report
