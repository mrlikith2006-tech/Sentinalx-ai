"""Vulnerability scanning for the supply-chain report.

Wraps the locally installed tools and normalizes their output:

- ``python -m pip_audit -r <manifest> --format json`` per Python manifest
- ``npm audit --json`` in ``frontend/``

Scanners that are unavailable are reported as ``unavailable`` — never
silently skipped. Results are cached under ``tests/supply_chain/results/``
(git-ignored) so report regeneration is reproducible offline via
``--reuse``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = Path(__file__).resolve().parent / "results"


@dataclass
class Finding:
    scanner: str
    package: str
    installed_version: str
    vuln_id: str
    fix_versions: list[str]
    source: str  # manifest / lockfile / image
    aliases: list[str] = field(default_factory=list)
    severity: str = "unscored"
    affected: bool = True  # confirmed vs potentially-relevant


@dataclass
class ScanOutcome:
    scanner: str
    target: str
    status: str  # ok | unavailable | error
    detail: str = ""
    findings: list[Finding] = field(default_factory=list)


def _run(cmd: list[str], cwd: Path, timeout: int = 600) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _pip_audit_manifest(manifest: str) -> ScanOutcome:
    path = ROOT / manifest
    if not path.exists():
        return ScanOutcome("pip-audit", manifest, "error", "manifest missing")
    code, out = _run(
        [
            sys.executable,
            "-m",
            "pip_audit",
            "-r",
            str(path),
            "--format",
            "json",
            "--progress-spinner",
            "off",
        ],
        cwd=ROOT,
        timeout=900,
    )
    data = {}
    start = out.find("{")
    if start >= 0:
        try:
            # stderr status lines may precede/follow the JSON document
            data, _ = json.JSONDecoder().raw_decode(out[start:])
        except json.JSONDecodeError:
            data = {}
    deps = data.get("dependencies", [])
    findings = []
    for dep in deps:
        for v in dep.get("vulns", []):
            fix = v.get("fix_versions") or []
            findings.append(
                Finding(
                    scanner="pip-audit",
                    package=dep.get("name", "?"),
                    installed_version=dep.get("version", "?"),
                    vuln_id=v.get("id", "?"),
                    fix_versions=fix,
                    source=manifest,
                    aliases=v.get("aliases") or [],
                )
            )
    status = "ok" if code in (0, 1) else "error"  # exit 1 = vulns found
    return ScanOutcome("pip-audit", manifest, status, f"{len(findings)} finding(s)", findings)


def _npm_audit() -> ScanOutcome:
    fe = ROOT / "frontend"
    if not (fe / "package-lock.json").exists():
        return ScanOutcome("npm-audit", "frontend", "error", "no package-lock.json")
    code, out = _run(
        ["npm.cmd" if sys.platform == "win32" else "npm", "audit", "--json"], cwd=fe, timeout=600
    )
    try:
        data, _ = json.JSONDecoder().raw_decode(out[out.index("{") :])
    except (json.JSONDecodeError, ValueError):
        return ScanOutcome("npm-audit", "frontend", "error", "unparseable output")
    findings = []
    findings += [
        Finding(
            scanner="npm-audit",
            package=name,
            installed_version=item.get("range", "?"),
            vuln_id=item.get("url", "?").rsplit("/", 1)[-1] or item.get("title", "?"),
            fix_versions=[
                v.get("fixAvailable")
                if isinstance(v.get("fixAvailable"), str)
                else "upgrade available"
            ]
            if v.get("fixAvailable")
            else [],
            source="frontend/package-lock.json",
            severity=v.get("severity", "unknown"),
        )
        for name, v in (data.get("vulnerabilities") or {}).items()
        for item in (v.get("via") or [])
        if isinstance(item, dict)
        # string `via` entries are transitive dep names, not advisories
    ]
    meta = data.get("metadata", {}).get("vulnerabilities", {})
    return ScanOutcome(
        "npm-audit",
        "frontend",
        "ok" if code in (0, 1) else "error",
        f"{meta.get('total', '?')} total",
        findings,
    )


def _scanner_available(cmd: list[str]) -> bool:
    import shutil

    return shutil.which(cmd[0]) is not None or cmd[0].endswith(".py")


EXTERNAL_SCANNERS = [
    ("osv-scanner", ["osv-scanner", "--version"]),
    ("trivy", ["trivy", "--version"]),
    ("cyclonedx-py", [sys.executable, "-m", "cyclonedx_py", "--version"]),
    ("grype", ["grype", "version"]),
    ("syft", ["syft", "version"]),
    ("deptry", [sys.executable, "-m", "deptry", "--version"]),
    ("vulture", [sys.executable, "-m", "vulture", "--version"]),
]


def scanner_availability() -> dict[str, str]:
    out = {}
    for name, cmd in EXTERNAL_SCANNERS:
        if cmd[0] == sys.executable:
            code, _ = _run(cmd, cwd=ROOT, timeout=60)
        else:
            import shutil

            code = 0 if shutil.which(cmd[0]) else 1
        out[name] = "available" if code == 0 else "unavailable"
    # pip-audit + npm audit availability
    code, _ = _run([sys.executable, "-m", "pip_audit", "--version"], cwd=ROOT, timeout=60)
    out["pip-audit"] = "available" if code == 0 else "unavailable"
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    import shutil

    out["npm-audit"] = "available" if shutil.which(npm) else "unavailable"
    return out


def run_all_scans(
    manifests: list[str], reuse: bool = False
) -> tuple[list[ScanOutcome], dict[str, str]]:
    RESULTS.mkdir(parents=True, exist_ok=True)
    availability = scanner_availability()
    outcomes: list[ScanOutcome] = []

    for manifest in manifests:
        cache = RESULTS / (manifest.replace("/", "_") + ".json")
        if reuse and cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            outcomes.append(
                ScanOutcome(
                    scanner=data["scanner"],
                    target=data["target"],
                    status=data["status"],
                    detail=data["detail"],
                    findings=[Finding(**f) for f in data["findings"]],
                )
            )
            continue
        oc = _pip_audit_manifest(manifest)
        outcomes.append(oc)
        cache.write_text(
            json.dumps(
                {
                    "scanner": oc.scanner,
                    "target": oc.target,
                    "status": oc.status,
                    "detail": oc.detail,
                    "findings": [f.__dict__ for f in oc.findings],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    npm_cache = RESULTS / "frontend_npm_audit.json"
    if reuse and npm_cache.exists():
        data = json.loads(npm_cache.read_text(encoding="utf-8"))
        outcomes.append(
            ScanOutcome(
                scanner=data["scanner"],
                target=data["target"],
                status=data["status"],
                detail=data["detail"],
                findings=[Finding(**f) for f in data["findings"]],
            )
        )
    else:
        oc = _npm_audit()
        outcomes.append(oc)
        npm_cache.write_text(
            json.dumps(
                {
                    "scanner": oc.scanner,
                    "target": oc.target,
                    "status": oc.status,
                    "detail": oc.detail,
                    "findings": [f.__dict__ for f in oc.findings],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    return outcomes, availability
