# Grafana Dashboards — SentinelAI X (Phase 5)

Provisioned dashboards for infrastructure observability only — NOT the
application frontend (OpenCode's scope). All queries use verified metric
names from `prometheus/prometheus.yml`, `alerts.yml`, and the twin exporter.

## Provisioning

- `provisioning/datasources/prometheus.yml` — Prometheus datasource,
  `http://prometheus:9090`, default, non-editable.
- `provisioning/dashboards/dashboards.yml` — file provider, folder
  "SentinelAI X", 30s refresh, UI edits disabled (code-managed).
- `dashboards/*.json` — 4 dashboards, 24 panels total.

Mount `grafana/` at `/etc/grafana/provisioning` and
`grafana/dashboards/` at `/var/lib/grafana/dashboards` in the Grafana
container (compose `monitoring` profile or k8s).

## Dashboards

| File | uid | Covers |
|---|---|---|
| infra_overview.json | sentinel-infra | availability, CPU/mem/network/restarts |
| services_api.json | sentinel-services | request rate, error rate, p50/p95/p99 latency, status classes, up/down |
| data_tier.json | sentinel-data | postgres/redis/qdrant up, connections, memory/keys, collections |
| twin_benchmarks.json | sentinel-twin | sims running, jobs queued/completed, event rate, benchmark p95, resource ratio, activity mix |

## Variables & UX

- `service` (query var over `http_requests_total`), `env` (custom),
  `benchmark` (query var) — multi-select with All.
- Time range picker + 30s refresh on all dashboards.
- Missing data: panels show gaps; stat panels use `up`/`pg_up`/`redis_up`
  which report 0 when exporters absent — distinguishable from "no data".

## Verified vs unverified metrics

- **Verified live**: `http_requests_total`, `http_request_duration_seconds_bucket`,
  `twin_simulations_running`, `twin_jobs_queued`, `twin_jobs_completed_total`,
  `twin_events_processed_total`, `twin_uptime_seconds`, `up` (from
  `/metrics` endpoint + Prometheus scrape semantics).
- **Defined but awaiting exporters**: `pg_up`, `pg_stat_activity_count`,
  `redis_up`, `redis_memory_used_bytes`, `redis_db_keys` (postgres_exporter/
  redis_exporter sidecars not yet deployed).
- **Unverified names**: `qdrant_collections_total`, `qdrant_points_total` —
  panel descriptions flag these pending verification against actual
  `qdrant:6333/metrics` output.
- **Mock/unavailable**: GPU utilization panels omitted (CPU-only torch);
  container metrics require cAdvisor service not yet deployed.
- **Not instrumented yet**: per-activity event counters
  (`twin_events_processed_total{activity=...}`) — panel exists, awaits
  twin-side label emission.

## Security

- Grafana anonymous access MUST be disabled for sensitive dashboards —
  set `GF_AUTH_ANONYMOUS_ENABLED=false` and use org auth at deploy.
- Datasource URL is internal (`prometheus:9090`); no external exposure.
- No credentials in provisioning files.

## Export

Dashboards are code-managed JSON — version-controlled, diffable, exportable
via Grafana UI (requires login) or by copying the JSON files directly.

## Screenshots

NOT provided — Grafana is not running in this environment; no dashboard has
been rendered. Screenshots will be added only after actual rendering on a
deployed instance.
