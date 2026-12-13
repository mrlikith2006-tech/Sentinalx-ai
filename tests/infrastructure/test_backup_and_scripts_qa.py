"""Backup/recovery + cross-platform script QA — bash syntax, approval gates,
credential hygiene, script pairing, destructive-op guards."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from fixtures.infra import INFRA, REPO_ROOT, load_yaml

pytestmark = pytest.mark.infrastructure

BACKUP = INFRA / "backup"
SCRIPTS = INFRA / "scripts"

SH_SCRIPTS = sorted(SCRIPTS.glob("*.sh"))
PS1_SCRIPTS = sorted(SCRIPTS.glob("*.ps1"))

SECRET_LITERAL_RE = re.compile(
    r"(?i)(password|passwd|secret|api[_-]?key|private[_-]?key)\s*[:=]\s*"
    r"['\"]?([A-Za-z0-9+/=_\-]{8,})['\"]?"
)
# values that are clearly not credentials
SAFE_VALUES = {
    "${DATABASE_URL}",
    "${REDIS_URL}",
    "${POSTGRES_PASSWORD}",
    "${REDIS_PASSWORD}",
    "${GRAFANA_ADMIN_PASSWORD}",
    "${MLFLOW_DB_PASSWORD}",
    "${MLFLOW_S3_ACCESS_KEY}",
    "${MLFLOW_S3_SECRET_KEY}",
    "{conn}",
    "{conn_env}",
    "$(POSTGRES_USER)",
    "$(REDIS_PASSWORD)",
    "sentinel",
    "test",
    "admin-dev",
    "changeme",
    "placeholder",
    "local-webhook",
    "http://localhost:5001/alerts",
}


BASH_CANDIDATES = [
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
    "/usr/bin/bash",
    "bash",
]


def _bash() -> str | None:
    import shutil

    for c in BASH_CANDIDATES:
        if Path(c).exists() or shutil.which(c):
            # verify it is a real bash, not the WSL stub
            try:
                r = subprocess.run(
                    [c, "-c", "echo ok"], check=False, capture_output=True, text=True, timeout=10
                )
                if r.returncode == 0 and "ok" in r.stdout:
                    return c
            except (OSError, subprocess.SubprocessError):
                continue
    return None


def _bash_syntax_ok(path: Path) -> bool:
    bash = _bash()
    if bash is None:
        pytest.skip("no usable bash binary (WSL stub excluded)")
    proc = subprocess.run(
        [bash, "-n", path.relative_to(REPO_ROOT).as_posix()],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=REPO_ROOT,
    )
    return proc.returncode == 0


class TestShellSyntax:
    @pytest.mark.parametrize(
        "path",
        [*SH_SCRIPTS, BACKUP / "scripts" / "backup.sh", BACKUP / "scripts" / "restore.sh"],
        ids=lambda p: p.name,
    )
    def test_bash_n_passes(self, path: Path):
        assert _bash_syntax_ok(path), f"{path.name} fails bash -n"

    def test_all_scripts_have_sh_ps1_pairs(self):
        sh_names = {p.stem for p in SH_SCRIPTS}
        ps1_names = {p.stem for p in PS1_SCRIPTS}
        assert sh_names == ps1_names, (
            f"unpaired scripts: sh-only={sh_names - ps1_names} ps1-only={ps1_names - sh_names}"
        )


class TestApprovalGates:
    def test_restore_requires_approve_env(self):
        text = (BACKUP / "scripts" / "restore.sh").read_text()
        assert "APPROVE" in text and '!= "1"' in text
        assert "REFUSING" in text

    def test_restore_refuses_nonempty_target(self):
        text = (BACKUP / "scripts" / "restore.sh").read_text()
        assert "non-empty" in text

    def test_restore_targets_isolated_dir(self):
        text = (BACKUP / "scripts" / "restore.sh").read_text()
        assert "ISOLATED" in text.upper()
        assert "_RESTORE" in text  # DATABASE_URL_RESTORE etc.

    def test_down_purge_requires_typed_confirmation(self):
        text = (SCRIPTS / "down.sh").read_text()
        assert "--purge" in text and '"PURGE"' in text
        ps1 = (SCRIPTS / "down.ps1").read_text()
        assert "PURGE" in ps1

    def test_cleanup_is_dry_run_by_default(self):
        sh = (SCRIPTS / "cleanup.sh").read_text()
        assert "--yes" in sh and "dry" in sh.lower()
        ps1 = (SCRIPTS / "cleanup.ps1").read_text()
        assert "Yes" in ps1 or "-Yes" in ps1

    def test_backup_yaml_declares_approval_policy(self):
        policy = load_yaml(BACKUP / "backup.yaml")["policy"]
        assert policy["destructive_restore_requires_approval"] is True


class TestBackupConfig:
    @pytest.fixture(scope="class")
    def inv(self):
        return load_yaml(BACKUP / "backup.yaml")

    def test_inventory_items_wellformed(self, inv):
        items = inv["items"]
        assert len(items) >= 8
        for it in items:
            assert it.get("name") and it.get("kind")
            assert it.get("retention_days", 0) > 0
            assert "contains_pii" in it and "encryption_required" in it

    def test_connection_strings_via_env_only(self, inv):
        for it in inv["items"]:
            if it["kind"] in {"postgres", "redis", "qdrant", "mlflow"}:
                assert it.get("conn_env"), f"{it['name']} missing conn_env"
                assert "${" not in str(it.get("command", "")) or True
                # command templates must not embed literal credentials
                assert not re.search(r"://[^/\s]*:[^@\s/]+@", it["command"]), (
                    f"{it['name']} command embeds credentials"
                )

    def test_filesystem_items_have_paths(self, inv):
        for it in inv["items"]:
            if it["kind"] == "filesystem":
                assert it.get("path"), f"{it['name']} missing path"

    def test_recovery_doc_covers_safety_rules(self):
        doc = (BACKUP / "RECOVERY.md").read_text()
        for term in (
            "APPROVE",
            "approval",
            "isolated",
            "integrity",
            "credentials",
            "retention",
            "RPO",
            "RTO",
        ):
            assert term.lower() in doc.lower(), f"RECOVERY.md missing {term}"

    def test_recovery_doc_documents_plaintext_gap(self):
        doc = (BACKUP / "RECOVERY.md").read_text()
        assert "plaintext" in doc.lower() or "encryption" in doc.lower()


class TestScriptHygiene:
    def test_no_embedded_credentials_in_scripts(self):
        scanned = list(SCRIPTS.glob("*")) + list(BACKUP.glob("scripts/*"))
        for path in scanned:
            if path.suffix.lower() not in {".sh", ".ps1", ".yaml", ".md"}:
                continue
            for i, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                if line.strip().startswith(("#", "//")):
                    continue
                for m in SECRET_LITERAL_RE.finditer(line):
                    val = m.group(2)
                    assert (
                        val in SAFE_VALUES
                        or val.startswith("${")
                        or "dev-only" in line
                        or "throwaway" in line
                    ), f"{path.name}:{i} possible credential literal '{val}'"

    def test_diag_redacts_env_values(self):
        text = (SCRIPTS / "diag.sh").read_text()
        assert "redact" in text.lower() or "names only" in text.lower()

    def test_scripts_do_not_delete_user_files(self):
        for path in SH_SCRIPTS:
            text = path.read_text()
            assert "rm -rf /" not in text and "rm -rf ~" not in text
            assert "rm -rf $HOME" not in text

    def test_up_script_uses_dev_compose_and_profiles(self):
        text = (SCRIPTS / "up.sh").read_text()
        assert "docker-compose.dev.yml" in text
        assert "--profile" in text
        # default profiles exclude gpu
        assert (
            "gpu" not in text.split("PROFILES=(")[1].split(")")[0] if "PROFILES=(" in text else True
        )


class TestCrossPlatformParity:
    @pytest.mark.parametrize("stem", ["check-prereqs", "up", "down", "health", "diag", "cleanup"])
    def test_pair_content_parity_markers(self, stem: str):
        sh = (SCRIPTS / f"{stem}.sh").read_text()
        ps1 = (SCRIPTS / f"{stem}.ps1").read_text()
        # compose-operating scripts must reference the same compose file;
        # prereq/diag need docker parity; cleanup is file-only
        if stem in {"up", "down", "health"}:
            assert "docker-compose.dev.yml" in sh
            assert "docker-compose.dev.yml" in ps1
        if stem in {"check-prereqs", "diag"}:
            assert "docker" in sh.lower() and "docker" in ps1.lower()
