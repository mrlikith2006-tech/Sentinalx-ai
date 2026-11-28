# Persistence contract v1

The gateway owns migration history and writes to the following PostgreSQL tables. Service owners exchange opaque UUID references and versioned metadata through gateway adapters. An organization ID must come from a verified identity context or an explicitly scoped maintenance job. The repository expects that trusted ID when opening a transaction.

| Table | Meaning and upstream owner |
|---|---|
| organizations, users | Gateway organization registry and opaque identity subject references. Devin owns identity verification and user lifecycle. |
| agent_refs, agent_sessions | References to Devin's agent and session records. Sessions link an agent and user. |
| policy_refs, approval_refs, audit_refs | Devin owns policy contents, approval decisions and integrity evidence. The gateway stores external IDs and policy versions. |
| security_events | Gateway observation linked to an agent session, a policy version and a correlated request. |
| model_metadata, risk_assessments | ML owner supplies model reference, version and a score from 0 to 1 for a recorded event. |
| service_health | A service contributes a status observation with its service alias. Redis may cache a status by organization and record ID. |
| research_experiments, benchmark_results | Research and twin owners supply experiment and dataset identifiers and finite numerical measurements with metric and unit. |

IDs and external references are UUIDs. created_at uses PostgreSQL timestamptz and connections use UTC. Labels must be controlled service aliases, metric names, event kinds or versions. Keep user content, credential material, raw evidence and dataset contents in their respective systems. Changes to ownership, uniqueness or reference semantics require a new revision and a coordinated contract update.

## Deployment and operations

Set SENTINEL_DATABASE_URL through the environment to a postgresql+asyncpg connection URL. Run `python -m alembic -c backend/alembic.ini upgrade head` from the repository root with the migration owner's credentials. Run the gateway with a separate non-owner, non-superuser role without BYPASSRLS or role inheritance from a privileged role. Grant schema USAGE, SELECT on alembic_version and SELECT/INSERT on the metadata tables it needs. Grant DELETE on service_health and benchmark_results only to the retention worker. Provision organizations separately. The database administrator manages roles and grants.

A transaction scopes PostgreSQL's row security setting locally and commits on successful exit or rolls back on exception. Composite foreign keys prevent cross-organization references. RLS relies on the gateway supplying a verified organization. Access to arbitrary SQL under the gateway role is privileged.

```python
async with database.transaction(verified_organization_id) as repo:
    observations = await repo.recent(ServiceHealth)
```

SENTINEL_POOL_SIZE bounds connections per worker (default 5). /health/ready checks migration revision with a four-second deadline. PostgreSQL is required in production. Set SENTINEL_REDIS_URL to enable the optional async health cache and SENTINEL_CACHE_TTL_SECONDS for expiry (default 60 seconds). A cache miss or Redis error should fall back to the PostgreSQL repository. Never cache access decisions here.

Run `python -m backend.database.seed` against an isolated development database after migration. The fixed synthetic fixture can be applied repeatedly. A scheduled maintenance caller can invoke `await repo.expire_metrics(settings.metric_retention_days)` once per organization. SENTINEL_METRIC_RETENTION_DAYS defaults to 90. Security and reference records are preserved pending owner-defined retention periods and legal holds.

With PostgreSQL initdb and pg_ctl on PATH, run `python -m pytest backend/tests`. The database test creates a fresh cluster on loopback, upgrades, downgrades and re-upgrades it, checks metadata drift, exercises tenant constraints and rolls back a transaction. It never uses an existing database.

The event_outbox table records one publication intent per security event. Revision 0002 installs an insert trigger so both records commit atomically. Writers need INSERT permission on event_outbox. A future relay can consume pending rows per organization, publish the stable event ID, then set published_at. Consumers deduplicate on that ID. Broker selection and relay deployment remain with integration. Cached health observations may survive retention cleanup until their short TTL expires.

For the next schema change use python -m alembic -c backend/alembic.ini revision --autogenerate -m "description", review the generated DDL including RLS and triggers, and update the expected revision in Database.healthy.
