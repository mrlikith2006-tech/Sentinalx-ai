"""Docker Compose static QA — syntax, deps, networks, volumes, env refs,
resource limits, exposure rules. No `docker compose` binary on this host."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fixtures.infra import COMPOSE_FILES, INFRA, load_yaml

pytestmark = pytest.mark.infrastructure

DATA_SERVICES = {"postgres", "redis", "qdrant", "mlflow"}
APP_SERVICES = {"backend", "security", "ml_engine", "ml_engine_gpu",
                "knowledge_security", "digital_twin", "frontend"}


def _compose(path: Path) -> dict:
    return load_yaml(path)


class TestComposeSyntax:
    @pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
    def test_parses_and_has_services(self, path: Path):
        doc = _compose(path)
        assert isinstance(doc.get("services"), dict) and doc["services"]

    @pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
    def test_declared_networks_and_volumes_consistent(self, path: Path):
        doc = _compose(path)
        networks = set((doc.get("networks") or {}).keys())
        volumes = set((doc.get("volumes") or {}).keys())
        for name, svc in doc["services"].items():
            for net in svc.get("networks") or []:
                assert net in networks, f"{path.name}:{name} uses undeclared network {net}"
            for vol in svc.get("volumes") or []:
                src = vol.split(":")[0] if isinstance(vol, str) else vol.get("source")
                if src and not src.startswith((".", "/")):
                    assert src in volumes, (
                        f"{path.name}:{name} uses undeclared volume {src}"
                    )

    @pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
    def test_depends_on_targets_exist(self, path: Path):
        doc = _compose(path)
        # mlflow override merges with dev compose — check union of services
        known = set(doc["services"])
        if path.name == "docker-compose.mlflow.yml":
            dev = _compose(INFRA / "docker" / "docker-compose.dev.yml")
            known |= set(dev["services"])
        for name, svc in doc["services"].items():
            deps = svc.get("depends_on") or {}
            targets = deps.keys() if isinstance(deps, dict) else deps
            for dep in targets:
                assert dep in known, (
                    f"{path.name}:{name} depends_on missing service {dep}"
                )

    @pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
    def test_no_privileged_or_host_network(self, path: Path):
        doc = _compose(path)
        for name, svc in doc["services"].items():
            assert not svc.get("privileged"), f"{path.name}:{name} privileged"
            assert svc.get("network_mode") != "host", f"{path.name}:{name} host net"
            assert svc.get("pid") != "host", f"{path.name}:{name} host pid"


class TestExposureRules:
    """Internal databases must never be host-published by default."""

    @pytest.mark.parametrize(
        "path", COMPOSE_FILES[:3], ids=lambda p: p.name
    )  # dev/test/prod — mlflow override has no ports either
    def test_data_services_have_no_host_ports(self, path: Path):
        doc = _compose(path)
        for name in DATA_SERVICES:
            svc = doc["services"].get(name)
            if svc is None:
                continue
            assert not svc.get("ports"), (
                f"{path.name}:{name} publishes host ports — internal DB exposed"
            )

    def test_only_localhost_or_no_publishes_in_dev(self):
        doc = _compose(INFRA / "docker" / "docker-compose.dev.yml")
        for name, svc in doc["services"].items():
            for port in svc.get("ports") or []:
                spec = port if isinstance(port, str) else port.get("published")
                if isinstance(port, dict):
                    host = port.get("host_ip", "")
                    assert host in {"127.0.0.1", "::1", "localhost"}, (
                        f"dev:{name} publishes on non-loopback {host}"
                    )
                else:
                    assert spec.startswith("127.0.0.1:"), (
                        f"dev:{name} publishes '{spec}' without loopback bind"
                    )

    def test_prod_uses_env_var_secrets_not_literals(self):
        text = (INFRA / "docker" / "docker-compose.prod.yml").read_text()
        # every service env value referencing secrets must be ${VAR}
        assert "${DATABASE_URL}" in text and "${POSTGRES_PASSWORD}" in text
        # no literal password assignments outside ${} interpolation
        for m in re.finditer(r"PASSWORD[:=]\s*([^\s}\n]+)", text):
            val = m.group(1)
            assert val.startswith("${"), f"prod literal password: {val}"

    def test_internal_network_is_internal(self):
        for fname in ("docker-compose.dev.yml", "docker-compose.prod.yml",
                      "docker-compose.test.yml"):
            doc = _compose(INFRA / "docker" / fname)
            internal_nets = [n for n, cfg in (doc.get("networks") or {}).items()
                             if isinstance(cfg, dict) and cfg.get("internal")]
            assert internal_nets, f"{fname}: no internal:true network"


class TestDevTestProdSeparation:
    def test_dev_has_documented_dev_only_credentials(self):
        # literals present but documented as dev-only throwaway
        raw = (INFRA / "docker" / "docker-compose.dev.yml").read_text()
        assert "dev-only" in raw

    def test_test_compose_is_ephemeral(self):
        doc = _compose(INFRA / "docker" / "docker-compose.test.yml")
        # tmpfs storage, no published ports, internal-only network
        assert not any(s.get("ports") for s in doc["services"].values())
        # postgres/qdrant persist to disk -> tmpfs; redis runs --save "" so
        # it is already ephemeral without tmpfs
        assert doc["services"]["postgres"].get("tmpfs")
        assert doc["services"]["qdrant"].get("tmpfs")

    def test_prod_has_resource_limits_on_all_services(self):
        doc = _compose(INFRA / "docker" / "docker-compose.prod.yml")
        for name, svc in doc["services"].items():
            res = (svc.get("deploy") or {}).get("resources") or {}
            limits = res.get("limits") or {}
            devices = (res.get("reservations") or {}).get("devices") or []
            # ml_engine_gpu declares an nvidia device reservation instead of
            # cpu/memory limits — accepted, but flagged as D-INFRA-3
            if devices:
                continue
            assert limits and "memory" in limits, (
                f"prod:{name} missing memory limit"
            )

    def test_prod_hardening_anchor_applied(self):
        doc = _compose(INFRA / "docker" / "docker-compose.prod.yml")
        for name, svc in doc["services"].items():
            if name in {"postgres", "redis", "qdrant", "prometheus", "grafana",
                        "mlflow"}:
                continue  # data/observability images manage own hardening
            assert svc.get("read_only") is True, f"prod:{name} not read_only"
            assert "no-new-privileges:true" in (svc.get("security_opt") or []), (
                f"prod:{name} missing no-new-privileges"
            )


class TestOptionalProfiles:
    def test_gpu_profile_gated_and_identified(self):
        for fname in ("docker-compose.dev.yml", "docker-compose.prod.yml"):
            doc = _compose(INFRA / "docker" / fname)
            gpu = doc["services"].get("ml_engine_gpu")
            assert gpu is not None, f"{fname}: ml_engine_gpu missing"
            assert "gpu" in (gpu.get("profiles") or [])
            devices = ((gpu.get("deploy") or {}).get("resources") or {}) \
                .get("reservations", {}).get("devices") or []
            assert devices and devices[0].get("driver") == "nvidia"

    def test_owner_stub_services_profile_gated(self):
        doc = _compose(INFRA / "docker" / "docker-compose.dev.yml")
        for name in ("security", "knowledge_security", "frontend"):
            assert doc["services"][name].get("profiles"), (
                f"dev:{name} stub service not profile-gated"
            )
        # ml_engine is also profile-gated (training batch only)
        assert doc["services"]["ml_engine"].get("profiles")

    def test_monitoring_services_profile_gated(self):
        for fname in ("docker-compose.dev.yml", "docker-compose.prod.yml"):
            doc = _compose(INFRA / "docker" / fname)
            for name in ("prometheus", "grafana", "mlflow"):
                svc = doc["services"].get(name)
                if svc:
                    assert "monitoring" in (svc.get("profiles") or []), (
                        f"{fname}:{name} not under monitoring profile"
                    )
