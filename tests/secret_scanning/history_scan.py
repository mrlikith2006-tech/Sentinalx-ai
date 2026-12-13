"""High-signal secret pattern scan across full git history.

``git grep`` over every revision for patterns that are unambiguous secret
material (private key blocks, cloud/provider token formats). Findings are
recorded masked — file, line, commit, rule — never the matched content.

This complements (does not replace) the CI gitleaks job, which performs a
deeper entropy+keyword analysis of history. This scan answers: "does any
commit in this repo contain an obvious credential-format string?"
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# Ordered (rule_name, compiled-regex-source) pairs. Kept deliberately
# high-signal to keep history output reviewable.
HISTORY_PATTERNS: list[tuple[str, str]] = [
    ("private-key-block", r"-----BEGIN (?:RSA |EC |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----"),
    ("aws-access-key", r"AKIA[0-9A-Z]{16}"),
    ("github-token", r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}"),
    ("gitlab-token", r"glpat-[A-Za-z0-9\-_]{20,}"),
    ("openai-key", r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}"),
    ("slack-token", r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    ("google-api-key", r"AIza[0-9A-Za-z_\-]{35}"),
    ("npm-token", r"npm_[A-Za-z0-9]{30,}"),
    ("pypi-token", r"pypi-[A-Za-z0-9_\-]{30,}"),
    ("stripe-key", r"[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    ("sendgrid-key", r"SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}"),
    ("twilio-key", r"SK[0-9a-fA-F]{32}"),
    ("age-secret-key", r"AGE-SECRET-KEY-1[0-9A-Z]{50,}"),
    ("hardcoded-password", r"(?i:(?:password|passwd|pwd)\s*[:=]\s*['\"](?!\s*[$<{]|\s*(?:example|placeholder|change|dummy|test|fake|sample|xxx|your|todo|none|null|redacted)[\w\-]*)[^\s'\"]{8,})"),
]


def _git(*args: str) -> subprocess.CompletedProcess:
    git = shutil.which("git") or "git"
    return subprocess.run(
        [git, *args], cwd=REPO_ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=600,
    )


def _rule_for(line: str) -> str:
    for name, pattern in HISTORY_PATTERNS:
        if re.search(pattern, line):
            return name
    return "unknown"


def scan_history() -> dict:
    """Scan all reachable revisions; return masked findings + coverage."""
    revs = _git("rev-list", "--all")
    if revs.returncode != 0:
        raise RuntimeError(f"git rev-list failed: {revs.stderr[-500:]}")
    rev_list = [r for r in revs.stdout.split() if r]
    if not rev_list:
        return {"revisions": 0, "findings": []}

    # git grep across every revision at once. -I skips binary files.
    pattern = "|".join(f"(?:{p})" for _, p in HISTORY_PATTERNS)
    proc = _git("grep", "-I", "-n", "-E", pattern, *rev_list)
    # exit 1 = no matches (not an error)
    findings = []
    seen: set[tuple[str, str, int]] = set()
    if proc.returncode in (0, 1):
        for raw in proc.stdout.splitlines():
            # format: <rev>:<path>:<lineno>:<content>
            m = re.match(r"^([0-9a-f]{7,40}):(.+?):(\d+):(.*)$", raw)
            if not m:
                continue
            rev, path, lineno, _content = m.groups()
            key = (path, int(lineno), _rule_for(_content))
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                {
                    "source": "git-history",
                    "commit": rev,
                    "file": path,
                    "line": int(lineno),
                    "rule": _rule_for(_content),
                    "severity": "high",
                    "value": "***",
                }
            )
    findings.sort(key=lambda f: (f["file"], f["line"]))
    return {"revisions": len(rev_list), "findings": findings}


def write_results(data: dict) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / "history-scan.json"
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return out
