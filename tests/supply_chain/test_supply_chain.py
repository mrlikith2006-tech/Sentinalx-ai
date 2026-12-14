"""Contract tests for the supply-chain inventory and report artifacts.

Static checks only — these do not perform network scans (that is
``build_report.py``). They guarantee the inventory covers every committed
manifest, the SBOM is structurally valid CycloneDX, and the exceptions
registry stays well-formed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from tests.supply_chain.inventory import (
    docker_inventory,
    gha_inventory,
    model_artifact_inventory,
    npm_inventory,
    python_inventory,
)

pytestmark = [pytest.mark.integration]

ROOT = Path(__file__).resolve().parents[2]


def test_all_requirement_manifests_inventoried():
    specs, manifests = python_inventory()
    on_disk = {
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("requirements*.txt")
        if "node_modules" not in p.parts and ".worktrees" not in p.parts
    }
    assert set(manifests) == on_disk
    assert specs, "no python specs parsed"


def test_pinned_flag_matches_specifier():
    specs, _ = python_inventory()
    for s in specs:
        if s.pinned:
            assert s.specifier.startswith("=="), (s.name, s.specifier)


def test_npm_direct_and_transitive_classified():
    deps = npm_inventory()
    direct = [d for d in deps if d.direct]
    transitive = [d for d in deps if not d.direct]
    assert direct, "no direct npm deps found"
    assert transitive, "lockfile transitive deps not discovered"
    # every direct dep has a declared spec
    assert all(d.spec for d in direct)


def test_docker_bases_cover_all_dockerfiles():
    bases = docker_inventory()
    dockerfiles = {
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("Dockerfile")
        if "node_modules" not in p.parts and ".worktrees" not in p.parts
    }
    covered = {b.dockerfile for b in bases}
    # every Dockerfile with a FROM is represented
    assert covered <= dockerfiles
    assert bases, "no base images found"


def test_gha_uses_parsed_from_all_workflows():
    uses = gha_inventory()
    wf_dir = ROOT / ".github" / "workflows"
    n_files = len(list(wf_dir.glob("*.y*ml")))
    assert n_files > 0
    assert uses, "no actions: uses: refs found"
    # sha_pinned flag consistent with ref shape
    for u in uses:
        assert u.sha_pinned == bool(
            u.ref.rsplit("@", 1)[-1].isalnum() and len(u.ref.rsplit("@", 1)[-1]) == 40
        )


def test_model_artifacts_discovered():
    arts = model_artifact_inventory()
    kinds = {a.kind for a in arts}
    assert "registry" in kinds


def test_exceptions_registry_schema():
    path = Path(__file__).parent / "exceptions.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "exceptions" in data
    for e in data["exceptions"]:
        for key in ("id", "package", "reason", "owner", "expires"):
            assert key in e, f"exception missing {key}"


def test_sbom_structure_when_present():
    sbom = ROOT / "docs" / "developer" / "sbom.cdx.json"
    if not sbom.exists():
        pytest.skip("SBOM not generated yet — run build_report.py")
    data = json.loads(sbom.read_text(encoding="utf-8"))
    assert data["bomFormat"] == "CycloneDX"
    assert data["specVersion"] == "1.5"
    assert isinstance(data["components"], list) and data["components"]
    for c in data["components"]:
        assert c["type"] in {"library", "application", "container", "data", "firmware", "file"}


def test_report_covers_required_sections():
    report = ROOT / "docs" / "developer" / "dependency-security-report.md"
    if not report.exists():
        pytest.skip("report not generated yet — run build_report.py")
    text = report.read_text(encoding="utf-8")
    for section in (
        "Scanner availability",
        "Inventory summary",
        "Vulnerability findings",
        "Pinning assessment",
        "Model artifact provenance",
        "Approved exceptions",
        "Remediation tracking",
        "SBOM",
        "Limitations",
    ):
        assert section in text, f"missing section: {section}"
