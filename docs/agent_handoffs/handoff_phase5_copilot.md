# Phase 5 → GitHub Copilot handoff: testing & acceptance requirements

Owner of `tests/`, `.github/workflows/`, quality gates. Do NOT weaken
checks; do NOT add product features. Everything below is Phase-5-owned
surface — write tests against contracts, not internals where possible.

## Simulation testing

- Lifecycle: create→config→agents→start→pause→resume→cancel happy path;
  illegal transitions → 409 `TwinError`; cross-org → 404/403.
- Determinism: same seed+scenario ⇒ identical `reproducibility_hash`
  (see `exp15` result = 1.0).
- Events/results: pagination bounds (`limit≤200`), `has_more` correctness,
  result `report` populated after job completion.
- Job manager: timeout → `failed/job_timeout`; cancel propagates;
  semaphore bound (4 concurrent) — submit 6, assert queueing.

## Infrastructure configuration testing

- `docker-compose.{dev,test,prod}.yml`: YAML-valid; dev binds only
  127.0.0.1; internal services have NO host ports; prod uses `${VAR}`
  secrets (assert no literal passwords); profiles gate optional services.
- `nginx.conf`: routes only declared locations; no `/metrics`, `/admin`,
  DB ports exposed; WebSocket upgrade headers on `/api/v1/ws`.
- K8s manifests: `kubectl apply --dry-run=client` when cluster available;
  assert no privileged containers, no cluster-admin bindings.
- Monitoring: prometheus.yml job targets match service names; alerts.yml
  rule syntax (`promtool check rules`); grafana dashboard JSONs parse and
  reference only metrics emitted by `api/metrics.py`.

## Container validation

- `digital_twin/Dockerfile`: multi-stage, non-root uid 10001, HEALTHCHECK,
  pinned requirements; `docker build` + `docker run` smoke when daemon
  available (currently unavailable on dev host — mark pending).
- Other services' Dockerfiles are owner stubs — assert they are either
  implemented or documented, never silently empty in a release gate.

## Resource limit testing

- GenConfig bounds (orgs≤50 etc.) → 400 on violation.
- JobManager: 4 concurrent max; 300s timeout; benchmark profiles bounded
  (lightweight 50 req/10s).
- Compose prod: cpu/memory limits present per service.

## Reproducibility testing

- `ScenarioRunner` same seed → same hashes (exp15 contract).
- `SyntheticDataGenerator` same seed → same `content_sha256`.
- Benchmark `reproducibility_hash` stable for identical runs.

## Monitoring configuration testing

- `/metrics` output is valid Prometheus text 0.0.4 (parse it).
- Label cardinality bounded: no UUIDs/request-ids in metric labels.
- alerts.yml: 8 alert interfaces exist; ALERT_CATALOG.md lists 13 types —
  reconcile count or document mapping.

## Backup & recovery testing

- `backup_recovery.py`: tamper → verify fails; unapproved restore refused;
  non-empty target refused; post-restore integrity passes (7 tests exist).
- `backup.yaml` parses; every item has retention_days + encryption flag.
- Scripts are dry-run/approval-gated — assert `restore.sh` exits 2 without
  `APPROVE=1` (static check acceptable until shell test infra exists).

## Performance benchmark acceptance criteria

- Lightweight profile completes <15s; p95 reported; p99 only when n≥100
  (assert `p99_note` when absent).
- `error_rate` reported; `hardware` block present (gpu.available=false OK).
- No benchmark may exceed profile `max_requests`/`max_seconds`.
- Research eval export: all 15 experiments `error=null`, all metrics float
  (test exists: `test_research_eval.py`).

## Current suite status

`python -m pytest digital_twin/tests -q` → 137 passed, 1 skipped (parquet);
coverage 92% (`pytest --cov=digital_twin`); ruff clean; mypy clean for
`digital_twin/` files (errors remain in other owners' modules — not
Phase-5 scope). Verification details: `infrastructure/VERIFICATION.md`.
CI gate suggestion: run this plus `tests/` root suite; mark docker-dependent
checks `skipif` when daemon absent — never fake-pass them.
