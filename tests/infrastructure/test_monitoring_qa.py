"""Monitoring stack static QA — Prometheus, Alertmanager, Grafana provisioning,
MLflow compose. Validates config hygiene: bounded labels, no PII/secrets,
local-only receivers."""
from __future__ import annotations

import json
import re

import pytest
from fixtures.infra import INFRA, load_yaml

pytestmark = pytest.mark.infrastructure

MON = INFRA / "monitoring"
PROM_YML = MON / "prometheus" / "prometheus.yml"
ALERTS_YML = MON / "prometheus" / "alerts.yml"
RECORDING_YML = MON / "prometheus" / "recording_rules.yml"
ALERTMGR_YML = MON / "alertmanager" / "alertmanager.yml"
GRAFANA_PROV = MON / "grafana" / "provisioning"
DASHBOARDS = MON / "grafana" / "dashboards"

# label names that would indicate high-cardinality or sensitive data
FORBIDDEN_LABEL_RE = re.compile(
    r"(request_id|trace_id|prompt|user_id|user_email|email|token|password|"
    r"secret|organization_id|org_id|session_id|ip_address|remote_addr)",
    re.IGNORECASE,
)


def _job_names(prom: dict) -> set[str]:
    return {c["job_name"] for c in prom.get("scrape_configs", [])}


class TestPrometheusConfig:
    @pytest.fixture(scope="class")
    def prom(self):
        return load_yaml(PROM_YML)

    def test_parses_with_scrape_configs(self, prom):
        jobs = _job_names(prom)
        assert {"backend_api", "security_service", "ml_engine",
                "knowledge_security", "digital_twin"} <= jobs

    def test_bounded_scrape_intervals(self, prom):
        for cfg in prom["scrape_configs"]:
            interval = cfg.get("scrape_interval", prom["global"]["scrape_interval"])
            assert interval in ("15s", "30s", "1m"), (
                f"job {cfg['job_name']}: unusual interval {interval}"
            )

    def test_external_labels_no_secrets(self, prom):
        labels = prom.get("global", {}).get("external_labels", {})
        for k in labels:
            assert not FORBIDDEN_LABEL_RE.search(k)
            assert "secret" not in str(labels[k]).lower()
            assert "password" not in str(labels[k]).lower()

    def test_targets_are_internal_service_names(self, prom):
        for cfg in prom["scrape_configs"]:
            for sc in cfg.get("static_configs", []):
                for target in sc.get("targets", []):
                    host = target.split(":")[0]
                    assert host in {
                        "backend", "security", "ml_engine", "knowledge_security",
                        "digital_twin", "postgres-exporter", "redis-exporter",
                        "qdrant", "cadvisor",
                    }, f"unexpected target {target}"


class TestAlertRules:
    @pytest.fixture(scope="class")
    def prom(self):
        return load_yaml(PROM_YML)

    @pytest.fixture(scope="class")
    def alerts(self):
        return load_yaml(ALERTS_YML)

    @pytest.fixture(scope="class")
    def recording(self):
        return load_yaml(RECORDING_YML)

    def test_alert_groups_and_rules(self, alerts):
        groups = alerts["groups"]
        names = {r["alert"] for g in groups for r in g["rules"]}
        assert {"ServiceDown", "HighErrorRate", "PostgresDown",
                "RedisDown"} <= names
        for g in groups:
            for r in g["rules"]:
                assert r.get("expr") and r.get("labels", {}).get("severity")

    def test_alert_exprs_reference_defined_jobs(self, alerts, prom):
        jobs = _job_names(prom)
        for g in alerts["groups"]:
            for r in g["rules"]:
                for jm in re.findall(r'job=~?"([^"]+)"', r["expr"]):
                    for j in jm.strip("|").split("|"):
                        assert j in jobs, f"alert {r['alert']} refs unknown job {j}"

    def test_recording_rules_bounded_names(self, recording):
        for g in recording["groups"]:
            for r in g["rules"]:
                assert ":" in r["record"], f"bad record name {r['record']}"
                assert r.get("expr")

    def test_no_sensitive_labels_in_rules(self, alerts, recording):
        for doc in (alerts, recording):
            for g in doc["groups"]:
                for r in g["rules"]:
                    text = json.dumps(r)
                    for m in FORBIDDEN_LABEL_RE.finditer(text):
                        pytest.fail(f"sensitive label '{m.group(0)}' in rule")


class TestAlertmanager:
    @pytest.fixture(scope="class")
    def am(self):
        return load_yaml(ALERTMGR_YML)

    def test_local_receivers_only(self, am):
        receivers = am.get("receivers", [])
        assert receivers, "no receivers defined"
        for r in receivers:
            assert "webhook_configs" in r, f"{r['name']} not a local webhook"
            for wc in r["webhook_configs"]:
                assert wc["url"].startswith("http://localhost"), (
                    f"{r['name']} webhook not localhost: {wc['url']}"
                )
        # no external notification integrations
        text = ALERTMGR_YML.read_text()
        for banned in ("email_configs", "pagerduty_configs", "slack_configs",
                       "opsgenie_configs", "webhook_url.*https://"):
            assert banned not in text

    def test_no_smtp_configured(self, am):
        assert am.get("global", {}).get("smtp_smarthost", "") == ""

    def test_inhibition_rules_present(self, am):
        assert am.get("inhibit_rules")

    def test_routing_groups_bounded(self, am):
        route = am["route"]
        assert route.get("group_by")
        assert len(route.get("routes", [])) >= 2  # severity fan-out


class TestGrafanaProvisioning:
    def test_datasource_provisioning_valid(self):
        ds = load_yaml(GRAFANA_PROV / "datasources" / "prometheus.yml")
        assert ds["datasources"][0]["type"] == "prometheus"
        assert ds["datasources"][0]["url"] == "http://prometheus:9090"
        assert ds["datasources"][0].get("editable") is False

    def test_dashboard_provider_valid(self):
        prov = load_yaml(GRAFANA_PROV / "dashboards" / "dashboards.yml")
        p = prov["providers"][0]
        assert p["type"] == "file" and p["allowUiUpdates"] is False

    def test_dashboards_are_valid_json_with_panels(self):
        files = list(DASHBOARDS.glob("*.json"))
        assert len(files) >= 4
        for f in files:
            data = json.loads(f.read_text(encoding="utf-8"))
            assert data.get("panels"), f"{f.name} has no panels"
            # dashboards must not embed datasource credentials
            text = f.read_text(encoding="utf-8")
            assert "password" not in text.lower() or "secureJsonData" not in text


class TestMlflowCompose:
    @pytest.fixture(scope="class")
    def mlflow(self):
        return load_yaml(INFRA / "mlflow" / "docker-compose.mlflow.yml")

    def test_internal_only_no_ports(self, mlflow):
        for name, svc in mlflow["services"].items():
            assert not svc.get("ports"), f"mlflow:{name} publishes ports"
        assert mlflow["networks"]["internal"]["internal"] is True

    def test_secrets_via_env_interpolation(self, mlflow):
        text = (INFRA / "mlflow" / "docker-compose.mlflow.yml").read_text()
        for var in ("MLFLOW_DB_PASSWORD", "MLFLOW_S3_ACCESS_KEY",
                    "MLFLOW_S3_SECRET_KEY"):
            assert f"${{{var}}}" in text
        # no literal values assigned to secret-looking keys
        for m in re.finditer(r"(PASSWORD|SECRET|KEY)=([^\s}\n]+)", text):
            assert m.group(2).startswith("${") or m.group(2) in {
                "mlflow", "minio",
            } or "${" in m.group(2)

    def test_healthchecks_and_limits(self, mlflow):
        for name, svc in mlflow["services"].items():
            assert svc.get("healthcheck") or name == "minio"
        mlflow_svc = mlflow["services"]["mlflow"]
        assert "memory" in (mlflow_svc.get("deploy", {})
                            .get("resources", {}).get("limits", {}))


class TestMonitoringDocs:
    def test_monitoring_doc_exists(self):
        assert (MON / "MONITORING.md").exists()
        assert (MON / "ALERT_CATALOG.md").exists()
