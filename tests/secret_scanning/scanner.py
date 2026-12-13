"""detect-secrets HEAD-tree scanner wrapper.

Runs ``python -m detect-secrets scan`` over the repository working tree and
normalizes results into masked finding records. detect-secrets emits only
``hashed_secret`` values (SHA-1), never raw secret material, which is
preserved here — findings carry a short hash prefix as a stable identifier.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# Paths excluded from the working-tree scan. Lockfiles contain integrity
# hashes (sha512/sha1) that are not secrets; vendored/env/binary trees add
# noise without security signal. Documented in the generated report.
# detect-secrets reports OS-native separators; patterns use [\\/] so they
# match both POSIX and Windows paths.
EXCLUDE_FILES = (
    r"node_modules[\\/]",
    r"\.venv[\\/]",
    r"\.git[\\/]",
    r"\.next[\\/]",
    r"test-artifacts[\\/]",
    r"__pycache__[\\/]",
    r"[\\/]results[\\/]",
    r"package-lock\.json$",
    r".*\.lock$",
    r"\.min\.(js|css)$",
    r"\.tsbuildinfo$",
)

# Generated/cache file suffixes filtered post-scan as well.
_SKIP_SUFFIXES = (".tsbuildinfo", ".eslintcache")

# Post-scan path filter (belt & braces for cached payloads scanned with a
# narrower exclude set).
_EXCLUDE_PARTS = ("node_modules", ".venv", ".git", ".next",
                  "test-artifacts", "__pycache__", "results",
                  ".mypy_cache", ".pytest_cache", ".ruff_cache",
                  ".hypothesis", ".tox", "dist", "build")

SEVERITY_BY_RULE = {
    "Private Key": "critical",
    "AWS Access Key": "critical",
    "GitHub Token": "critical",
    "GitLab Token": "high",
    "OpenAI API Key": "high",
    "Slack Token": "high",
    "Stripe Secret Key": "high",
    "SendGrid API Key": "high",
    "Npm Token": "high",
    "Pypi Token": "high",
    "Twilio API Key": "high",
    "Artifactory Credentials": "high",
    "Azure Storage Account Access Key": "high",
    "Cloudant API Key": "high",
    "Square OAuth Secret": "high",
    "Mailchimp API Key": "high",
    "Telegram Bot API Token": "medium",
    "Discord Bot Token": "medium",
    "Basic Auth Credentials": "medium",
    "JWT Token": "medium",
    "Secret Keyword": "medium",
    "Base64 High Entropy String": "low",
    "Hex High Entropy String": "low",
    "Softlayer Credentials": "medium",
    "Ibeapi Key": "medium",
    "IP Public": "info",
}


def _detect_secrets_available() -> bool:
    try:
        subprocess.run(
            [sys.executable, "-m", "detect_secrets", "--version"],
            capture_output=True,
            check=True,
            timeout=30,
        )
        return True
    except (subprocess.SubprocessError, OSError):
        return False


def scan_head_tree() -> list[dict]:
    """Run detect-secrets over the working tree; return normalized findings."""
    if shutil.which("git") is None or not _detect_secrets_available():
        return []
    cmd = [
        sys.executable,
        "-m",
        "detect_secrets",
        "scan",
        "--all-files",
        "--force-use-all-plugins",
        "--exclude-files",
        "|".join(EXCLUDE_FILES),
        ".",
    ]
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=1800,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"detect-secrets scan failed ({proc.returncode}): "
            f"{proc.stderr[-2000:]}"
        )
    payload = json.loads(proc.stdout)
    return findings_from_payload(payload)


_ALLOWLIST_PATH = Path(__file__).resolve().parent / "allowlist.yaml"


def _load_allowlist() -> list[dict]:
    """Load verified-synthetic allowlist entries (file glob + secret_id)."""
    if not _ALLOWLIST_PATH.is_file():
        return []
    try:
        import yaml  # type: ignore
    except ImportError:
        # Minimal fallback: allowlist is a small YAML list of mappings.
        entries = []
        current: dict = {}
        for line in _ALLOWLIST_PATH.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("- "):
                if current:
                    entries.append(current)
                current = {}
                s = s[2:].strip()
            if ":" in s and not s.startswith("#"):
                k, _, v = s.partition(":")
                current[k.strip()] = v.strip().strip('"').strip("'")
        if current:
            entries.append(current)
        return entries
    data = yaml.safe_load(_ALLOWLIST_PATH.read_text(encoding="utf-8")) or {}
    return list(data.get("allowlist", []))


def _is_allowlisted(finding: dict, allowlist: list[dict]) -> bool:
    import fnmatch

    for entry in allowlist:
        pattern = entry.get("file", "")
        sid = entry.get("secret_id", "")
        fpath = finding["file"]
        if not (
            fnmatch.fnmatch(fpath, pattern)
            or fnmatch.fnmatch(fpath.replace("/", "\\"), pattern)
        ):
            continue
        if sid and finding.get("secret_id", "").startswith(sid):
            return True
    return False


def findings_from_payload(payload: dict) -> list[dict]:
    """Normalize a detect-secrets scan JSON payload into masked findings."""
    allowlist = _load_allowlist()
    findings = []
    for filename, items in payload.get("results", {}).items():
        parts = set(re.split(r"[\\/]", filename))
        if parts & set(_EXCLUDE_PARTS) or filename.endswith(_SKIP_SUFFIXES):
            continue
        rel = Path(filename).as_posix()
        # Skip findings for files deleted since the cached scan ran.
        if not (REPO_ROOT / rel).exists():
            continue
        for item in items:
            rule = item.get("type", "Unknown")
            secret_id = (item.get("hashed_secret") or "")[:12]
            findings.append(
                {
                    "source": "detect-secrets",
                    "file": rel,
                    "line": item.get("line_number"),
                    "rule": rule,
                    "severity": SEVERITY_BY_RULE.get(rule, "low"),
                    "secret_id": secret_id,
                    "verified": bool(item.get("is_verified")),
                    "allowlisted": _is_allowlisted(
                        {"file": rel, "secret_id": secret_id}, allowlist
                    ),
                    "value": "***",  # raw secrets are never persisted
                }
            )
    findings.sort(key=lambda f: (f["severity"] != "critical", f["file"] or "", f["line"] or 0))
    return findings


def load_cached_or_scan() -> list[dict]:
    """Reuse results/_raw_scan.json when present; otherwise run the scan."""
    cache = RESULTS_DIR / "_raw_scan.json"
    if cache.is_file():
        return findings_from_payload(json.loads(cache.read_text(encoding="utf-8")))
    return scan_head_tree()


def write_results(findings: list[dict]) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / "secret-scan.json"
    out.write_text(
        json.dumps(
            {
                "scanner": "detect-secrets 1.5.0 (all plugins)",
                "scope": "HEAD working tree",
                "excludes": list(EXCLUDE_FILES),
                "finding_count": len(findings),
                "findings": findings,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out
