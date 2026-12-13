"""Repository configuration validity gate.

Verifies that committed configuration actually parses and meets baseline
hygiene: Python requirement manifests are well-formed and bounded, YAML
configuration files parse, and no high-confidence credential patterns are
committed. This is a defensive check on the repository itself — it uses
only synthetic canary patterns and never contacts external services.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

EXCLUDED_DIRS = {
    ".git", "node_modules", ".next", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", "__pycache__", ".venv", "venv", "dist", "build",
    "coverage", ".test-dist", "experiments",
}

YAML_GLOBS = ("*.yml", "*.yaml")

# High-confidence credential patterns. These are detection regexes, not
# secrets; they intentionally cannot match themselves.
SECRET_PATTERNS = {
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY"),
    "github_pat": re.compile(r"ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "slack_token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "openai_style_key": re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    "generic_secret_assignment": re.compile(
        r"(?i)(?:secret|password|passwd|api[_-]?key|token)\s*[:=]\s*['\"][^'\"\s]{16,}['\"]"
    ),
}

# Files allowed to contain pattern-like text (docs describing the scan,
# this test module's own regexes are safe by construction).
SECRET_SCAN_EXEMPT_SUFFIXES = {".png", ".jpg", ".jpeg", ".svg", ".ico", ".woff", ".woff2"}
SECRET_SCAN_EXEMPT_PARTS = {"docs", "tests"}


def _iter_files(suffixes: set[str]) -> list[Path]:
    out = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        parts = path.relative_to(REPO_ROOT).parts
        if any(p in EXCLUDED_DIRS for p in parts):
            continue
        if path.suffix.lower() in suffixes:
            out.append(path)
    return out


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


class TestRequirementManifests:
    """Every requirements*.txt parses as a bounded pip manifest."""

    @pytest.fixture(scope="class")
    def manifests(self) -> list[Path]:
        return sorted(REPO_ROOT.rglob("requirements*.txt"))

    def test_manifests_exist(self, manifests: list[Path]) -> None:
        assert manifests, "no requirements*.txt files found"
        assert any("backend" in str(m) for m in manifests)

    def test_manifest_lines_are_bounded(self, manifests: list[Path]) -> None:
        """No floating 'latest'/unbounded pins in any manifest."""
        offenders = []
        for manifest in manifests:
            for lineno, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if re.search(r"(latest|\*)\s*$", line) or (" @ " in line and "https://" not in line):
                    offenders.append(f"{manifest.relative_to(REPO_ROOT)}:{lineno}: {line}")
        assert not offenders, "unbounded dependency specs found:\n" + "\n".join(offenders)

    def test_manifest_directives_known(self, manifests: list[Path]) -> None:
        """Only pip-recognized line forms appear (requirement specs, -r/-c/-e)."""
        spec_re = re.compile(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*"
            r"(===|==|>=|<=|~=|!=|>|<)?=?[^\s]*$"
        )
        bad = []
        for manifest in manifests:
            for lineno, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
                line = raw.split("#", 1)[0].strip()
                if not line:
                    continue
                if line.startswith(("-r", "-c", "--requirement", "--constraint")):
                    continue
                if not spec_re.match(line):
                    bad.append(f"{manifest.relative_to(REPO_ROOT)}:{lineno}: {line}")
        assert not bad, "unparseable manifest lines:\n" + "\n".join(bad)


class TestYamlValidity:
    """All committed YAML parses (multi-document aware)."""

    def test_yaml_files_parse(self) -> None:
        yaml_files = [
            p for p in _iter_files({".yml", ".yaml"})
            if not any(part in SECRET_SCAN_EXEMPT_PARTS for part in p.relative_to(REPO_ROOT).parts[:-1])
            or "infrastructure" in p.parts or ".github" in p.parts
        ]
        assert yaml_files, "no YAML files found"
        failures = []
        for path in yaml_files:
            text = _read_text(path)
            if text is None:
                continue
            try:
                list(yaml.safe_load_all(text))
            except yaml.YAMLError as exc:
                failures.append(f"{path.relative_to(REPO_ROOT)}: {exc}")
        assert not failures, "YAML parse failures:\n" + "\n".join(failures)


class TestSecretHygiene:
    """No high-confidence credential patterns in committed text files."""

    def test_no_committed_credentials(self) -> None:
        offenders = []
        for path in REPO_ROOT.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            parts = rel.parts
            if any(p in EXCLUDED_DIRS for p in parts):
                continue
            if path.suffix.lower() in SECRET_SCAN_EXEMPT_SUFFIXES:
                continue
            if any(p in SECRET_SCAN_EXEMPT_PARTS for p in parts[:-1]):
                continue
            text = _read_text(path)
            if text is None:
                continue
            for name, pattern in SECRET_PATTERNS.items():
                for match in pattern.finditer(text):
                    # AWS's canonical documentation example key is a
                    # well-known synthetic fixture, not a credential.
                    if match.group(0) == "AKIAIOSFODNN7EXAMPLE":
                        continue
                    offenders.append(f"{rel}: pattern '{name}'")
                    break
        assert not offenders, "possible committed secrets:\n" + "\n".join(offenders)
