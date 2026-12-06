# SentinelAI X — Infrastructure (`infrastructure/`)

Phase 5 (Cline) deployment, containerization, monitoring, research and
backup infrastructure. Docker Compose is the **primary** local research
deployment; Kubernetes is an optional reference architecture; all
services bind to localhost unless explicitly approved otherwise.

## Layout

| Dir | Contents |
|---|---|
| `docker/` | `docker-compose.dev.yml` (primary, 13 services + profiles), `docker-compose.test.yml`, `docker-compose.prod.yml` (reference only) |
| `nginx/` | `nginx.conf` reverse proxy + `ROUTING.md` |
| `kubernetes/` | Optional K8s reference manifests (deployments/services/ingress/configmaps/network-policies) — **statically validated only** |
| `monitoring/` | `prometheus/` (prometheus.yml, alerts.yml, recording_rules.yml), `grafana/` (4 provisioned dashboards), `alertmanager/` (local webhook receivers only), `MONITORING.md`, `ALERT_CATALOG.md`, `OTEL_EVALUATION.md` |
| `mlflow/` | `docker-compose.mlflow.yml` research override, `MLFLOW.md`, `BACKUP.md` |
| `backup/` | `backup.yaml` inventory, `scripts/backup.sh`, `scripts/restore.sh` (APPROVE=1 gate), `RECOVERY.md` |
| `scripts/` | `check-prereqs`, `up`, `down`, `health`, `diag`, `cleanup` in `.sh` + `.ps1` |

## Quickstart (CPU-only, student laptop)

```bash
# prerequisites: Python >=3.11/3.12, Docker + Compose v2
infrastructure/scripts/check-prereqs.sh        # or .ps1 on Windows
infrastructure/scripts/up.sh                  # dev compose, CPU-only profiles
infrastructure/scripts/health.sh              # container + port probes
infrastructure/scripts/down.sh                # stops; volumes preserved
infrastructure/scripts/down.sh --purge        # typed PURGE confirmation required
```

Monitoring stack: `--profile monitoring` on compose up; Grafana on
127.0.0.1 only. MLflow research tracking: `--profile mlflow`.

## Deployment instructions

- **Dev**: `docker-compose.dev.yml` — only frontend/backend/twin publish
  ports, all `127.0.0.1`; `internal` network is `internal: true`.
- **Test**: `docker-compose.test.yml` — ephemeral, tmpfs, internal net.
- **Prod reference**: `docker-compose.prod.yml` — NOT deployable without
  secrets + TLS decisions; `${VAR}` secrets only.
- **Kubernetes**: optional; see `kubernetes/README.md`. No cluster
  available in dev → manifests YAML-validated, runtime unverified.
  Compose remains primary.

## Status

See `VERIFICATION.md` for the full Phase 5 verification report:
137 tests passing, 92% coverage, pip-audit clean; Docker/nginx/kubectl
unavailable on the dev host so image builds, `compose config`, `nginx -t`
and K8s apply remain **unverified** (static checks only).
