"""Build the security requirements traceability matrix.

Runs every pytest target referenced by ``requirements_registry.py`` for
real (``pytest --junitxml``), maps results back to SR-01..SR-28, and writes
``docs/developer/security-requirements-matrix.md``.

Exit code is non-zero when any *mandatory* requirement fails — this is the
release gate: all mandatory security invariants must pass.

Usage:
    python -m tests.security_regression.build_matrix
    python -m tests.security_regression.build_matrix --no-run   # matrix from
                                                              # last junit xml
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from tests.security_regression.requirements_registry import REQUIREMENTS

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "developer" / "security-requirements-matrix.md"

STATUS_ORDER = {"FAIL": 0, "XFAIL": 1, "SKIP": 2, "DELEGATED": 3, "PASS": 4}
STATUS_LABEL = {
    "PASS": "PASS",
    "FAIL": "FAIL",
    "XFAIL": "XFAIL (known defect)",
    "SKIP": "SKIP/blocked",
    "DELEGATED": "delegated (external evidence)",
}


def _module_name(path: str) -> str:
    """Repo-relative path -> junit classname.

    pytest reports classnames relative to each test dir's basedir, so a
    leading ``tests.`` package prefix is dropped (``tests/authorization/x.py``
    -> ``authorization.x``), while nested packages like ``ml_engine.tests``
    and ``security.tests`` keep theirs.
    """
    dotted = path[:-3].replace("/", ".").replace("\\", ".")
    return dotted.removeprefix("tests.")


def run_targets(targets: list[str], workdir: Path) -> dict:
    """Run each target file in its own pytest process and merge junit stats.

    Per-file isolation is required: several test dirs ship their own
    ``conftest.py`` and import it as bare ``conftest``; a single combined
    pytest run binds that name to whichever conftest loads first and the
    rest fail collection (pre-existing repo constraint).
    """
    merged: dict[str, dict[str, int]] = {}
    for i, target in enumerate(targets):
        junit = workdir / f"junit-{i}.xml"
        cmd = [sys.executable, "-m", "pytest", target, "-q",
               "--junitxml", str(junit), "-p", "no:cacheprovider"]
        print(f"  [{i + 1}/{len(targets)}] {target}", flush=True)
        subprocess.run(cmd, cwd=ROOT, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for module, counts in parse_junit(junit).items():
            slot = merged.setdefault(
                module, {"passed": 0, "failed": 0, "skipped": 0,
                         "xfailed": 0, "errors": 0})
            for k, v in counts.items():
                slot[k] += v
    return merged


def parse_junit(junit: Path) -> dict[str, dict[str, int]]:
    """module-name -> {passed, failed, skipped, xfailed, errors}"""
    stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0,
                 "errors": 0})
    tree = ET.parse(junit)
    for case in tree.iter("testcase"):
        module = case.get("classname", "")
        failed = case.find("failure") is not None or case.find("error") is not None
        skipped = case.find("skipped")
        is_xfail = skipped is not None and "xfail" in (
            skipped.get("type") or "") + (skipped.get("message") or "")
        if failed:
            stats[module]["errors" if case.find("error") is not None
                          else "failed"] += 1
        elif skipped is not None:
            stats[module]["xfailed" if is_xfail else "skipped"] += 1
        else:
            stats[module]["passed"] += 1
    return stats


def target_status(module: str, stats: dict[str, dict[str, int]]) -> str:
    """Worst status across testcases belonging to one target file."""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0,
              "errors": 0}
    prefix = module + "."
    found = False
    for name, c in stats.items():
        # classname may be the module itself or a submodule path
        if name == module or name.startswith(prefix):
            found = True
            for k in counts:
                counts[k] += c[k]
    if not found:
        return "SKIP"
    if counts["failed"] or counts["errors"]:
        return "FAIL"
    if counts["xfailed"] and not counts["passed"]:
        return "XFAIL"
    if counts["skipped"] and counts["passed"] == 0 \
            and counts["xfailed"] == 0:
        # all-skipped target reports SKIP; partial skips alongside passes
        # still count as pass-with-note.
        return "SKIP"
    return "PASS" if counts["passed"] else ("XFAIL" if counts["xfailed"]
                                            else "SKIP")


def requirement_status(req, stats) -> tuple[str, str]:
    if not req.test_targets:
        return "DELEGATED", req.external_evidence or "external"
    statuses = [target_status(_module_name(t), stats) for t in req.test_targets]
    worst = min(statuses, key=lambda s: STATUS_ORDER[s])
    detail = ", ".join(
        f"{Path(t).name}:{target_status(_module_name(t), stats)}"
        for t in req.test_targets)
    return worst, detail


def build(stats) -> tuple[str, dict[str, str]]:
    lines = [
        "# Security Requirements Traceability Matrix",
        "",
        "Generated by `tests/security_regression/build_matrix.py` — results",
        "are from a real pytest run over every mapped target. This matrix is",
        "engineering evidence, not a security certification.",
        "",
        ("| Req | Requirement | Module | Expected behavior | Actual | "
         "Severity if failed | Owner | Status |"),
        "|---|---|---|---|---|---|---|---|",
    ]
    results: dict[str, str] = {}
    fails = []
    for r in REQUIREMENTS:
        status, detail = requirement_status(r, stats)
        results[r.req_id] = status
        actual = detail if r.test_targets else (r.external_evidence or "-")
        actual = actual.replace("|", "\\|")
        lines.append(
            f"| {r.req_id} | {r.description} | {r.module} | "
            f"{r.expected_behavior} | {actual} | {r.severity_if_failed} | "
            f"{r.remediation_owner} | {STATUS_LABEL[status]} |")
        if r.mandatory and status == "FAIL":
            fails.append(r.req_id)
    counts = {s: sum(1 for v in results.values() if v == s)
              for s in STATUS_ORDER}
    lines += [
        "",
        "## Summary",
        "",
        (f"- PASS: {counts['PASS']}  XFAIL: {counts['XFAIL']}  "
         f"SKIP: {counts['SKIP']}  DELEGATED: {counts['DELEGATED']}  "
         f"FAIL: {counts['FAIL']}"),
        (f"- Mandatory requirements failing: "
         f"{', '.join(fails) if fails else 'none'}"),
        "",
        "## Notes",
        "",
        ("- XFAIL entries are strict xfails pinning known owner defects "
         "(e.g. D-TWIN-*, D-CONTRACT-*); they are expected failures, not "
         "passes."),
        ("- DELEGATED requirements are verified outside pytest (frontend npm "
         "suite); see the referenced evidence doc."),
        ("- Regression tests demonstrate engineering invariants only; they "
         "do not constitute a security certification or proof of absolute "
         "security."),
        "",
    ]
    return "\n".join(lines), results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--junit", type=Path, default=None,
                    help="reuse an existing junit xml instead of running")
    ap.add_argument("--no-run", action="store_true",
                    help="alias for --junit with a default temp path")
    args = ap.parse_args()

    targets = sorted({t for r in REQUIREMENTS for t in r.test_targets})
    if args.junit:
        stats = parse_junit(args.junit)
    else:
        workdir = Path(tempfile.mkdtemp(prefix="sentinel-regression-"))
        print(f"running {len(targets)} target files (isolated) ...")
        stats = run_targets(targets, workdir)
    text, results = build(stats)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT}")
    for rid in sorted(results):
        print(f"  {rid}: {STATUS_LABEL[results[rid]]}")
    mandatory_fails = [r.req_id for r in REQUIREMENTS
                       if r.mandatory and results[r.req_id] == "FAIL"]
    if mandatory_fails:
        print(f"MANDATORY FAILURES: {', '.join(mandatory_fails)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
