# SentinelAI X — Monitoring Specification (Phase 5)

Prometheus-based monitoring for all services. Reference configs only —
Prometheus/Grafana/cAdvisor run under the `monitoring` compose profile or a
dedicated cluster; they are NOT public.

## Files

- `prometheus/prometheus.yml` — scrape configs for 9 targets, 15–30s
  intervals, recording+alert rule file refs, low-cardinality `external_labels`.
- `prometheus/alerts.yml` — availability/error-rate/latency/data-tier/twin
  alerts (interfaces; routing via Alertmanager at deploy).
- `prometheus/recording_rules.yml` — pre-aggregated `service:*` and
  `twin:*` series.

## Scrape targets

backend_api, security_service, ml_engine, knowledge_security, digital_twin
(`/metrics`, app services); postgres_exporter, redis_exporter (sidecars);
qdrant (`:6333/metrics`); cAdvisor (`:8080`) for container CPU/mem.

## Metric naming & labels

- Convention: `http_requests_total`, `http_request_duration_seconds`,
  `twin_*` — Prometheus best practices (unit suffixes, `_total` counters).
- **Bounded labels only**: `service`, `tier`, `method`, `route` (normalized
  `{id}`), `status`/`status_class`, `state`, `benchmark`. NEVER: request IDs,
  org/agent UUIDs at series level, prompts, PII, document content, raw URLs
  with query strings.
- Digital-twin exporter (`digital_twin/api/metrics.py`) normalizes path IDs
  and buckets histograms at fixed le values — dependency-free text format.

## Instrumentation contract (for other agents)

Each service should expose `GET /metrics` in Prometheus text format with:

- `http_requests_total{method,route,status_class}` counter
- `http_request_duration_seconds_bucket{...}` histogram (le buckets)
- `http_requests_in_flight` gauge (optional)
- service-specific counters/gauges with bounded labels
- No credentials, PII, prompts, or high-cardinality IDs in labels

Twin reference implementation: `digital_twin/api/metrics.py`
(`inc_counter`, `observe_histogram`, `set_gauge`, `record_http`,
`render_prometheus`). Other owners may adopt the same pattern or use
`prometheus_client` if provisioned.

## Implemented instrumentation (Phase 5 only)

- `/metrics` endpoint on twin API (text format 0.0.4).
- Middleware records every non-`/metrics` request: count + duration histogram.
- `twin_simulations_total{state}`, `twin_simulations_running` gauge,
  `twin_jobs_completed_total{status}`, `twin_uptime_seconds`.

## Mock exporters for unavailable deps

postgres/redis exporters are sidecars not yet deployed — compose
`monitoring` profile provides prometheus/grafana/mlflow only; add
`postgres_exporter`/`redis_exporter`/`cadvisor` services when needed.
Scrape configs tolerate absent targets (`up == 0` → ServiceDown alert).

## Coverage, overhead, limitations

- **Coverage**: full scrape topology defined; only digital_twin actually
  instrumented today. Other services need owner-side `/metrics` endpoints.
- **Overhead**: histogram reservoir capped at 10k samples; middleware adds
  ~µs per request; 15s scrape interval is modest.
- **Limitations**: no Grafana dashboards authored (JSON model provisioning
  deferred); alert routing not wired to Alertmanager; retention is Prometheus
  default 15d; GPU metrics n/a (CPU-only env); metrics are process-local —
  multi-replica twins need aggregation awareness.
- **Validation**: YAML parsed OK; `/metrics` output verified live via
  TestClient (counter/histogram/gauge exposition correct).
