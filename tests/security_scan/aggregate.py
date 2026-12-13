"""Security scan finding aggregation, classification, dedup and gate.

Consumes the JSON/SARIF artifacts produced by .github/workflows/
security-scan.yml (gitleaks SARIF, bandit JSON, pip-audit JSON, npm audit
JSON, trivy fs/config JSON) plus the repository's approved-exception
registries, then emits:

- ``security-report.md`` — masked findings, severity counts, dedup and
  exception statistics, gate verdict, limitations.
- ``gate-result.json`` — machine-readable verdict for CI.

Gate policy (release readiness):
- FAIL on any unexcepted gitleaks finding (secret material — zero
  tolerance; there is no gitleaks exception mechanism, review path is
  remediation or allowlist-style follow-up).
- FAIL on bandit HIGH severity + HIGH confidence (mirrors the bandit job).
- FAIL on trivy CRITICAL (fs or config).
- FAIL on npm audit "critical" advisories.
- FAIL when the mandatory security-invariants job did not succeed
  (enforced via the workflow ``needs`` graph, recorded here for the
  report).
- pip-audit findings are advisory pending owner dispositions recorded in
  ``tests/supply_chain/exceptions.yaml`` — they are reported and
  exception-tracked but do not fail the gate (documented limitation).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}

# Rule-id prefixes that mark a dependency finding as covered by the
# supply-chain exception registry.
DEP_TOOLS = {"pip-audit", "npm-audit"}


def _sev(value: str | None, default: str = "medium") -> str:
    v = (value or "").lower()
    if v in ("critical", "high", "medium", "low", "info"):
        return v
    if v == "moderate":
        return "medium"
    return default


_SECRET_TOKEN_RE = re.compile(
    r"AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}|"
    r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}|xox[baprs]-[A-Za-z0-9\-]{10,}|"
    r"AIza[0-9A-Za-z_\-]{35}|SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|"
    r"-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----",
)


def _mask(text: str, limit: int = 160) -> str:
    """Redact secret-shaped tokens, then truncate and collapse whitespace."""
    text = _SECRET_TOKEN_RE.sub("***", str(text))
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


def parse_sarif(path: Path, tool: str) -> list[dict]:
    findings = []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return findings
    for run in data.get("runs", []):
        rules = {r.get("id"): r for r in run.get("tool", {}).get("driver", {}).get("rules", [])}
        for res in run.get("results", []):
            rule_id = res.get("ruleId", "unknown")
            sev = "high"
            rule = rules.get(rule_id, {})
            props = rule.get("properties", {})
            if "security-severity" in props:
                try:
                    score = float(props["security-severity"])
                    sev = "critical" if score >= 9.0 else "high" if score >= 7.0 else "medium" if score >= 4.0 else "low"
                except (TypeError, ValueError):
                    pass
            loc = (res.get("locations") or [{}])[0].get("physicalLocation", {})
            art = loc.get("artifactLocation", {}).get("uri", "")
            findings.append({
                "tool": tool, "severity": sev, "file": art,
                "line": loc.get("region", {}).get("startLine"),
                "rule": rule_id, "package": None,
                "message": _mask((res.get("message") or {}).get("text", "")),
            })
    return findings


def parse_bandit(path: Path) -> list[dict]:
    findings = []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return findings
    for r in data.get("results", []):
        sev = r.get("issue_severity", "LOW").lower()
        conf = r.get("issue_confidence", "LOW").lower()
        # Bandit reports severity and confidence separately; gate uses both.
        findings.append({
            "tool": "bandit",
            "severity": _sev(sev, "low"),
            "file": r.get("filename", ""),
            "line": r.get("line_number"),
            "rule": r.get("test_id", "unknown"),
            "package": None,
            "confidence": conf,
            "message": _mask(r.get("issue_text", "")),
        })
    return findings


def parse_pip_audit(path: Path) -> list[dict]:
    findings = []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return findings
    for dep in data.get("dependencies", []):
        for v in dep.get("vulns", []):
            fix = v.get("fix_versions") or []
            findings.append({
                "tool": "pip-audit",
                "severity": "high",  # heuristic: PYSEC/GHSA treated as high pending disposition
                "file": dep.get("name", ""),
                "line": None,
                "rule": v.get("id", "unknown"),
                "package": dep.get("name"),
                "version": dep.get("version"),
                "fix_versions": ", ".join(fix[:3]),
                "message": _mask(v.get("description", "")),
            })
    return findings


def parse_npm_audit(path: Path) -> list[dict]:
    findings = []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return findings
    # npm audit v7+: { vulnerabilities: { name: { severity, via: [...] } } }
    for name, v in (data.get("vulnerabilities") or {}).items():
        sev = _sev(v.get("severity"), "medium")
        via = v.get("via") or []
        rule = "npm-audit"
        msg = ""
        for item in via:
            if isinstance(item, dict):
                rule = item.get("url", rule)
                msg = item.get("title", "")
                break
        findings.append({
            "tool": "npm-audit", "severity": sev, "file": f"frontend/{name}",
            "line": None, "rule": rule, "package": name,
            "message": _mask(msg or f"{len(via)} advisory path(s)"),
        })
    # audit v2 format: { packages: { "node_modules/x": { vulnerabilities: [...] } } }
    for pkg, meta in (data.get("packages") or {}).items():
        vulns = meta.get("vulnerabilities", []) if isinstance(meta, dict) else []
        findings.extend(
            {
                "tool": "npm-audit", "severity": _sev(v.get("severity"), "medium"),
                "file": pkg, "line": None,
                "rule": v.get("id") or v.get("url", "npm-audit"),
                "package": pkg.split("node_modules/")[-1],
                "message": _mask(v.get("title", "")),
            }
            for v in vulns
        )
    return findings


def parse_trivy(path: Path, scan: str) -> list[dict]:
    findings = []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return findings
    for result in data.get("Results", []):
        target = result.get("Target", "")
        for key, kind in (("Vulnerabilities", "vulnerability"),
                          ("Misconfigurations", "misconfiguration"),
                          ("Secrets", "secret")):
            for item in result.get(key, []) or []:
                sev = _sev(item.get("Severity"), "medium")
                rid = item.get("VulnerabilityID") or item.get("ID") or item.get("Title", "trivy")
                findings.append({
                    "tool": f"trivy-{scan}", "kind": kind, "severity": sev,
                    "file": item.get("Target") or target,
                    "line": item.get("StartLine") or item.get("CauseMetadata", {}).get("StartLine"),
                    "rule": rid, "package": item.get("PkgName"),
                    "message": _mask(item.get("Title") or item.get("Description", "")),
                })
    return findings


def collect(artifacts: Path) -> list[dict]:
    findings: list[dict] = []
    for p in sorted(artifacts.rglob("*")):
        if not p.is_file():
            continue
        name = p.name.lower()
        if name.endswith(".sarif"):
            findings += parse_sarif(p, "gitleaks" if "gitleaks" in name else "codeql")
        elif name.startswith("bandit-") and name.endswith(".json"):
            findings += parse_bandit(p)
        elif name.startswith("pip-audit-") and name.endswith(".json"):
            findings += parse_pip_audit(p)
        elif name == "npm-audit.json":
            findings += parse_npm_audit(p)
        elif name.startswith("trivy-fs-") and name.endswith(".json"):
            findings += parse_trivy(p, "fs")
        elif name.startswith("trivy-config-") and name.endswith(".json"):
            findings += parse_trivy(p, "config")
    return findings


def dedup(findings: list[dict]) -> list[dict]:
    """Collapse duplicates on (tool, file, rule, package); keep max severity."""
    best: dict[tuple, dict] = {}
    for f in findings:
        key = (f["tool"], f.get("file") or "", f.get("rule") or "", f.get("package") or "")
        cur = best.get(key)
        if cur is None or SEVERITY_ORDER.get(f["severity"], 0) > SEVERITY_ORDER.get(cur["severity"], 0):
            best[key] = f
    return sorted(best.values(), key=lambda f: (-SEVERITY_ORDER.get(f["severity"], 0), f["tool"], f.get("file") or ""))


def load_exceptions() -> list[dict]:
    path = REPO_ROOT / "tests" / "supply_chain" / "exceptions.yaml"
    if not path.is_file():
        return []
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return list(data.get("exceptions") or [])
    except ImportError:
        return []


def _exception_matches(exc: dict, f: dict) -> bool:
    pkg = (exc.get("package") or "").lower()
    vuln = (exc.get("vuln_id") or "").lower()
    manifest = exc.get("manifest") or "*"
    f_pkg = (f.get("package") or "").lower()
    f_rule = (f.get("rule") or "").lower()
    f_file = (f.get("file") or "").lower()
    if pkg not in ("*", "") and pkg != f_pkg:
        return False
    if vuln not in ("*", "") and vuln not in f_rule and vuln not in f_pkg:
        return False
    return manifest == "*" or manifest.lower() in f_file


def apply_exceptions(findings: list[dict]) -> tuple[list[dict], list[dict]]:
    exceptions = load_exceptions()
    active, suppressed = [], []
    for f in findings:
        if f["tool"] in DEP_TOOLS and any(_exception_matches(e, f) for e in exceptions):
            suppressed.append({**f, "exception": True})
        else:
            active.append(f)
    return active, suppressed


def evaluate_gate(active: list[dict], invariants_ok: bool, scans_ok: bool = True) -> tuple[bool, list[str]]:
    reasons = []
    if not scans_ok:
        reasons.append("one or more scan jobs failed (see job logs)")
    for f in active:
        sev, tool = f["severity"], f["tool"]
        if tool == "gitleaks":
            reasons.append(f"gitleaks finding: {f.get('file')}:{f.get('line')} {f.get('rule')}")
        elif tool == "bandit" and sev == "high" and f.get("confidence") == "high":
            reasons.append(f"bandit HIGH/HIGH: {f.get('file')}:{f.get('line')} {f.get('rule')}")
        elif tool.startswith("trivy") and sev == "critical":
            reasons.append(f"trivy CRITICAL ({tool}): {f.get('file')} {f.get('rule')}")
        elif tool == "npm-audit" and sev == "critical":
            reasons.append(f"npm audit critical: {f.get('package')} {f.get('rule')}")
    if not invariants_ok:
        reasons.append("mandatory security invariants job did not succeed")
    return (not reasons), reasons


def render_report(active, suppressed, dup_count, invariants_ok, scans_ok, passed, reasons, generated) -> str:
    from collections import Counter

    by_tool = Counter(f["tool"] for f in active)
    by_sev = Counter(f["severity"] for f in active)
    lines = [
        "# Defensive Security Scan Report",
        "",
        f"Generated: {generated}",
        f"Gate verdict: **{'PASS' if passed else 'FAIL'}**",
        "",
        "## Summary",
        "",
        f"- Active findings (after dedup + exceptions): {len(active)}",
        f"- Duplicate findings collapsed: {dup_count}",
        f"- Exception-suppressed findings: {len(suppressed)}",
        f"- Mandatory security invariants: {'PASS' if invariants_ok else 'FAIL/NOT RUN'}",
        f"- Scan job results: {'PASS' if scans_ok else 'FAIL'}",
        "",
        "| Tool | Findings |",
        "|---|---|",
    ]
    lines += [f"| {t} | {n} |" for t, n in sorted(by_tool.items())]
    lines += ["", "| Severity | Count |", "|---|---|"]
    lines += [f"| {s} | {n} |" for s, n in sorted(by_sev.items(), key=lambda kv: -SEVERITY_ORDER.get(kv[0], 0))]

    lines += ["", "## Gate failures", ""]
    lines += [f"- {r}" for r in reasons] or ["- none"]

    lines += ["", "## Active findings (masked)", "",
              "| Severity | Tool | Location | Rule | Package | Message |", "|---|---|---|---|---|---|"]
    for f in active[:300]:
        loc = f"`{f.get('file')}:{f.get('line')}`" if f.get("line") else f"`{f.get('file')}`"
        lines.append(
            f"| {f['severity']} | {f['tool']} | {loc} | `{f.get('rule')}` | "
            f"{f.get('package') or '—'} | {_mask(f.get('message', ''), 120)} |"
        )
    if len(active) > 300:
        lines.append(f"| … | truncated | {len(active) - 300} more in gate artifacts | | | |")

    if suppressed:
        lines += ["", "## Exception-suppressed findings", "",
                  "| Tool | Package | Vuln |", "|---|---|---|"]
        for f in suppressed[:100]:
            lines.append(f"| {f['tool']} | {f.get('package')} | `{f.get('rule')}` |")

    lines += [
        "",
        "## False-positive review requirements",
        "",
        (
            "- pip-audit findings carry no upstream severity; they are classed "
            "'high' heuristically and remain advisory until owners record "
            "dispositions in `tests/supply_chain/exceptions.yaml`."
        ),
        (
            "- Bandit MEDIUM/LOW and trivy HIGH findings are reported but do not "
            "fail the gate; triage via `# nosec` (with justification) or "
            ".trivyignore entries reviewed by the owning agent."
        ),
        (
            "- gitleaks findings have no exception path — remediation or history "
            "review is required; the finding table never contains secret values."
        ),
        "",
        "## Limitations",
        "",
        (
            "- CodeQL runs only when `vars.ENABLE_CODEQL == 'true'` (GitHub "
            "Advanced Security availability is plan-dependent); it is never "
            "fake-passed — a disabled plan reports the job as skipped."
        ),
        (
            "- Trivy scans the filesystem and IaC configs; container *image* "
            "scanning happens in cd.yml after build, not here."
        ),
        (
            "- SARIF sources other than gitleaks/CodeQL are parsed generically; "
            "unknown tools degrade to 'medium' severity."
        ),
        (
            "- Absence of findings does not prove security; coverage is limited "
            "to the tools, versions and paths exercised by this workflow."
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("artifacts", type=Path)
    ap.add_argument("--invariants-ok", action="store_true",
                    help="set when the security-invariants job succeeded")
    ap.add_argument("--scans-ok", action="store_true",
                    help="set when all scan jobs succeeded (default: assumed)")
    ap.add_argument("--out", type=Path, default=Path("security-report.md"))
    ap.add_argument("--gate-out", type=Path, default=Path("gate-result.json"))
    args = ap.parse_args()

    raw = collect(args.artifacts)
    findings = dedup(raw)
    active, suppressed = apply_exceptions(findings)
    passed, reasons = evaluate_gate(active, args.invariants_ok, args.scans_ok)
    generated = datetime.now(UTC).isoformat(timespec="seconds")

    report = render_report(active, suppressed, len(raw) - len(findings),
                           args.invariants_ok, args.scans_ok, passed, reasons, generated)
    args.out.write_text(report, encoding="utf-8")
    args.gate_out.write_text(json.dumps({
        "passed": passed, "reasons": reasons,
        "invariants_ok": args.invariants_ok, "scans_ok": args.scans_ok,
        "active_findings": len(active), "suppressed": len(suppressed),
        "duplicates_collapsed": len(raw) - len(findings),
        "generated": generated,
    }, indent=2), encoding="utf-8")
    print(report.split("## Active findings")[0])
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
