"""Build the secret-scanning report.

Reads results/secret-scan.json, results/history-scan.json and runs the
repository configuration checks, then writes
docs/developer/secret-scan-report.md. All secret material is masked —
reports contain file/line/rule/commit metadata only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from tests.secret_scanning import history_scan, repo_checks, scanner

RESULTS_DIR = Path(__file__).resolve().parent / "results"
REPORT_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "developer" / "secret-scan-report.md"
)


def _load(name: str) -> dict | list:
    p = RESULTS_DIR / name
    if not p.is_file():
        return [] if name.endswith("scan.json") and name == "secret-scan.json" else {}
    return json.loads(p.read_text(encoding="utf-8"))


def _mask_finding(f: dict) -> str:
    if f.get("source") == "git-history":
        loc = f"`{f['file']}:{f['line']}` @ `{f['commit'][:10]}`"
    else:
        loc = f"`{f['file']}:{f['line']}`"
    return f"| {f['severity']} | {f['rule']} | {loc} | `{f.get('secret_id', '')}` |"


def build() -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    head = scanner.load_cached_or_scan()
    scanner.write_results(head)
    hist = history_scan.scan_history()
    history_scan.write_results(hist)
    checks = repo_checks.run_all()

    live = [f for f in head if not f.get("allowlisted")]
    allowlisted = [f for f in head if f.get("allowlisted")]
    head_by_sev: dict[str, int] = {}
    for f in live:
        head_by_sev[f["severity"]] = head_by_sev.get(f["severity"], 0) + 1
    hist_rules: dict[str, int] = {}
    for f in hist["findings"]:
        hist_rules[f["rule"]] = hist_rules.get(f["rule"], 0) + 1

    lines = [
        "# Secret Scanning & Repository Configuration Report",
        "",
        f"Generated: {datetime.now(UTC).isoformat(timespec='seconds')}",
        "",
        "## Coverage",
        "",
        "| Scanner | Scope | Result |",
        "|---|---|---|",
        f"| detect-secrets 1.5.0 (all plugins) | HEAD working tree, "
        f"{len(live)} live + {len(allowlisted)} allowlisted findings | "
        + (", ".join(f"{k}: {v}" for k, v in sorted(head_by_sev.items())) or "none") + " |",
        f"| git-history high-signal patterns | {hist['revisions']} revisions, "
        f"{len(hist['findings'])} findings | "
        + (", ".join(f"{k}: {v}" for k, v in sorted(hist_rules.items())) or "none") + " |",
        "| Secure-config checks | 7 check groups (RC-1..RC-8) | see below |",
        "",
        (
            "Exclusions: node_modules, .venv, .git, .next, test-artifacts, "
            "__pycache__, results dirs, package-lock.json, *.lock, *.min.js/css. "
            "Lockfile integrity hashes are not secrets."
        ),
        "",
        (
            "CI complement: `.github/workflows/security-scan.yml` runs gitleaks "
            "over full history (schedule/main) and PR ranges with SARIF output."
        ),
        "",
        "## Working-tree findings (masked)",
        "",
        "| Severity | Rule | Location | Secret ID |",
        "|---|---|---|---|",
    ]
    detailed = [f for f in live if f["severity"] in ("critical", "high", "medium")]
    entropy = [f for f in live if f["severity"] == "low"]
    lines += [_mask_finding(f) for f in detailed] or ["| — | — | no findings | — |"]

    if entropy:
        from collections import Counter

        by_file = Counter(f["file"] for f in entropy)
        lines += [
            "",
            f"### Low-severity heuristic findings ({len(entropy)})",
            "",
            (
                "Entropy-based detectors (Hex/Base64 High Entropy String) flag "
                "hashes, digests and encoded blobs that are usually not secrets. "
                "Grouped by file; each requires manual classification before "
                "being treated as a credential."
            ),
            "",
            "| File | Findings |",
            "|---|---|",
        ]
        lines += [f"| `{fp}` | {n} |" for fp, n in by_file.most_common(25)]
        if len(by_file) > 25:
            lines.append(f"| … | {len(by_file) - 25} more files in results/secret-scan.json |")

    if allowlisted:
        lines += [
            "",
            "### Allowlisted (verified synthetic fixtures)",
            "",
            "| Severity | Rule | Location | Secret ID |",
            "|---|---|---|---|",
        ]
        lines += [_mask_finding(f) for f in allowlisted]

    lines += [
        "",
        "## Git history findings (masked)",
        "",
        "| Severity | Rule | Location | Secret ID |",
        "|---|---|---|---|",
    ]
    lines += [_mask_finding(f) for f in hist["findings"][:200]] or [
        "| — | — | no findings | — |"
    ]
    if len(hist["findings"]) > 200:
        lines.append(f"| … | truncated | {len(hist['findings']) - 200} more in results/history-scan.json | |")

    lines += ["", "## Repository configuration checks", "",
              "| ID | Check | Status | Details |", "|---|---|---|---|"]
    for c in checks:
        det = "; ".join(c["details"][:5]) or "—"
        if len(c["details"]) > 5:
            det += f" (+{len(c['details']) - 5} more)"
        lines.append(f"| {c['id']} | {c['title']} | **{c['status']}** | {det} |")

    lines += [
        "",
        "## Recommendations",
        "",
        (
            "- Keep `.github/workflows/security-scan.yml` gitleaks job enabled; "
            "it is the authoritative full-history scan (this report's history "
            "pass is a high-signal complement)."
        ),
        (
            "- Any future confirmed live credential requires **authorized "
            "rotation** by the credential owner; this report does not reproduce "
            "values, revoke credentials, or rewrite history."
        ),
        (
            "- Review `tests/secret_scanning/allowlist.yaml` entries whenever the "
            "referenced files change; entries are keyed by file + secret hash."
        ),
        (
            "- Route all real credentials through the secret store / "
            "environment injection — never commit `.env` files or embedded "
            "image credentials."
        ),
    ]
    for c in checks:
        if c["status"] != "pass" and c.get("recommendation"):
            lines.append(f"- **{c['id']}** {c['title']}: {c['recommendation']}")
    if detailed or hist["findings"]:
        lines += [
            (
                "- Any confirmed live credential requires **authorized rotation** "
                "by the credential owner; this report does not reproduce values, "
                "revoke credentials, or rewrite history."
            ),
            (
                "- Historical findings imply the value may persist in git objects; "
                "rotation is required even after file-level removal."
            ),
        ]
    lines += [
        "",
        "## Limitations",
        "",
        (
            "- detect-secrets covers the HEAD working tree only; history coverage "
            "is a high-signal pattern grep, not a full entropy rescan — the CI "
            "gitleaks job is the authoritative history scan."
        ),
        (
            "- Scanner databases/plugins are version-pinned at scan time; novel "
            "secret formats may evade detection."
        ),
        (
            "- Absence of findings does not prove the repository is secret-free; "
            "coverage is limited to committed, non-excluded files at HEAD plus "
            "the pattern set above across reachable revisions."
        ),
        (
            "- Entropy findings (Base64/Hex High Entropy) are heuristic and may "
            "include non-secret material; each requires manual classification."
        ),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    return REPORT_PATH


if __name__ == "__main__":
    print(f"wrote {build()}")
