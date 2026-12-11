# Infrastructure health

Dashboard shows the service inventory and probe summaries. Settings adds
dependency references, the monitoring rule catalog, and a paginated
history of Gateway service events. Service events carry producer
metadata, which is not used as the identity of an affected service.

## Evidence and freshness

- Gateway uses the authorized application session and published
  liveness/readiness endpoints. A live `ready` response applies only
  to the Gateway's configured checks. Database and migration errors
  degrade Gateway readiness without assigning independent database status.
- Twin uses the same-origin `/twin/health` route Cline publishes through
  nginx. Its current healthy response has static check flags. The
  dashboard displays this as process reachability, with overall status
  unknown and readiness unverified.
- Browser timings include the edge proxy and response parsing. They are
  not service request percentiles. Probe freshness expires after one
  minute and mounted views refresh at that cadence. The most recent
  successful check remains visible when the latest probe fails.
- No mock responses establish service health. A missing probe, forbidden
  response, or unrecognized status usually means unknown. Explicit
  availability errors from the relevant probe remain visible separately
  from missing telemetry.

## Monitoring integration

The source contracts are Cline's monitoring specification, Grafana
dashboard README, alert catalog, deployment reference, and Twin
`HealthView`. They publish no browser API for active alerts, container
CPU/memory/storage telemetry, HTTP error rates, independent database
or cache availability, or per-service uptime histories. The application
marks those fields unavailable. Cline's provisioned Grafana views remain
the source for these data where collectors are deployed.

At build time enable `OBSERVABILITY_GRAFANA_ENABLED` or
`OBSERVABILITY_MLFLOW_ENABLED` only after the corresponding fixed
same-origin routes are independently protected by the deployment.
Grafana links use `/observability/grafana/d/{uid}` with the four
provisioned dashboard UIDs. MLflow uses `/observability/mlflow/`.
Current nginx configuration does not provide these routes, so both
flags default to false. The flags control link visibility only, and
the destination remains responsible for authorization.
