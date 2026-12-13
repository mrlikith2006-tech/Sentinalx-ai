"""NGINX reverse-proxy static QA — routes, headers, exposure deny-by-absence,
correlation forwarding, TLS posture. `nginx -t` unavailable on this host."""
from __future__ import annotations

import re

import pytest
from fixtures.infra import INFRA

pytestmark = pytest.mark.infrastructure

CONF = (INFRA / "nginx" / "nginx.conf").read_text(encoding="utf-8")

# strip full-line comments for directive checks
ACTIVE = "\n".join(
    line for line in CONF.splitlines() if not line.strip().startswith("#")
)

FORBIDDEN_ROUTE_TERMS = [
    "/metrics", "/admin", "/internal", "grafana", "prometheus",
    "alertmanager", "mlflow", "qdrant", "postgres", "redis",
    "6333", "6334", "5432", "6379", "9090", "3000/api/internal",
]


class TestNginxStructure:
    def test_core_directives(self):
        for token in ("worker_processes", "events {", "http {",
                      "server {", "listen 80"):
            assert token in ACTIVE, f"nginx.conf missing {token}"

    def test_upstreams_reference_compose_services(self):
        for upstream, target in (
            ("backend_api", "backend:8000"),
            ("twin_api", "digital_twin:8010"),
            ("frontend_app", "frontend:80"),
        ):
            assert f"upstream {upstream}" in ACTIVE
            assert target in ACTIVE

    def test_proxy_timeouts_bounded(self):
        assert "proxy_connect_timeout" in ACTIVE
        assert "proxy_read_timeout 60s" in ACTIVE

    def test_no_uncommented_tls_listen(self):
        # TLS server block is commented out for dev; ensure no active 443
        assert not re.search(r"^\s*listen\s+443", ACTIVE, re.MULTILINE)


class TestApprovedRoutes:
    @pytest.mark.parametrize(
        "route", ["location / {", "location /api/ {", "location /api/v1/ws {",
                  "location = /healthz", "location /api/v1/health/ {",
                  "location /twin/ {"]
    )
    def test_route_present(self, route: str):
        assert route in ACTIVE

    def test_ws_route_has_upgrade_headers(self):
        ws_block = ACTIVE.split("location /api/v1/ws")[1].split("location")[0]
        assert "Upgrade" in ws_block and "Connection" in ws_block

    def test_root_location_proxies_frontend(self):
        root_block = ACTIVE.split("location / {")[1].split("location")[0]
        assert "proxy_pass http://frontend_app" in root_block

    def test_api_location_proxies_backend(self):
        api_block = ACTIVE.split("location /api/ {")[1].split("location")[0]
        assert "proxy_pass http://backend_api" in api_block

    def test_twin_location_proxies_twin(self):
        twin_block = ACTIVE.split("location /twin/ {")[1].split("location")[0]
        assert "proxy_pass http://twin_api" in twin_block


class TestDenyByAbsence:
    def test_no_routes_to_internal_services(self):
        # every location block's proxy_pass must target one of the 3 upstreams
        for m in re.finditer(r"location\s+([^\{]+)\{([^}]*)\}", ACTIVE):
            body = m.group(2)
            if "proxy_pass" in body:
                target = re.search(r"proxy_pass\s+(\S+)", body).group(1)
                assert target.startswith("http://") and any(
                    u in target for u in ("frontend_app", "backend_api", "twin_api")
                ), f"route {m.group(1).strip()} proxies to {target}"

    def test_forbidden_terms_only_in_comments(self):
        for term in FORBIDDEN_ROUTE_TERMS:
            # term may appear in comments (documentation) but not in
            # location/proxy_pass directives
            for line in ACTIVE.splitlines():
                if "location" in line or "proxy_pass" in line:
                    assert term not in line, f"active config exposes {term}: {line}"

    def test_monitoring_upstreams_not_routed(self):
        assert "upstream prometheus" not in ACTIVE
        assert "upstream grafana" not in ACTIVE
        assert "upstream mlflow" not in ACTIVE


class TestHardening:
    def test_security_headers_present(self):
        for header in ("X-Content-Type-Options", "X-Frame-Options",
                       "Referrer-Policy", "Content-Security-Policy"):
            assert f"add_header {header}" in ACTIVE

    def test_server_tokens_off(self):
        assert "server_tokens off" in ACTIVE

    def test_rate_limiting_configured(self):
        assert "limit_req_zone" in ACTIVE and "limit_conn_zone" in ACTIVE
        assert "limit_req zone=" in ACTIVE

    def test_body_size_limit(self):
        assert "client_max_body_size" in ACTIVE

    def test_correlation_id_forwarded(self):
        assert "X-Correlation-ID" in ACTIVE
        assert "map $http_x_correlation_id" in ACTIVE

    def test_access_log_excludes_auth_material(self):
        log_match = re.search(
            r"log_format\s+\S+\s+escape=json\s+'(.*?)';", CONF, re.DOTALL)
        assert log_match, "no log_format block"
        fmt = log_match.group(1)
        assert "$http_authorization" not in fmt
        assert "$http_cookie" not in fmt
        assert "$request_body" not in fmt

    def test_safe_error_pages(self):
        assert "error_page 502 503 504" in ACTIVE
        assert "service_unavailable" in ACTIVE
        assert "rate_limited" in ACTIVE

    def test_tls_guidance_commented(self):
        # the commented TLS block documents the prod path
        assert "listen 443 ssl" in CONF
        assert "Strict-Transport-Security" in CONF


class TestRoutingDoc:
    def test_routing_doc_exists_and_matches(self):
        doc = (INFRA / "nginx" / "ROUTING.md").read_text(encoding="utf-8")
        for term in ("/api", "/twin", "health", "metrics"):
            assert term in doc
