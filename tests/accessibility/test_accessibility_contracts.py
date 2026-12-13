"""Cross-project accessibility contract checks.

These tests do NOT duplicate axe scans — they verify the QA framework
itself is intact: the browser runner exists and is wired, axe-core is a
pinned devDependency, the classification taxonomy is complete, CI invokes
the suite, and the committed findings report satisfies the required
schema. Frontend-owned evidence lives in frontend/tests/; this directory
holds only these pointer/contract checks per tests/accessibility/README.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.accessibility

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
FINDINGS = Path(__file__).parent / "findings" / "a11y-report.json"
REPORT_MD = REPO / "docs" / "developer" / "accessibility-report.md"
WORKFLOW = REPO / ".github" / "workflows" / "frontend-tests.yml"

REQUIRED_FINDING_FIELDS = {
    "id",
    "page",
    "component",
    "requirement",
    "actual",
    "severity",
    "remediation",
    "verification_status",
}
VALID_SEVERITIES = {"CRITICAL", "SERIOUS", "MODERATE", "MINOR", "INFO"}
VALID_STATUSES = {
    "verified-automated",
    "verified-manual",
    "detected-automated",
    "blocked-manual",
    "review",
}


def _load_report() -> dict:
    assert FINDINGS.exists(), (
        "classified a11y report missing — run frontend/tests/a11y-report.mjs "
        "then tests/accessibility/build_report.py"
    )
    return json.loads(FINDINGS.read_text(encoding="utf-8"))


class TestFrameworkPresence:
    def test_browser_runner_exists(self):
        runner = FRONTEND / "tests" / "a11y-report.mjs"
        assert runner.exists(), "a11y report runner missing"
        text = runner.read_text(encoding="utf-8")
        assert "axe.run" in text or "axe.min.js" in text
        assert "reducedMotion" in text
        assert "Escape" in text  # dialog focus-return coverage

    def test_opencode_reflow_suite_intact(self):
        suite = FRONTEND / "tests" / "accessibility-browser.mjs"
        assert suite.exists(), "OpenCode accessibility-browser suite removed"

    def test_axe_core_pinned_devdependency(self):
        pkg = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        assert "axe-core" in deps, "axe-core must remain a declared dependency"
        assert re.match(r"^\d+\.\d+\.\d+$", deps["axe-core"]), (
            "axe-core must be pinned to an exact version"
        )

    def test_npm_script_wired(self):
        pkg = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
        scripts = pkg.get("scripts", {})
        assert "test:accessibility" in scripts
        assert scripts["test:accessibility"].endswith("accessibility-browser.mjs")

    def test_ci_invokes_a11y_suite(self):
        assert WORKFLOW.exists()
        assert "test:accessibility" in WORKFLOW.read_text(encoding="utf-8")


class TestClassificationTaxonomy:
    def test_severity_scale_complete(self):
        from accessibility import a11y_classification as ac

        assert set(ac.SEVERITIES) == {"CRITICAL", "SERIOUS", "MODERATE", "MINOR"}

    def test_axe_impact_mapping_covers_all_levels(self):
        from accessibility import a11y_classification as ac

        for impact in ("critical", "serious", "moderate", "minor"):
            rule = f"unmapped-{impact}"
            assert ac.severity_for_axe(rule, impact) in VALID_SEVERITIES

    def test_every_remediation_key_is_a_real_rule_prefix(self):
        from accessibility import a11y_classification as ac

        # Remediation keys must be plausible axe rule ids/prefixes.
        for key in ac._REMEDIATION:
            assert re.fullmatch(r"[a-z0-9-]+", key), key

    def test_status_values_constrained(self):
        from accessibility import a11y_classification as ac

        assert set(ac.VERIFICATION_STATUSES) == VALID_STATUSES


class TestCommittedReport:
    @pytest.fixture(scope="class")
    def report(self) -> dict:
        return _load_report()

    def test_schema_version(self, report):
        assert report["schema"] == "sentinelai-x/a11y-report/1"

    def test_summary_counts_consistent(self, report):
        s = report["summary"]
        findings = report["findings"]
        assert (
            s["checks"] + s["manual_records"] + s["axe_violations"]
            == len(findings)
        )
        counts = s["severity_counts"]
        for sev, n in counts.items():
            actual = sum(1 for f in findings if f["severity"] == sev)
            assert actual == n, f"severity count mismatch for {sev}"

    def test_every_finding_has_required_fields(self, report):
        for f in report["findings"]:
            missing = REQUIRED_FINDING_FIELDS - set(f)
            assert not missing, f"{f.get('id')} missing {missing}"
            assert f["severity"] in VALID_SEVERITIES, f["id"]
            assert f["verification_status"] in VALID_STATUSES, f["id"]
            assert f["requirement"], f"{f['id']} lacks WCAG requirement mapping"
            assert f["remediation"], f"{f['id']} lacks remediation"

    def test_ids_unique(self, report):
        ids = [f["id"] for f in report["findings"]]
        assert len(ids) == len(set(ids))

    def test_blocked_manual_items_have_remediation(self, report):
        blocked = [
            f
            for f in report["findings"]
            if f["verification_status"] == "blocked-manual"
        ]
        for f in blocked:
            assert f["remediation"] and "manual" in f["remediation"].lower()

    def test_no_compliance_claim_in_report(self):
        if REPORT_MD.exists():
            text = REPORT_MD.read_text(encoding="utf-8").lower()
            assert "wcag 2.2 aa compliant" not in text
            assert "fully accessible" not in text
            assert "wcag conformance" in text or "conformance" in text

    def test_report_covers_all_25_areas(self, report):
        coverage = report.get("coverage", {})
        missing = [str(i) for i in range(1, 26) if not coverage.get(str(i))]
        assert not missing, f"QA areas without evidence mapping: {missing}"
        for area, evidence in coverage.items():
            assert evidence, f"area {area} has empty evidence list"
