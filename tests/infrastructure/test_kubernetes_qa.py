"""Kubernetes manifest static QA — resource limits, pod security, network
policies, secret handling, service exposure. No cluster/kubectl available."""
from __future__ import annotations

import re

import pytest
from fixtures.infra import INFRA, load_all_yaml

pytestmark = pytest.mark.infrastructure

K8S_DIR = INFRA / "kubernetes"
MANIFESTS = sorted(K8S_DIR.rglob("*.yaml")) + sorted(K8S_DIR.rglob("*.yml"))

SECRET_NAME_RE = re.compile(r"password|secret|token|api[_-]?key", re.IGNORECASE)


def _docs():
    for path in MANIFESTS:
        for doc in load_all_yaml(path):
            yield path, doc


def _containers(doc: dict):
    spec = ((doc.get("spec") or {}).get("template") or {}).get("spec") or {}
    yield from spec.get("containers") or []


class TestManifestParse:
    def test_manifests_exist(self):
        assert len(MANIFESTS) >= 6

    def test_all_docs_have_api_version_kind(self):
        for path, doc in _docs():
            assert doc.get("apiVersion") and doc.get("kind"), (
                f"{path.name}: doc missing apiVersion/kind"
            )


class TestPodSecurity:
    @pytest.mark.parametrize(
        "kind", ["Deployment", "StatefulSet"]
    )
    def test_workload_security_context(self, kind: str):
        found = False
        for path, doc in _docs():
            if doc.get("kind") != kind:
                continue
            found = True
            pod_sc = (((doc.get("spec") or {}).get("template") or {})
                      .get("spec") or {}).get("securityContext") or {}
            assert pod_sc.get("runAsNonRoot") is True, f"{path.name}:{doc['metadata']['name']}"
            assert pod_sc.get("seccompProfile", {}).get("type") == "RuntimeDefault"
            for c in _containers(doc):
                csc = c.get("securityContext") or {}
                assert csc.get("allowPrivilegeEscalation") is False
                assert "ALL" in (csc.get("capabilities") or {}).get("drop", [])
        assert found, f"no {kind} manifests found"

    def test_no_privileged_containers(self):
        for path, doc in _docs():
            for c in _containers(doc):
                assert not (c.get("securityContext") or {}).get("privileged"), (
                    f"{path.name}: privileged container"
                )

    def test_service_accounts_restricted(self):
        for path, doc in _docs():
            if doc.get("kind") == "ServiceAccount":
                assert doc.get("automountServiceAccountToken") is False


class TestResourceLimits:
    @pytest.mark.parametrize("kind", ["Deployment", "StatefulSet"])
    def test_every_container_has_requests_and_limits(self, kind: str):
        for path, doc in _docs():
            if doc.get("kind") != kind:
                continue
            for c in _containers(doc):
                res = c.get("resources") or {}
                for section in ("requests", "limits"):
                    r = res.get(section) or {}
                    assert "cpu" in r and "memory" in r, (
                        f"{path.name}:{doc['metadata']['name']}/{c['name']} "
                        f"missing {section} cpu+memory"
                    )

    def test_probes_present_on_long_running_workloads(self):
        for path, doc in _docs():
            if doc.get("kind") not in {"Deployment", "StatefulSet"}:
                continue
            for c in _containers(doc):
                assert c.get("readinessProbe") or c.get("startupProbe"), (
                    f"{path.name}:{c['name']} no readiness/startup probe"
                )


class TestSecretsHandling:
    def test_no_literal_secret_values(self):
        for path, doc in _docs():
            for c in _containers(doc):
                for env in c.get("env") or []:
                    name = env.get("name", "")
                    if SECRET_NAME_RE.search(name):
                        assert "valueFrom" in env and "secretKeyRef" in (
                            env.get("valueFrom") or {}
                        ), f"{path.name}: {name} not via secretKeyRef"
                        assert "value" not in env or not env["value"]

    def test_configmaps_have_no_secret_keys(self):
        for path, doc in _docs():
            if doc.get("kind") != "ConfigMap":
                continue
            for key in (doc.get("data") or {}):
                assert not SECRET_NAME_RE.search(key), (
                    f"{path.name}: ConfigMap key '{key}' looks secret"
                )

    def test_sentinel_secret_not_defined_in_vcs(self):
        for path, doc in _docs():
            if doc.get("kind") == "Secret":
                pytest.fail(f"{path.name}: Secret manifest committed to VCS")


class TestNetworkExposure:
    def test_all_services_clusterip(self):
        for path, doc in _docs():
            if doc.get("kind") != "Service":
                continue
            assert doc["spec"].get("type", "ClusterIP") == "ClusterIP", (
                f"{path.name}:{doc['metadata']['name']} type "
                f"{doc['spec'].get('type')}"
            )

    def test_default_deny_network_policy(self):
        policies = [d for _, d in _docs() if d.get("kind") == "NetworkPolicy"]
        names = {p["metadata"]["name"] for p in policies}
        assert "default-deny-all" in names
        deny = next(p for p in policies if p["metadata"]["name"] == "default-deny-all")
        assert set(deny["spec"].get("policyTypes")) == {"Ingress", "Egress"}
        assert deny["spec"].get("podSelector") == {}

    def test_data_tier_has_no_egress(self):
        for _, doc in _docs():
            if doc.get("kind") == "NetworkPolicy" and \
                    doc["metadata"]["name"] == "data-tier-policy":
                assert doc["spec"].get("egress") == []

    def test_ingress_is_optional_reference(self):
        for path, doc in _docs():
            if doc.get("kind") == "Ingress":
                assert "OPTIONAL" in path.read_text() or \
                    "not applied" in path.read_text().lower() or \
                    doc["metadata"]["name"] == "sentinel-edge"
                # only approved backends routed
                for rule in doc["spec"].get("rules", []):
                    for p in (rule.get("http") or {}).get("paths", []):
                        svc = p["backend"]["service"]["name"]
                        assert svc in {"backend", "digital-twin"}


class TestK8sCoverageHonesty:
    def test_missing_owner_deployments_documented(self):
        text = (K8S_DIR / "deployments" / "app-deployments.yaml").read_text()
        assert "intentionally omitted" in text or "owner stubs" in text
        assert "security" in text and "knowledge_security" in text
