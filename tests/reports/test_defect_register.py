"""Contract tests for the defect register + requirements traceability framework."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.reports import build_register as br

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def _load(name: str) -> dict:
    return yaml.safe_load((HERE / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def defects() -> list[dict]:
    return _load("defects.yaml")["defects"]


@pytest.fixture(scope="module")
def areas() -> list[dict]:
    return _load("requirements.yaml")["areas"]


def test_register_validates_clean():
    errors, _, _ = br.validate()
    assert errors == [], "\n".join(errors)


def test_defect_schema_fields(defects):
    for d in defects:
        assert d.keys() >= br.REQUIRED_DEFECT_FIELDS, d.get("id")
        assert d["severity"] in br.SEVERITIES
        assert d["priority"] in br.PRIORITIES
        assert d["status"] in br.STATUSES
        assert d["verification"] in br.VERIFICATIONS


def test_no_resolved_without_verification(defects):
    for d in defects:
        if d["status"] in {"RESOLVED", "VERIFIED"}:
            assert d["verification"] == "PASSED", d["id"]


def test_all_defect_references_exist(defects):
    for d in defects:
        assert (ROOT / d["repro_test"].split("::", 1)[0]).exists(), d["id"]
        assert (ROOT / d["evidence"]).exists(), d["id"]


def test_every_test_referenced_defect_is_registered(defects):
    registered = {d["id"] for d in defects}
    referenced = br._referenced_defect_ids()
    assert referenced <= registered, referenced - registered


def test_rtm_covers_all_17_areas(areas):
    assert {a["id"] for a in areas} == br.EXPECTED_AREAS
    assert len(areas) == 17


def test_rtm_requirements_have_full_mapping(areas):
    for a in areas:
        assert a.keys() >= br.REQUIRED_AREA_FIELDS, a["id"]
        for r in a.get("requirements") or []:
            assert r.keys() >= br.REQUIRED_REQ_FIELDS, f"{a['id']}/{r['id']}"
            for t in r["tests"]:
                assert (ROOT / t.split("::", 1)[0]).exists(), f"{a['id']}/{r['id']}"


def test_rtm_security_refs_resolve(areas):
    from tests.security_regression.requirements_registry import REQUIREMENTS

    sr_ids = {r.req_id for r in REQUIREMENTS}
    for a in areas:
        for sr in a.get("sr") or []:
            assert sr in sr_ids, f"{a['id']} references unknown {sr}"


def test_rtm_no_fabricated_passes(areas):
    """Areas with open defects or Phase-8 dependencies cannot claim PASSED."""
    blocked_areas = {"REQ-AREA-MCP", "REQ-AREA-ML", "REQ-AREA-TWIN",
                     "REQ-AREA-INFRASTRUCTURE", "REQ-AREA-BACKEND",
                     "REQ-AREA-INTEGRATION"}
    for a in areas:
        if a["id"] in blocked_areas:
            assert a["release_acceptance"] in {"BLOCKED", "PENDING_PHASE8"}, a["id"]


def test_render_is_deterministic(tmp_path):
    errors, defects_doc, req_doc = br.validate()
    assert not errors
    first = (
        br.render_defect_register(defects_doc)
        + br.render_rtm(req_doc)
        + br.render_backlog(defects_doc, req_doc)
    )
    second = (
        br.render_defect_register(defects_doc)
        + br.render_rtm(req_doc)
        + br.render_backlog(defects_doc, req_doc)
    )
    assert first == second


def test_cli_check_mode_passes():
    proc = subprocess.run(
        [sys.executable, "-m", "tests.reports.build_register", "--check"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "register OK" in proc.stdout
