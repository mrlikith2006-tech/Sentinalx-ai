# MLflow Backup & Recovery (Phase 5)

## Dev mode (sqlite backend)

Artifacts and DB live in the `mlflowdata` volume.

```bash
# backup
docker run --rm -v <project>_mlflowdata:/data -v "$PWD":/backup alpine \
  tar czf /backup/mlflow-backup-$(date +%F).tgz -C /data .

# restore: stop mlflow, extract archive into a fresh volume, start.
```

RPO: last manual backup. RTO: minutes (single volume).

## Research mode (postgres + MinIO)

```bash
# metadata
docker compose exec postgres pg_dump -U mlflow mlflow > mlflow-db-$(date +%F).sql

# artifacts
docker run --rm --network <project>_internal --env-file .env \
  minio/mc mirror local-backup-target s3/mlflow-artifacts
# (configure mc alias to the minio service first)
```

Restore: create fresh `mlflow` db → `psql < dump`; `mc mirror` artifacts
back into the bucket; restart mlflow.

## Recovery verification

1. `mlflow server` starts and `/health` returns 200.
2. `mlflow experiments list` shows prior experiments.
3. Spot-check one run's artifacts download with matching sha256
   (recorded in `artifacts.jsonl` for local-fallback runs).

## Notes

- No automated backup schedule is configured — run manually or wire into
  the monitoring profile's cron of choice.
- Secrets (`MLFLOW_DB_PASSWORD`, `MLFLOW_S3_*`) are NOT in backups.
- Test restores quarterly; last verification: not yet performed.
