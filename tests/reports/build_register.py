"""Centralized defect register + requirements traceability builder.

Loads ``defects.yaml`` and ``requirements.yaml``, validates them against
the register contract, expands SR-xx references against the authoritative
security registry and ACC-xx references against the acceptance registry,
cross-checks that every defect id referenced by tests is registered, and
renders:

- ``docs/developer/defect-register.md``
- ``docs/developer/requirements-traceability-matrix.md``
- ``docs/developer/remediation-backlog.md``

Usage:
    python -m tests.reports.build_register            # validate + render
    python -m tests.reports.build_register --check    # validate only

Exit code is non-zero on any contract violation — this is a gate, not a
report generator that papers over bad data.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DOCS = ROOT / "docs" / "developer"

SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
STATUSES = {
    "OPEN", "CONFIRMED", "ASSIGNED", "IN_PROGRESS",
    "RESOLVED", "VERIFIED", "DEFERRED", "BLOCKED",
}
VERIFICATIONS = {"NOT_RUN", "XFAIL_PINNED", "FAILED", "PASSED", "MANUAL_REVIEW"}
RTM_STATUSES = {
    "PASSED", "XFAIL_PINNED", "FAILED", "PENDING_PHASE8",
    "NOT_RUN", "MANUAL_REVIEW",
}
ACCEPTANCE = {"ACCEPTED_COMPONENT", "BLOCKED", "PENDING_PHASE8"}
DEFECT_ID_RE = re.compile(r"\bD-[A-Z]+-\d+\b")
REQUIRED_DEFECT_FIELDS = {
    "id", "title", "module", "agent", "severity", "priority",
    "repro_test", "expected", "actual", "evidence", "depends_on",
    "remediation", "status", "verification", "release_impact",
}
REQUIRED_AREA_FIELDS = {
    "id", "title", "owner", "module", "evidence",
    "verification_status", "remaining_dependency", "release_acceptance",
}
REQUIRED_REQ_FIELDS = {
    "id", "title", "impl", "tests", "verification_status",
    "dependency", "acceptance",
}
EXPECTED_AREAS = {
    "REQ-AREA-BACKEND", "REQ-AREA-ZERO-TRUST", "REQ-AREA-AGENT-IDENTITY",
    "REQ-AREA-MCP", "REQ-AREA-HUMAN-APPROVAL", "REQ-AREA-AUDIT",
    "REQ-AREA-ML", "REQ-AREA-ADAPTIVE-LEARNING", "REQ-AREA-RAG",
    "REQ-AREA-PRIVACY", "REQ-AREA-MULTIMODAL", "REQ-AREA-TWIN",
    "REQ-AREA-INFRASTRUCTURE", "REQ-AREA-FRONTEND", "REQ-AREA-RESEARCH",
    "REQ-AREA-QA", "REQ-AREA-INTEGRATION",
}


def _load(name: str) -> dict:
    with open(HERE / name, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _path_exists(ref: str) -> bool:
    """Repo-relative path check; ``::``-suffixed pytest node ids allowed."""
    path = ref.split("::", 1)[0]
    return (ROOT / path).exists()


def _referenced_defect_ids() -> set[str]:
    ids: set[str] = set()
    for py in (ROOT / "tests").rglob("*.py"):
        ids.update(DEFECT_ID_RE.findall(py.read_text(encoding="utf-8")))
    return ids


def validate() -> tuple[list[str], dict, dict]:
    """Return (errors, defects_doc, requirements_doc)."""
    errors: list[str] = []
    defects_doc = _load("defects.yaml")
    req_doc = _load("requirements.yaml")

    defects = defects_doc.get("defects") or []
    seen: set[str] = set()
    for d in defects:
        missing = REQUIRED_DEFECT_FIELDS - d.keys()
        if missing:
            errors.append(f"{d.get('id', '?')}: missing fields {sorted(missing)}")
            continue
        did = d["id"]
        if did in seen:
            errors.append(f"duplicate defect id {did}")
        seen.add(did)
        if d["severity"] not in SEVERITIES:
            errors.append(f"{did}: bad severity {d['severity']}")
        if d["priority"] not in PRIORITIES:
            errors.append(f"{did}: bad priority {d['priority']}")
        if d["status"] not in STATUSES:
            errors.append(f"{did}: bad status {d['status']}")
        if d["verification"] not in VERIFICATIONS:
            errors.append(f"{did}: bad verification {d['verification']}")
        # No resolved-without-verification.
        if d["status"] in {"RESOLVED", "VERIFIED"} and d["verification"] != "PASSED":
            errors.append(
                f"{did}: status {d['status']} requires verification PASSED, "
                f"got {d['verification']}"
            )
        if d["status"] == "VERIFIED" and not d.get("verification_evidence"):
            errors.append(f"{did}: VERIFIED requires verification_evidence")
        if not _path_exists(d["repro_test"]):
            errors.append(f"{did}: repro_test path missing: {d['repro_test']}")
        if not _path_exists(d["evidence"]):
            errors.append(f"{did}: evidence path missing: {d['evidence']}")

    # Every D-* id referenced by tests must be registered.
    registered = {d["id"] for d in defects}
    errors.extend(
        f"defect id {rid} referenced in tests/ but not registered"
        for rid in sorted(_referenced_defect_ids() - registered)
    )

    # Requirements traceability.
    from tests.end_to_end.acceptance_registry import BY_ID as ACC_BY_ID
    from tests.security_regression.requirements_registry import (
        REQUIREMENTS as SR_REQS,
    )

    sr_by_id = {r.req_id: r for r in SR_REQS}
    areas = req_doc.get("areas") or []
    area_ids = {a.get("id") for a in areas}
    if area_ids != EXPECTED_AREAS:
        errors.append(
            f"area id mismatch: missing={sorted(EXPECTED_AREAS - area_ids)} "
            f"extra={sorted(area_ids - EXPECTED_AREAS)}"
        )
    for a in areas:
        aid = a.get("id", "?")
        missing = REQUIRED_AREA_FIELDS - a.keys()
        if missing:
            errors.append(f"{aid}: missing fields {sorted(missing)}")
            continue
        if a["verification_status"] not in RTM_STATUSES:
            errors.append(f"{aid}: bad verification_status {a['verification_status']}")
        if a["release_acceptance"] not in ACCEPTANCE:
            errors.append(f"{aid}: bad release_acceptance {a['release_acceptance']}")
        if not _path_exists(a["evidence"]):
            errors.append(f"{aid}: evidence missing: {a['evidence']}")
        errors.extend(
            f"{aid}: unknown SR ref {sr}"
            for sr in a.get("sr") or []
            if sr not in sr_by_id
        )
        errors.extend(
            f"{aid}: unknown ACC ref {acc}"
            for acc in a.get("acc") or []
            if acc not in ACC_BY_ID
        )
        errors.extend(
            f"{aid}/{r.get('id', '?')}: test path missing {t}"
            for r in a.get("requirements") or []
            for t in r.get("tests", [])
            if not _path_exists(t)
        )
        for r in a.get("requirements") or []:
            rmissing = REQUIRED_REQ_FIELDS - r.keys()
            if rmissing:
                errors.append(f"{aid}/{r.get('id','?')}: missing {sorted(rmissing)}")
                continue
            if r["verification_status"] not in RTM_STATUSES:
                errors.append(
                    f"{aid}/{r['id']}: bad status {r['verification_status']}"
                )

    return errors, defects_doc, req_doc


def _sev_rank(s: str) -> int:
    return {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFORMATIONAL": 4}[s]


def render_defect_register(defects_doc: dict) -> str:
    defects = sorted(defects_doc["defects"], key=lambda d: (_sev_rank(d["severity"]), d["id"]))
    lines = [
        "# Defect Register — SentinelAI X",
        "",
        ("Generated by `python -m tests.reports.build_register` from "
         "`tests/reports/defects.yaml`. Do not edit by hand."),
        "",
        f"Total defects: **{len(defects)}**",
        "",
        "| ID | Title | Module | Agent | Severity | Priority | Status | Verification |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for d in defects:
        title = d["title"].replace("|", "\\|")
        lines.append(
            f"| {d['id']} | {title} | `{d['module']}` | {d['agent']} | "
            f"{d['severity']} | {d['priority']} | {d['status']} | "
            f"{d['verification']} |"
        )
    lines += ["", "## Detail", ""]
    for d in defects:
        lines += [
            f"### {d['id']} — {d['title']}",
            "",
            f"- **Module:** `{d['module']}` — **Agent:** {d['agent']}",
            f"- **Severity / Priority:** {d['severity']} / {d['priority']}",
            f"- **Status:** {d['status']} — **Verification:** {d['verification']}",
            f"- **Repro:** `{d['repro_test']}`",
            f"- **Expected:** {d['expected']}",
            f"- **Actual:** {d['actual']}",
            f"- **Evidence:** `{d['evidence']}`",
            f"- **Depends on:** {', '.join(d['depends_on']) or 'none'}",
            f"- **Remediation:** {d['remediation']}",
            f"- **Release impact:** {d['release_impact']}",
            "",
        ]
    return "\n".join(lines)


def render_rtm(req_doc: dict) -> str:
    from tests.end_to_end.acceptance_registry import BY_ID as ACC_BY_ID
    from tests.security_regression.requirements_registry import (
        REQUIREMENTS as SR_REQS,
    )

    sr_by_id = {r.req_id: r for r in SR_REQS}
    lines = [
        "# Requirements Traceability Matrix — SentinelAI X",
        "",
        ("Generated by `python -m tests.reports.build_register` from "
         "`tests/reports/requirements.yaml` + authoritative registries "
         "(SR-01..28, ACC-01..18). Do not edit by hand."),
        "",
        ("| Area | Owner | Module | SR reqs | Explicit reqs | ACC | "
         "Verification | Release acceptance |"),
        "|---|---|---|---|---|---|---|---|",
    ]
    total_sr = total_req = 0
    for a in req_doc["areas"]:
        srs = a.get("sr") or []
        reqs = a.get("requirements") or []
        accs = a.get("acc") or []
        total_sr += len(srs)
        total_req += len(reqs) + len(srs)
        sr_cell = ", ".join(srs) if srs else "—"
        req_cell = ", ".join(r["id"] for r in reqs) if reqs else "—"
        acc_cell = f"{len(accs)} workflows" if accs else "—"
        lines.append(
            f"| {a['id']} {a['title']} | {a['owner']} | `{a['module']}` | "
            f"{sr_cell} | {req_cell} | {acc_cell} | {a['verification_status']} | "
            f"{a['release_acceptance']} |"
        )
    lines += [
        "",
        (f"**Totals:** {len(req_doc['areas'])} areas, {total_req} mapped "
         f"requirements ({total_sr} security SR references expanded below, "
         f"{total_req - total_sr} explicit)."),
        "",
        "## Security requirement detail (SR-01..SR-28)",
        "",
        "| Req | Description | Module | Owner | Test targets |",
        "|---|---|---|---|---|",
    ]
    for a in req_doc["areas"]:
        for sr_id in a.get("sr") or []:
            r = sr_by_id[sr_id]
            lines.append(
                f"| {r.req_id} | {r.description} | `{r.module}` | "
                f"{r.remediation_owner} | {', '.join(r.test_targets)} |"
            )
    lines += ["", "## Explicit requirement detail", ""]
    for a in req_doc["areas"]:
        for r in a.get("requirements") or []:
            lines += [
                f"### {r['id']} — {r['title']} ({a['id']})",
                "",
                f"- **Impl:** {r['impl']}",
                f"- **Tests:** {', '.join(f'`{t}`' for t in r['tests'])}",
                f"- **Verification:** {r['verification_status']}",
                f"- **Dependency:** {r['dependency']}",
                f"- **Acceptance:** {r['acceptance']}",
                "",
            ]
    lines += ["## Acceptance workflows (ACC-01..18)", ""]
    for a in req_doc["areas"]:
        for acc_id in a.get("acc") or []:
            w = ACC_BY_ID[acc_id]
            lines.append(f"- **{w.workflow_id}** {w.title} — Phase 8 gated "
                         f"(`SENTINEL_E2E_URL`); owner: {a['owner']}")
    lines.append("")
    return "\n".join(lines)


def render_backlog(defects_doc: dict, req_doc: dict) -> str:
    defects = defects_doc["defects"]
    open_defects = [d for d in defects if d["status"] not in {"RESOLVED", "VERIFIED"}]

    def rank(d: dict) -> tuple:
        sev = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFORMATIONAL": 4}[d["severity"]]
        pri = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}[d["priority"]]
        return (pri, sev, d["id"])

    lines = [
        "# Prioritized Remediation Backlog — SentinelAI X",
        "",
        ("Generated by `python -m tests.reports.build_register`. Ordered by "
         "priority then severity. Owners: Claude Code coordinates Phase 8; "
         "module owners fix defects in their own trees (cross-module edits "
         "prohibited per AGENTS.md)."),
        "",
        "| # | ID | Severity | Priority | Status | Owner | Title |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, d in enumerate(sorted(open_defects, key=rank), 1):
        lines.append(
            f"| {i} | {d['id']} | {d['severity']} | {d['priority']} | "
            f"{d['status']} | {d['agent']} | {d['title']} |"
        )
    lines += ["", "## Phase 8 critical path (Claude Code)", ""]
    phase8 = [d for d in open_defects if d["status"] == "BLOCKED"]
    if phase8:
        for d in sorted(phase8, key=rank):
            lines.append(f"- **{d['id']}** ({d['agent']}): {d['remediation']}")
    else:
        lines.append("- None currently BLOCKED.")
    blocked_areas = [
        a for a in req_doc["areas"] if a["release_acceptance"] == "BLOCKED"
    ]
    lines += [
        "",
        "## Areas blocked from acceptance",
        "",
    ]
    for a in blocked_areas:
        lines.append(f"- **{a['id']}** {a['title']}: {a['remaining_dependency']}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="validate only; do not render docs")
    args = parser.parse_args()

    errors, defects_doc, req_doc = validate()
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    n_defects = len(defects_doc["defects"])
    n_areas = len(req_doc["areas"])
    n_sr = sum(len(a.get("sr") or []) for a in req_doc["areas"])
    n_acc = sum(len(a.get("acc") or []) for a in req_doc["areas"])
    print(f"register OK: {n_defects} defects, {n_areas} areas, "
          f"{n_sr} SR refs, {n_acc} ACC refs")

    if not args.check:
        DOCS.mkdir(parents=True, exist_ok=True)
        (DOCS / "defect-register.md").write_text(
            render_defect_register(defects_doc), encoding="utf-8"
        )
        (DOCS / "requirements-traceability-matrix.md").write_text(
            render_rtm(req_doc), encoding="utf-8"
        )
        (DOCS / "remediation-backlog.md").write_text(
            render_backlog(defects_doc, req_doc), encoding="utf-8"
        )
        print("rendered: defect-register.md, "
              "requirements-traceability-matrix.md, remediation-backlog.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
