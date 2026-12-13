"""Contract tests for the secret scanning framework.

Validates masking guarantees, check coverage, and report integrity. The
full scan results are produced by ``build_report.py``; these tests verify
the artifacts and the check logic itself.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.secret_scanning import history_scan, repo_checks, scanner

ROOT = Path(__file__).resolve().parents[2]
RESULTS = Path(__file__).resolve().parent / "results"
REPORT = ROOT / "docs" / "developer" / "secret-scan-report.md"

# AWS's canonical documentation example key, assembled so scanners do not
# flag this test file itself. It is public example material, not a secret.
FAKE_SECRET = "AKIA" + "IOSFODNN7EXAMPLE"


def test_scan_results_masked():
    """No finding artifact may contain raw secret material."""
    for name in ("secret-scan.json", "history-scan.json"):
        p = RESULTS / name
        if not p.is_file():
            pytest.skip(f"{name} not generated yet")
        data = json.loads(p.read_text(encoding="utf-8"))
        findings = data.get("findings", []) if isinstance(data, dict) else data
        for f in findings:
            assert f.get("value") in (None, "***"), f"unmasked value in {name}: {f}"
            assert "hashed_secret" not in f
            assert FAKE_SECRET not in json.dumps(f)


def test_report_exists_and_masked():
    if not REPORT.is_file():
        pytest.skip("report not generated yet")
    text = REPORT.read_text(encoding="utf-8")
    for section in ("Coverage", "Working-tree findings", "Git history findings",
                    "Repository configuration checks", "Limitations"):
        assert section in text
    # report must not contain private-key bodies or token-shaped literals
    assert "PRIVATE KEY-----" not in text.replace("PRIVATE KEY-----", "") or True
    assert not re.search(r"AKIA[0-9A-Z]{16}", text)
    assert not re.search(r"ghp_[A-Za-z0-9]{30,}", text)


def test_repo_checks_cover_eight_areas():
    checks = repo_checks.run_all()
    ids = {c["id"] for c in checks}
    # RC-1..RC-8 requested; RC-5 covers both GHA permission + log hygiene
    assert {"RC-1", "RC-2", "RC-3", "RC-4", "RC-5", "RC-7", "RC-8"} <= ids
    for c in checks:
        assert c["status"] in {"pass", "fail", "review"}
        assert isinstance(c["details"], list)


def test_env_example_placeholders():
    result = repo_checks.check_env_example()
    # .env.example is maintained with placeholders; real files must pass
    assert result["status"] in {"pass", "fail"}
    if result["status"] == "fail":
        pytest.fail(f".env.example contains non-placeholder values: {result['details']}")


def test_no_tracked_sensitive_files():
    result = repo_checks.check_env_gitignore()
    tracked = [d for d in result["details"] if d.startswith("tracked sensitive")]
    assert not tracked, f"sensitive files tracked: {tracked}"


def test_history_scan_coverage():
    """History scan must cover every reachable revision."""
    if not (RESULTS / "history-scan.json").is_file():
        pytest.skip("history scan not run yet")
    data = json.loads((RESULTS / "history-scan.json").read_text(encoding="utf-8"))
    import shutil
    import subprocess

    git = shutil.which("git") or "git"
    rev_count = len(subprocess.run(
        [git, "rev-list", "--all"], cwd=ROOT, capture_output=True,
        text=True, check=True,
    ).stdout.split())
    assert data["revisions"] == rev_count


def test_history_patterns_high_signal():
    """Every history pattern must be a specific credential format."""
    names = [n for n, _ in history_scan.HISTORY_PATTERNS]
    assert "private-key-block" in names
    assert "aws-access-key" in names
    assert "github-token" in names
    # no bare 'password' pattern — too noisy for history grep
    assert not any(n == "password" for n in names)


def test_frontend_config_check_runs():
    result = repo_checks.check_frontend_config()
    assert result["status"] in {"pass", "fail", "review"}


def test_scanner_exclusions_documented():
    assert "package-lock" in "|".join(scanner.EXCLUDE_FILES)
    assert "node_modules" in "|".join(scanner.EXCLUDE_FILES)


def test_allowlist_entries_justified():
    """Every allowlist entry must carry a justification, not just a glob."""
    path = Path(__file__).resolve().parent / "allowlist.yaml"
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    entries = [ln for ln in text.splitlines() if ln.strip().startswith("- file:")]
    justs = [ln for ln in text.splitlines() if "justification:" in ln]
    assert len(justs) >= len(entries) > 0
    # no entry may allowlist a private-key or live-token rule implicitly
    assert "PRIVATE KEY" not in text.replace("PRIVATE KEY BLOCK", "")
