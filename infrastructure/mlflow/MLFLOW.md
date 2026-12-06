# SentinelAI X — MLflow Research Infrastructure (Phase 5)

MLflow provides experiment tracking, artifact storage and model version
references for research work. It is **infrastructure only**: Phase 3 owns
training logic (`ml_engine/training/`), Phase 4 owns statistical analysis.
Nothing here promotes models to approved deployment status.

## Existing implementation reviewed (not duplicated)

`ml_engine/training/tracking.py` — `ExperimentTracker` facade:
- `TrackingBackend.AUTO|MLFLOW|LOCAL`; falls back to deterministic
  JSON/JSONL run dirs when mlflow is absent or the server is unreachable.
- Logs params (flattened), metrics (numeric only), artifacts (with sha256),
  tags; collects software/hardware/git provenance.
- Consumers: `training/pipeline.py`, `train.py`, `evaluate.py`,
  `hyperparameter_tuning.py`, `checkpointing.py`.

This infrastructure must interoperate with that contract — callers use
`ExperimentTracker.create(...)`; this repo only provides the server,
storage layout and naming conventions.

## Server configuration

Two reference deployments (both internal-only, no public ports):

| Mode | File | Backend store | Artifact root | Use |
|---|---|---|---|---|
| Dev quickstart | `docker-compose.dev.yml` → `mlflow` (profile `monitoring`) | sqlite `mlflow.db` | `/mlflow/artifacts` volume | local dev, no extra services |
| Research reference | `infrastructure/mlflow/docker-compose.mlflow.yml` (profile `mlflow`) | PostgreSQL `mlflow` db/user | MinIO `s3://mlflow-artifacts` | multi-user research, durable artifacts |

Both run `mlflow server --host 0.0.0.0 --port 5000` inside the `internal`
network — **no host port published**; reach via an approved proxy route
only (currently not routed in nginx.conf — add deliberately if needed).

## Environment variables

```
MLFLOW_TRACKING_URI=http://mlflow:5000        # client-side
MLFLOW_BACKEND_URI=postgresql+psycopg2://...  # prod compose only
MLFLOW_ARTIFACT_ROOT=s3://mlflow-artifacts    # prod compose only
MLFLOW_DB_PASSWORD=...                        # required, from secrets
MLFLOW_S3_ACCESS_KEY=... / MLFLOW_S3_SECRET_KEY=...  # required, from secrets
```

Secrets come from `.env` / secret manager — never committed. Dev compose
uses sqlite and needs no DB credentials.

## Experiment naming conventions

Format: `sentinelai-x-<owner>-<purpose>` (lowercase, hyphenated).

| Owner | Prefix | Examples |
|---|---|---|
| DeepSeek (ML) | `sentinelai-x-ml-` | `sentinelai-x-ml-threat-detector`, `sentinelai-x-ml-adaptive-threshold` |
| Qwen (knowledge) | `sentinelai-x-kb-` | `sentinelai-x-kb-rag-eval`, `sentinelai-x-kb-privacy-filter` |
| Digital twin | `sentinelai-x-twin-` | `sentinelai-x-twin-benchmarks`, `sentinelai-x-twin-scenarios` |

Run naming: `<experiment-short>-<YYYYMMDD>-<runid8>`; tags must carry
`owner`, `phase`, `dataset_version`, `code_commit` (git sha),
`tracking_backend` (auto-set by tracker).

## Research artifact organization

```
artifacts/
  <experiment_name>/
    <run_id>/
      params.json metrics.jsonl artifacts.jsonl tags.json run.json   # local fallback
      models/ checkpoints/ reports/ figures/                          # logged artifacts
```

Model version references: log `model_uri` + `model_version` as params/tags;
never register to a "production" stage — use stage `research` only.
`Registered Model` aliases are out of scope; deployment approval is human.

## Metadata cross-support

- **DeepSeek**: existing pipeline tags (`git_commit`, hardware, versions)
  already satisfy conventions; add `owner=ml`, `phase=3` tags.
- **Qwen**: Phase 4 evaluation reports can log summary metrics via
  `ExperimentTracker` (local fallback fine); no Phase 4 logic changes.
- **Digital twin**: `digital_twin/api/experiment_bridge.py` maps
  benchmark/scenario results into tracker params+metrics+artifacts
  (reproducibility hash → `repro_hash` metric; hardware specs → tags).

## Storage capacity management

- Artifacts volume: monitor via `du`/cadvisor; default plan 20 Gi dev.
- Retention: MLflow has no built-in TTL — archive runs older than 90 days
  to cold storage manually; log `artifact_retention_days` tag per run.
- SQLite mode: single-file `mlflow.db` — vacuum monthly in dev.

## Backup / recovery

- **Dev (sqlite)**: stop service → copy `mlflowdata` volume → restart.
- **Research (postgres+minio)**: `pg_dump mlflow` + `mc mirror
  s3://mlflow-artifacts` to backup target; restore by reversing.
- Recovery doc: `infrastructure/mlflow/BACKUP.md` (procedure + RTO notes).

## Access restriction

- No published ports; `internal: true` network; nginx has no `/mlflow`
  route (management UI must not be public).
- If UI access is ever needed: separate authenticated interface decision —
  not implemented.
- AuthN/AuthZ on MLflow API is not configured; treat as trusted-local only.

## Monitoring

- `up{job="mlflow"}` scrape target exists in `prometheus.yml`.
- Resource limits: 1 cpu / 1 Gi (prod), healthcheck `/health` 30s.

## Validation status

- YAML/compose files syntax-checked only — **no Docker daemon here**, so
  server startup, healthcheck and artifact round-trip are unverified.
- `experiment_bridge.py` unit-tested against local fallback tracker.
- Do not claim MLflow is running; dev quickstart command:

```bash
docker compose -f infrastructure/docker/docker-compose.dev.yml \
  --profile monitoring up mlflow postgres
# then: MLFLOW_TRACKING_URI=http://localhost:<internal-only — use compose exec or add approved route>
```

## Explicit non-goals

- No model promotion to approved/deployment stages.
- No public exposure of MLflow UI/API.
- No duplication of Phase 3 training or Phase 4 statistics.
- No fabricated runs — validation uses synthetic local-fallback runs only.
