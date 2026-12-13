"""Build the classified accessibility report from raw runner output.

Usage (from repo root):
    python tests/accessibility/build_report.py \
        --raw frontend/test-artifacts/a11y-raw.json \
        --out tests/accessibility/findings/a11y-report.json \
        --md docs/developer/accessibility-report.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from tests.accessibility.a11y_classification import build_report
except ModuleNotFoundError:  # tests/ dir is on sys.path under pytest/conftest
    from accessibility.a11y_classification import build_report


def render_markdown(report: dict) -> str:
    s = report["summary"]
    counts = s["severity_counts"]
    lines = [
        "# SentinelAI X accessibility report (WCAG 2.2 AA evaluation)",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Base URL: `{report['base_url']}`",
        f"- Routes scanned: {report['scope']['routes_scanned']}",
        f"- Themes: {', '.join(report['scope']['themes'] or [])}",
        f"- axe tags: {', '.join(report['scope']['axe_tags'] or [])}",
        "",
        "## Summary",
        "",
        f"- axe violations: **{s['axe_violations']}**",
        f"- targeted checks: **{s['checks']}**",
        f"- manual records: **{s['manual_records']}**",
        f"- page errors: **{s['page_errors']}**",
        "",
        "| Severity | Count |",
        "|---|---|",
    ]
    for sev in ("CRITICAL", "SERIOUS", "MODERATE", "MINOR"):
        lines.append(f"| {sev} | {counts.get(sev, 0)} |")
    lines += [
        "",
        f"> {s['note']}",
        "",
        "## Open findings (non-pass, non-INFO)",
        "",
        "| ID | Severity | Page | Component | Requirement | Finding | Status |",
        "|---|---|---|---|---|---|---|",
    ]
    def _finding_text(f: dict) -> str:
        detail = f.get("detail") or {}
        check = detail.get("check")
        base = f["actual"] if f["actual"] != "pass" else "pass"
        if check:
            base = f"{check}: {base}"
        if "undersized" in detail:
            base += f" ({len(detail['undersized'])} undersized)"
        if "unlabelled" in detail and isinstance(detail["unlabelled"], list):
            base += f" ({len(detail['unlabelled'])} unlabelled)"
        if detail.get("note"):
            base += f" — {detail['note'][:80]}"
        return base.replace("|", "\\|")[:160]

    for f in report["findings"]:
        if f["severity"] in ("INFO",) and f["actual"] == "pass":
            continue
        lines.append(
            f"| {f['id']} | {f['severity']} | {f['page']} | {f['component']} | "
            f"{f['requirement'][:80]} | {_finding_text(f)} | {f['verification_status']} |"
        )
    lines += [
        "",
        "## Manual verification status",
        "",
        "| ID | Area | Requirement | Result | Status |",
        "|---|---|---|---|---|",
    ]
    for f in report["findings"]:
        if f["source"] != "manual":
            continue
        lines.append(
            f"| {f['id']} | {f['component']} | {f['requirement'][:60]} | "
            f"{f['actual'][:120]} | {f['verification_status']} |"
        )
    lines += [
        "",
        (
            "Automated axe-core scans cover a subset of WCAG 2.2 AA. They do "
            "not establish conformance; `blocked-manual` items require "
            "screen-reader, real-zoom, forced-colors, and physical-device "
            "verification before any compliance claim."
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--md", type=Path, default=None)
    args = ap.parse_args()

    raw = json.loads(args.raw.read_text(encoding="utf-8"))
    report = build_report(raw)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(render_markdown(report), encoding="utf-8")
    counts = report["summary"]["severity_counts"]
    print(
        f"wrote {args.out} — findings={len(report['findings'])} "
        f"axe={report['summary']['axe_violations']} "
        f"counts={ {k: v for k, v in counts.items() if v} }"
    )


if __name__ == "__main__":
    main()
