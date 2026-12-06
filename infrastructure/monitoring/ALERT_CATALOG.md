# SentinelAI X — Alert Catalog (all 13 required alert types)

Each alert: severity, threshold, evaluation window, source metric, owner.
Thresholds are EXPERIMENTAL defaults for research workloads — tune before
any operational use. All labels bounded (no request IDs, prompts, PII).

| # | Alert | Severity | Threshold | Window | Source metric | Owner |
|---|---|---|---|---|---|---|
| 1 | ServiceUnavailable | critical | `up == 0` | 2m | `up{job}` | platform |
| 2 | ElevatedErrorRate | warning | 5xx ratio > 0.05 | 5m | `http_requests_total` | platform |
| 3 | ExcessiveLatency | warning | p95 > 2.0s | 5m | `http_request_duration_seconds_bucket` | platform |
| 4 | HighCpuUtilization | warning | container cpu > 0.85 | 10m | `container_cpu_usage_seconds_total` | infra |
| 5 | HighMemoryUtilization | warning | container mem > 0.90 | 10m | `container_memory_working_set_bytes` | infra |
| 6 | StorageCapacityWarning | warning | PVC usage > 0.80 | 15m | `kubelet_volume_stats_*` | infra |
| 7 | DatabaseUnavailable | critical | `pg_up == 0` | 2m | `pg_up` | data |
| 8 | CacheUnavailable | critical | `redis_up == 0` | 2m | `redis_up` | data |
| 9 | ModelInferenceFailure | warning | inference error ratio > 0.10 | 5m | `ml_inference_errors_total` | ml |
| 10 | SimulationExecutionFailure | warning | twin job failure ratio > 0.20 | 10m | `twin_jobs_failed_total` | twin |
| 11 | SimulationResourceViolation | warning | twin resource ratio > 1.0 | 5m | `twin_resource_utilization_ratio` | twin |
| 12 | EventProcessingDelay | warning | event rate drops >50% vs 1h baseline | 15m | `twin_events_processed_total` | twin |
| 13 | MonitoringServiceFailure | warning | prometheus/grafana `up == 0` | 5m | `up{job=~"prometheus|grafana"}` | platform |

## Evaluation semantics

- **Severity**: critical → immediate route + inhibition of warnings;
  warning → grouped, longer repeat interval.
- **Grouping**: `group_by: [alertname, service, severity]` — one notification
  per alert class per service.
- **Dedup**: Alertmanager dedupes by fingerprint (labels hash); resolved
  notifications sent via `send_resolved: true`.
- **Windows**: `for:` durations above; rate windows 5m/10m/15m.
- **Resolution tracking**: `resolve_timeout: 5m`; alerts auto-resolve when
  expr returns empty.

## Testing

`digital_twin/api/alerting.py` implements a dependency-free rule evaluator
used by `tests/test_alerting.py` to verify each catalog rule fires (and does
not fire) against synthetic metric series — no Prometheus required.
