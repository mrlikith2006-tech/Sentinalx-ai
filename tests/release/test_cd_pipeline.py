"""Contract tests for the controlled release pipeline (cd.yml)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CD = yaml.safe_load((ROOT / ".github/workflows/cd.yml").read_text(encoding="utf-8"))
JOBS = CD["jobs"]


def test_manual_dispatch_is_primary_trigger():
    on = CD["on"] if "on" in CD else CD[True]  # YAML 1.1 'on' quirk
    assert "workflow_dispatch" in on
    inputs = on["workflow_dispatch"]["inputs"]
    assert "version" in inputs and "environment" in inputs
    env = inputs["environment"]
    assert set(env["options"]) == {
        "development", "testing", "staging", "production-reference",
    }


def test_tag_push_is_release_candidate_only():
    on = CD["on"] if "on" in CD else CD[True]
    assert "push" in on and "tags" in on["push"]


def test_no_production_auto_deploy_or_publish():
    # banned commands may appear inside generated documentation (e.g. the
    # PUBLICATION_PLAN heredoc) but must never appear in an executed step
    banned = ("docker push", "gh release create", "kubectl apply",
              "kubectl set image", "helm upgrade", "softprops/action-gh-release")
    for job in JOBS.values():
        for step in job.get("steps", []):
            run = step.get("run", "") or ""
            for cmd in banned:
                assert cmd not in run, (job, cmd)


def test_permissions_are_minimal():
    perms = CD.get("permissions", {})
    assert perms.get("contents") == "read"
    # no publish-capable scopes granted by default
    assert "packages" not in perms
    assert "id-token" not in perms


def test_release_pipeline_stage_coverage():
    ids = set(JOBS)
    required = {
        "release-initiation", "preflight-quality-gates", "security-evidence",
        "build-images", "sbom", "changelog-validation",
        "deploy-config-validation", "release-package", "release-approval",
        "release-status",
    }
    assert required <= ids, required - ids


def test_approval_job_is_environment_gated():
    job = JOBS["release-approval"]
    assert "environment" in job
    assert "publish" in (ROOT / ".github/workflows/cd.yml").read_text()


def test_all_jobs_have_timeouts():
    for name, job in JOBS.items():
        assert "timeout-minutes" in job, name


def test_image_matrix_covers_all_dockerfiles():
    job = JOBS["build-images"]
    services = set(job["strategy"]["matrix"]["service"])
    expected = {"backend", "security", "ml_engine",
                "knowledge_security", "digital_twin", "frontend"}
    assert services == expected
