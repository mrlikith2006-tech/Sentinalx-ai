# SentinelAI X — Backup, Recovery & Persistence (Phase 5)

## Scope

Covers dev/synthetic environments: PostgreSQL dev DBs, Redis (where
persistence enabled), Qdrant collections, MLflow metadata, approved model
artifacts, research results, simulation configs, synthetic datasets,
monitoring and deployment configs. Inventory + policy: `backup.yaml`.

## Mechanisms (established tooling only)

| Item | Tool | Artifact |
|---|---|---|
| postgres-dev | `pg_dump -Fc` / `pg_restore` | custom-format dump |
| redis-dev | `redis-cli --rdb` | RDB snapshot |
| qdrant-* | snapshot API (`POST /collections/{c}/snapshots`) | `.snapshot` file |
| mlflow | `pg_dump` (server mode) or volume tar (sqlite dev) | dump/tar |
| filesystem items | `cp -a` + sha256 manifest | directory tree |

Scripts: `scripts/backup.sh`, `scripts/restore.sh`. Integrity/versioning/
retention/verification logic: `digital_twin/api/backup_recovery.py`
(unit-tested, synthetic data only).

## Recovery objectives (dev/synthetic tier)

- **RPO**: ≤24h for dev DBs (manual/scheduled backup), ≤1h acceptable for
  research artifacts if scripted nightly.
- **RTO**: filesystem restores measured in ms–s (see validation below);
  DB restores depend on dump size — dev DBs expected <5 min.
- These are targets for the dev tier, NOT production SLAs.

## Safety rules (enforced)

1. **No automatic overwrite** — `restore_backup()` requires `approve=True`;
   `restore.sh` requires `APPROVE=1` and refuses non-empty targets.
2. Restores go to **isolated directories/services** (`*_RESTORE` env vars
   point at throwaway targets); cutover to live services is a separate
   human decision.
3. Integrity verification runs BEFORE restore (hash manifest) and AFTER
   (re-hash restored payloads).
4. **No plaintext credentials in manifests** — conn strings resolved from
   env at runtime only; manifest records `credentials: none`.
5. Retention pruning deletes only inside `backup_root`, scoped by
   per-item `retention_days` (min across set).

## Encryption & access control

- `encryption_required: true` items (postgres, qdrant, mlflow, models)
  MUST be encrypted before leaving the dev machine (age/gpg or encrypted
  volume). Backups at rest are currently **plaintext** — documented gap.
- Access: `backup_root` should be user-readable only (`chmod 700`);
  off-site copies require approved destination + encryption.
- No secrets in `backup.yaml` — env var names only.

## Retention limits

Per-item `retention_days` in `backup.yaml` (7–365d). `apply_retention()`
enforces min-of-set; no garbage collection of live data — backups only.
Capacity guard: `min_free_space_gb: 2` policy (enforced by operator;
script warns via `df` check — see backup.sh header note).

## Validation performed (synthetic only)

`digital_twin/tests/test_backup_recovery.py` — 7 tests, all passing:
- backup creation + manifest hashes
- integrity verification detects tampering
- approval gate refuses unapproved restore
- non-empty target refused without `allow_overwrite`
- isolated restore + post-restore integrity pass
- RTO measured (<1s for small synthetic sets)
- retention pruning removes expired sets only
- manifest contains no credentials

Actual `backup.sh`/`restore.sh` runs against live dev services: **not
performed** (no Docker/services running) — syntax reviewed only.

## Known limitations

- No scheduled/automated backups — run manually or wire cron (human decision).
- Encryption-at-rest not implemented — flagged per-item, pending approval.
- Qdrant/Redis/MLflow restore paths are script-level, not integration-tested.
- No off-site replication; single-machine backups only.
- `digital_twin/configs` and `synthetic_data/exports` paths may not exist
  yet — script skips missing sources gracefully.
