"""Contract tests for automated dependency management configuration."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / ".github" / "dependabot.yml"


def _config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def _updates() -> list[dict]:
    return _config()["updates"]


def _dirs(ecosystem: str) -> set[str]:
    return {u["directory"] for u in _updates() if u["package-ecosystem"] == ecosystem}


def _iter_keys(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield f"{prefix}.{k}" if prefix else str(k)
            yield from _iter_keys(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _iter_keys(v, f"{prefix}[{i}]")


EXPECTED_PIP_DIRS = {"/", "/backend", "/security", "/ml_engine", "/knowledge_security", "/digital_twin"}
EXPECTED_DOCKER_DIRS = {
    "/backend", "/security", "/knowledge_security", "/ml_engine", "/digital_twin", "/frontend",
}
EXPECTED_DOCKERFILE_DIRS = {d.lstrip("/") for d in EXPECTED_DOCKER_DIRS}


def test_config_parses_and_is_v2():
    cfg = _config()
    assert cfg["version"] == 2
    assert _updates()


def test_all_required_ecosystems_covered():
    ecosystems = {u["package-ecosystem"] for u in _updates()}
    assert {"pip", "npm", "docker", "github-actions"} <= ecosystems


def test_pip_covers_every_manifest_directory():
    assert _dirs("pip") == EXPECTED_PIP_DIRS
    # every requirements*.txt must live under a covered directory
    covered = {d.lstrip("/") or "." for d in EXPECTED_PIP_DIRS}
    manifests = {
        str(p.relative_to(ROOT)).replace("\\", "/")
        for base in covered
        for p in (ROOT / base).glob("requirements*.txt")
    }
    assert manifests, "expected to discover requirements manifests"
    for m in manifests:
        assert any(m.startswith(d.lstrip("/") + "/") or "/" not in m for d in covered)


def test_docker_covers_every_dockerfile_directory():
    assert _dirs("docker") == EXPECTED_DOCKER_DIRS
    dockerfiles = {
        str(p.parent.relative_to(ROOT)).replace("\\", "/")
        for p in ROOT.rglob("Dockerfile*")
        if "node_modules" not in p.parts and ".venv" not in p.parts and ".worktrees" not in p.parts
    }
    assert dockerfiles == EXPECTED_DOCKERFILE_DIRS


def test_npm_and_github_actions_directories():
    assert _dirs("npm") == {"/frontend"}
    assert _dirs("github-actions") == {"/"}
    assert (ROOT / "frontend" / "package.json").exists()


def test_every_entry_has_schedule_labels_cooldown_and_groups():
    for u in _updates():
        assert u["schedule"]["interval"] in {"daily", "weekly", "monthly"}
        assert u.get("labels"), u["directory"]
        assert "dependencies" in u["labels"]
        assert u.get("cooldown", {}).get("default-days", 0) > 0, u["directory"]
        assert u.get("groups") or u.get("ignore"), u["directory"]


def test_ml_engine_ignores_experimental_major_updates():
    ml = next(u for u in _updates() if u["package-ecosystem"] == "pip" and u["directory"] == "/ml_engine")
    ignored = {i["dependency-name"] for i in ml.get("ignore", [])}
    assert {"torch", "transformers", "torch_geometric"} <= ignored
    for rule in ml["ignore"]:
        assert "semver-major" in " ".join(rule.get("update-types", []))


def test_no_automerge_or_autoapprove_keys():
    banned = re.compile(r"auto.?merge|auto.?approve", re.IGNORECASE)
    for key in _iter_keys(_config()):
        assert not banned.search(key), key


def test_update_pr_limits_are_bounded():
    for u in _updates():
        limit = u.get("open-pull-requests-limit", 10)
        assert 1 <= limit <= 10, (u["package-ecosystem"], u["directory"], limit)


def test_report_module_collects_real_inventory():
    pytest.importorskip("tests.dependency_management.report")
    from tests.dependency_management.report import collect

    summary = collect()
    assert summary["python"]["specs"] > 0
    assert summary["npm"]["direct"] > 0
    assert summary["docker"], "expected Docker base images in inventory"
    assert summary["github_actions"]["refs"] > 0
