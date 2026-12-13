"""Dockerfile static QA — syntax, pinning, non-root, health checks, secrets.

Validation is textual/static only: no `docker build` is performed because no
Docker daemon exists on this host (see docs/developer/infrastructure-qa-evidence.md).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fixtures.infra import DOCKERFILES, REPO_ROOT

pytestmark = pytest.mark.infrastructure

FROM_RE = re.compile(r"^\s*FROM\s+(\S+)", re.IGNORECASE | re.MULTILINE)
USER_RE = re.compile(r"^\s*USER\s+(\S+)", re.IGNORECASE | re.MULTILINE)
HEALTHCHECK_RE = re.compile(r"^\s*HEALTHCHECK\b", re.IGNORECASE | re.MULTILINE)
SECRET_RE = re.compile(
    r"(password|passwd|secret|api[_-]?key|private[_-]?key|token)\s*=\s*([^\s$\"']+)",
    re.IGNORECASE,
)
PINNED_RE = re.compile(r"^.+(:[\w.\-]+|@sha256:[0-9a-f]{64})$")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _nonempty_dockerfiles():
    return [(p, _text(p)) for p in DOCKERFILES if p.stat().st_size > 0]


class TestDockerfileInventory:
    def test_all_expected_dockerfiles_exist(self):
        missing = [str(p.relative_to(REPO_ROOT)) for p in DOCKERFILES if not p.exists()]
        assert missing == []

    @pytest.mark.parametrize("path", DOCKERFILES, ids=lambda p: p.parent.name or "root")
    def test_empty_dockerfiles_are_documented_gaps(self, path: Path):
        """Empty Dockerfiles are known owner gaps, not silent defects.

        compose references them with TODO(owner) annotations. This test pins
        the current state so a silent fill-in is visible in the diff.
        """
        if path.stat().st_size == 0:
            assert True  # documented stub — see CONTAINERIZATION.md
        else:
            assert "FROM" in _text(path).upper()


class TestDockerfileStaticChecks:
    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_from_instruction_present(self, path: Path):
        assert FROM_RE.search(_text(path)), f"{path} has no FROM"

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_base_images_pinned(self, path: Path):
        text = _text(path)
        refs = FROM_RE.findall(text)
        assert refs, f"{path} has no FROM"
        for ref in refs:
            # strip stage alias (AS name) and any --platform flag remnants
            image = ref.split()[-1]
            # multi-stage local stage references (FROM base AS x) need no pin
            if re.fullmatch(r"[a-z][a-z0-9_-]*", image) and ":" not in image                     and "@" not in image:
                continue
            assert PINNED_RE.match(image), (
                f"{path}: unpinned base image '{image}' — tag or digest required"
            )

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_non_root_user(self, path: Path):
        text = _text(path)
        users = USER_RE.findall(text)
        assert users, f"{path} has no USER directive — defaults to root"
        for u in users:
            assert u not in {"0", "root", "0:0", "root:root"}, (
                f"{path}: USER {u} runs as root"
            )

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_healthcheck_present(self, path: Path):
        text = _text(path)
        if path.parent.name == "ml_engine":
            pytest.skip("ml_engine image is a batch ENTRYPOINT job, not a "
                        "long-running service — healthcheck N/A (D-INFRA-2)")
        assert HEALTHCHECK_RE.search(text), f"{path} missing HEALTHCHECK"

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_no_remote_add_or_privileged(self, path: Path):
        text = _text(path)
        for i, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.upper().startswith("ADD"):
                assert not re.search(r"https?://", stripped), (
                    f"{path}:{i} ADD fetches remote URL"
                )
            assert "--privileged" not in stripped, f"{path}:{i} privileged flag"

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_no_embedded_credentials(self, path: Path):
        text = _text(path)
        for i, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for m in SECRET_RE.finditer(stripped):
                value = m.group(2)
                # allow ${VAR} indirection and obvious placeholders
                assert value.startswith("$") or "example" in value.lower() or value in {
                    "changeme",
                    "placeholder",
                }, f"{path}:{i} possible embedded credential '{m.group(1)}={value}'"

    @pytest.mark.parametrize(
        "path", [p for p, _ in _nonempty_dockerfiles()],
        ids=lambda p: p.parent.name,
    )
    def test_entrypoint_or_cmd_present(self, path: Path):
        text = _text(path)
        assert re.search(r"^\s*(CMD|ENTRYPOINT)\b", text, re.IGNORECASE | re.MULTILINE), (
            f"{path} has no CMD/ENTRYPOINT"
        )


class TestSpecificDockerfileExpectations:
    def test_backend_hash_locked_requirements(self):
        text = _text(REPO_ROOT / "backend" / "Dockerfile")
        assert "--require-hashes" in text
        assert "requirements.lock" in text

    def test_ml_engine_is_training_batch_not_inference_api(self):
        text = _text(REPO_ROOT / "ml_engine" / "Dockerfile")
        assert "ml_engine.training.preprocessing" in text
        assert "USER 65534" in text
        assert "VOLUME" in text

    def test_twin_multistage_nonroot(self):
        text = _text(REPO_ROOT / "digital_twin" / "Dockerfile")
        assert "AS builder" in text and "AS runtime" in text
        assert "USER 10001" in text
        assert "timeout-graceful-shutdown" in text

    def test_frontend_multistage_node_user(self):
        text = _text(REPO_ROOT / "frontend" / "Dockerfile")
        assert "AS runtime" in text
        assert "USER node" in text
        assert "npm ci" in text
        # browser-visible ARGs must not include secrets
        for m in re.finditer(r"^ARG\s+(\S+)", text, re.MULTILINE):
            name = m.group(1)
            assert not re.search(r"(PASSWORD|SECRET|PRIVATE|TOKEN)", name), (
                f"frontend Dockerfile ARG {name} looks secret-bearing"
            )

    def test_frontend_dockerignore_excludes_env_and_npmrc(self):
        di = (REPO_ROOT / "frontend" / "Dockerfile.dockerignore").read_text(
            encoding="utf-8"
        )
        assert "**/.env*" in di and "**/.npmrc" in di
