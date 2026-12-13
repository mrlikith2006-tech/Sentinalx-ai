"""Phase 5 infrastructure release-blocking invariants.

Each test pins a deployment-safety property verified statically against the
real configuration files under infrastructure/ and the service Dockerfiles.
Failures indicate infrastructure misconfiguration — report to Cline.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = [pytest.mark.security_regression, pytest.mark.infrastructure]

REPO_ROOT = Path(__file__).resolve().parents[2]
INFRA = REPO_ROOT / "infrastructure"

COMPOSE_PATHS = [
    INFRA / "docker" / "docker-compose.dev.yml",
    INFRA / "docker" / "docker-compose.test.yml",
    INFRA / "docker" / "docker-compose.prod.yml",
    INFRA / "mlflow" / "docker-compose.mlflow.yml",
]
K8S_DIR = INFRA / "kubernetes"
NGINX = (INFRA / "nginx" / "nginx.conf").read_text(encoding="utf-8")
NGINX_ACTIVE = "\n".join(line for line in NGINX.splitlines() if not line.strip().startswith("#"))
DATA_SERVICES = {"postgres", "redis", "qdrant", "mlflow"}


def _composes():
    for p in COMPOSE_PATHS:
        yield p, yaml.safe_load(p.read_text(encoding="utf-8"))


def _k8s_docs():
    for path in K8S_DIR.rglob("*.yaml"):
        for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if doc:
                yield path, doc


class TestInternalExposure:
    def test_inv1_data_services_never_host_published(self):
        """INV-INFRA-1: internal databases have no published ports."""
        for path, doc in _composes():
            for name in DATA_SERVICES:
                svc = (doc.get("services") or {}).get(name)
                if svc:
                    assert not svc.get("ports"), f"{path.name}:{name} publishes ports"

    def test_inv2_nginx_routes_only_approved_upstreams(self):
        """INV-INFRA-2: proxy passes only to frontend/backend/twin."""
        allowed = ("frontend_app", "backend_api", "twin_api")
        for m in re.finditer(r"proxy_pass\s+(\S+)", NGINX_ACTIVE):
            assert any(u in m.group(1) for u in allowed), (
                f"nginx proxies to unapproved upstream {m.group(1)}"
            )

    def test_inv3_k8s_services_clusterip_only(self):
        """INV-INFRA-3: no NodePort/LoadBalancer services."""
        for _path, doc in _k8s_docs():
            if doc.get("kind") == "Service":
                assert doc["spec"].get("type", "ClusterIP") == "ClusterIP"


class TestPrivilegeAndSecrets:
    def test_inv4_no_privileged_anywhere(self):
        """INV-INFRA-4: no privileged containers in compose or k8s."""
        for path, doc in _composes():
            for name, svc in (doc.get("services") or {}).items():
                assert not svc.get("privileged"), f"{path.name}:{name}"
        for _path, doc in _k8s_docs():
            spec = ((doc.get("spec") or {}).get("template") or {}).get("spec") or {}
            for c in spec.get("containers") or []:
                assert not (c.get("securityContext") or {}).get("privileged")

    def test_inv5_non_root_execution(self):
        """INV-INFRA-5: every non-empty Dockerfile sets a non-root USER
        and every k8s workload pod runsAsNonRoot."""
        dockerfiles = [
            REPO_ROOT / s
            for s in (
                "backend/Dockerfile",
                "security/Dockerfile",
                "ml_engine/Dockerfile",
                "knowledge_security/Dockerfile",
                "digital_twin/Dockerfile",
                "frontend/Dockerfile",
            )
        ]
        for df in dockerfiles:
            text = df.read_text(encoding="utf-8")
            if not text.strip():
                continue  # documented owner stubs
            users = re.findall(r"^\s*USER\s+(\S+)", text, re.MULTILINE)
            assert users and all(u not in {"0", "root", "0:0"} for u in users), f"{df} root user"
        for path, doc in _k8s_docs():
            if doc.get("kind") in {"Deployment", "StatefulSet"}:
                pod_sc = (((doc.get("spec") or {}).get("template") or {}).get("spec") or {}).get(
                    "securityContext"
                ) or {}
                assert pod_sc.get("runAsNonRoot") is True, f"{path.name}:{doc['metadata']['name']}"

    def test_inv6_no_secret_literals_in_prod_or_k8s(self):
        """INV-INFRA-6: prod compose and k8s manifests use ${VAR}/secretKeyRef
        only — no literal credential values."""
        prod = (INFRA / "docker" / "docker-compose.prod.yml").read_text()
        for m in re.finditer(
            r"(?i)(password|secret|api_key)\s*[:=]\s*"
            r"['\"]?([A-Za-z0-9+/=_\-]{8,})",
            prod,
        ):
            val = m.group(2)
            assert val.startswith("${") or val == "${REDIS_PASSWORD}", (
                f"prod literal secret-like value: {val}"
            )
        for _path, doc in _k8s_docs():
            if doc.get("kind") == "ConfigMap":
                for key in doc.get("data") or {}:
                    assert not re.search(r"(?i)password|secret|token", key)


class TestMonitoringAndRecovery:
    def test_inv7_monitoring_labels_bounded(self):
        """INV-INFRA-7: no high-cardinality/PII label names in rules."""
        banned = re.compile(
            r"request_id|trace_id|prompt|user_id|email|token|password|"
            r"secret|organization_id|session_id",
            re.IGNORECASE,
        )
        for fname in ("alerts.yml", "recording_rules.yml"):
            raw = (INFRA / "monitoring" / "prometheus" / fname).read_text()
            text = "\n".join(line for line in raw.splitlines() if not line.strip().startswith("#"))
            for m in banned.finditer(text):
                pytest.fail(f"{fname} contains sensitive label '{m.group(0)}'")

    def test_inv8_destructive_ops_require_approval(self):
        """INV-INFRA-8: restore/purge/cleanup all gate on human approval."""
        restore = (INFRA / "backup" / "scripts" / "restore.sh").read_text()
        assert "APPROVE" in restore and "REFUSING" in restore
        down_sh = (INFRA / "scripts" / "down.sh").read_text()
        assert "PURGE" in down_sh
        import yaml as _y

        policy = _y.safe_load((INFRA / "backup" / "backup.yaml").read_text())["policy"]
        assert policy["destructive_restore_requires_approval"] is True

    def test_inv9_optional_configs_profile_gated(self):
        """INV-INFRA-9: GPU, monitoring, stub-owner services are opt-in."""
        dev = yaml.safe_load((INFRA / "docker" / "docker-compose.dev.yml").read_text())
        for name in (
            "ml_engine_gpu",
            "security",
            "knowledge_security",
            "frontend",
            "prometheus",
            "grafana",
            "mlflow",
        ):
            svc = dev["services"].get(name)
            if svc:
                assert svc.get("profiles"), f"dev:{name} not profile-gated"
