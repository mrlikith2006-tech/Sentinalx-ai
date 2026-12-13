"""Contract tests for the security-scan aggregation/gate logic."""

from __future__ import annotations

import json
from pathlib import Path

from tests.security_scan import aggregate


def _write(tmp_path: Path, name: str, payload) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def test_bandit_parser_classifies_severity(tmp_path):
    _write(tmp_path, "bandit-backend.json", {"results": [
        {"filename": "backend/x.py", "line_number": 3, "test_id": "B101",
         "issue_severity": "HIGH", "issue_confidence": "HIGH",
         "issue_text": "assert used"},
        {"filename": "backend/y.py", "line_number": 9, "test_id": "B311",
         "issue_severity": "LOW", "issue_confidence": "HIGH",
         "issue_text": "random"},
    ]})
    findings = aggregate.parse_bandit(tmp_path / "bandit-backend.json")
    assert len(findings) == 2
    assert findings[0]["severity"] == "high"
    assert findings[0]["confidence"] == "high"
    assert findings[1]["severity"] == "low"


def test_pip_audit_parser_extracts_vulns(tmp_path):
    _write(tmp_path, "pip-audit-req.json", {"dependencies": [
        {"name": "starlette", "version": "0.52.1",
         "vulns": [{"id": "PYSEC-2026-161", "fix_versions": ["1.3.1"],
                    "description": "DoS"}]},
        {"name": "clean-pkg", "version": "1.0", "vulns": []},
    ]})
    findings = aggregate.parse_pip_audit(tmp_path / "pip-audit-req.json")
    assert len(findings) == 1
    assert findings[0]["package"] == "starlette"
    assert findings[0]["rule"] == "PYSEC-2026-161"
    assert "1.3.1" in findings[0]["fix_versions"]


def test_npm_audit_parser_handles_v7_format(tmp_path):
    _write(tmp_path, "npm-audit.json", {"vulnerabilities": {
        "lodash": {"severity": "high", "via": [{"title": "proto pollution", "url": "https://x"}]},
        "minor": {"severity": "moderate", "via": ["a"]},
    }})
    findings = aggregate.parse_npm_audit(tmp_path / "npm-audit.json")
    assert len(findings) == 2
    assert findings[0]["severity"] == "high"


def test_trivy_parser_covers_vulns_misconfig_secrets(tmp_path):
    _write(tmp_path, "trivy-fs-results.json", {"Results": [{
        "Target": "backend/Dockerfile",
        "Vulnerabilities": [{"VulnerabilityID": "CVE-2026-1", "Severity": "CRITICAL",
                             "PkgName": "openssl", "Title": "RCE"}],
        "Misconfigurations": [{"ID": "DS-0002", "Severity": "HIGH", "Title": "root user"}],
        "Secrets": [{"RuleID": "private-key", "Severity": "CRITICAL", "Title": "key"}],
    }]})
    findings = aggregate.parse_trivy(tmp_path / "trivy-fs-results.json", "fs")
    assert len(findings) == 3
    kinds = {f["kind"] for f in findings}
    assert kinds == {"vulnerability", "misconfiguration", "secret"}


def test_sarif_parser_reads_security_severity(tmp_path):
    _write(tmp_path, "gitleaks.sarif", {"runs": [{
        "tool": {"driver": {"rules": [{"id": "generic-api-key",
            "properties": {"security-severity": "9.5"}}]}},
        "results": [{"ruleId": "generic-api-key",
                     "locations": [{"physicalLocation": {
                         "artifactLocation": {"uri": "src/x.py"},
                         "region": {"startLine": 10}}}],
                     "message": {"text": "possible key"}}],
    }]})
    findings = aggregate.parse_sarif(tmp_path / "gitleaks.sarif", "gitleaks")
    assert findings[0]["severity"] == "critical"
    assert findings[0]["file"] == "src/x.py"


def test_dedup_keeps_max_severity():
    findings = [
        {"tool": "t", "severity": "low", "file": "a.py", "rule": "r", "package": None},
        {"tool": "t", "severity": "critical", "file": "a.py", "rule": "r", "package": None},
        {"tool": "t", "severity": "low", "file": "b.py", "rule": "r", "package": None},
    ]
    out = aggregate.dedup(findings)
    assert len(out) == 2
    assert out[0]["severity"] == "critical"


def test_gate_fails_on_gitleaks_and_trivy_critical():
    active = [
        {"tool": "gitleaks", "severity": "high", "file": "x", "rule": "key"},
        {"tool": "trivy-fs", "severity": "critical", "file": "Dockerfile", "rule": "CVE-1"},
        {"tool": "pip-audit", "severity": "high", "file": "starlette", "rule": "PYSEC-1"},
    ]
    passed, reasons = aggregate.evaluate_gate(active, invariants_ok=True)
    assert not passed
    assert any("gitleaks" in r for r in reasons)
    assert any("trivy" in r for r in reasons)
    # pip-audit alone does not fail the gate
    passed2, _ = aggregate.evaluate_gate([active[2]], invariants_ok=True)
    assert passed2


def test_gate_fails_on_bandit_high_conf_and_invariants():
    active = [{"tool": "bandit", "severity": "high", "confidence": "high",
               "file": "x.py", "line": 1, "rule": "B101"}]
    passed, _ = aggregate.evaluate_gate(active, invariants_ok=True)
    assert not passed
    passed2, reasons = aggregate.evaluate_gate([], invariants_ok=False)
    assert not passed2 and any("invariants" in r for r in reasons)


def test_gate_fails_on_failed_scan_jobs():
    passed, reasons = aggregate.evaluate_gate([], invariants_ok=True, scans_ok=False)
    assert not passed and any("scan jobs" in r for r in reasons)


def test_exceptions_yaml_schema():
    """Exception registry entries must carry required fields when present."""
    import yaml

    path = Path(aggregate.REPO_ROOT) / "tests/supply_chain/exceptions.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for e in data.get("exceptions") or []:
        for field in ("package", "vuln_id", "reason", "owner", "expires"):
            assert e.get(field), f"exception missing {field}: {e}"


def test_report_masks_and_forbids_raw_secrets(tmp_path):
    """Rendered report must not contain secret-shaped literals."""
    active = [{"tool": "gitleaks", "severity": "high", "file": "x.py",
               "line": 1, "rule": "generic-api-key",
               "message": "possible " + "AKIA" + "IOSFODNN7EXAMPLE"}]
    text = aggregate.render_report(active, [], 0, True, True, False, ["r"], "now")
    import re

    assert not re.search(r"AKIA[0-9A-Z]{16}", text)
    assert "***" in text
