# Infrastructure QA Evidence — Phase 5 (GitHub Copilot)

Date: infrastructure/configuration validation pass over `infrastructure/` and
all service `Dockerfile`s. Branch: `feature/quality-assurance`.

## Scope and method

**Static validation only.** No Docker daemon, `docker compose`, `nginx`,
`kubectl`, or cluster exists on this host, so no image was built, no compose
file was executed, and no manifest was applied. Validation consists of:

- YAML parsing of every compose/k8s/monitoring/backup config (PyYAML).
- Textual/AST-style analysis of all six service Dockerfiles and `nginx.conf`.
- `bash -n` syntax checks on all shell scripts (Git Bash; the Windows `bash`
  on PATH is the WSL stub and is explicitly excluded by the test harness).
- JSON validation of Grafana dashboard models.
- Cross-file consistency checks (depends_on targets, network/volume refs,
  env-var references, route↔upstream mapping).

**This does not prove system integration.** Config validation cannot
demonstrate that services start together, that probes return 200, or that
network policies behave as written. Final multi-service startup verification
is assigned to **Claude Code** per tasking.

## Test inventory (169 tests + 1 skip + 9 invariants)

| Suite | Tests | Covers |
|---|---|---|
| `tests/infrastructure/test_dockerfiles_qa.py` | ~45 | FROM presence, base-image pinning (tag/digest; multi-stage refs exempt), non-root USER, HEALTHCHECK, no remote ADD/privileged, no embedded credentials, CMD/ENTRYPOINT, hash-locked backend deps, twin multi-stage, frontend node user + dockerignore |
| `tests/infrastructure/test_compose_qa.py` | ~30 | YAML parse, service/network/volume/depends_on referential integrity, no privileged/host network, data services never host-published, loopback-only binds, prod `${VAR}` secrets, internal networks, dev/test/prod separation, GPU + stub + monitoring profile gating, prod resource limits + hardening anchor |
| `tests/infrastructure/test_nginx_qa.py` | ~30 | core directives, upstream↔compose service mapping, approved routes only (`/`, `/api/`, `/api/v1/ws`, `/healthz`, `/api/v1/health/`, `/twin/`), deny-by-absence for metrics/admin/monitoring/DB ports, security headers, `server_tokens off`, rate/conn limits, body-size cap, correlation-ID forwarding, auth-material-free access log, safe error pages, TLS guidance commented |
| `tests/infrastructure/test_kubernetes_qa.py` | ~25 | multi-doc parse, runAsNonRoot + seccomp + drop-ALL + no privilege escalation, resource requests+limits on every container, probes, secretKeyRef-only secrets, no Secret manifests in VCS, ConfigMap key hygiene, ClusterIP-only services, default-deny NetworkPolicy + DNS egress + empty data-tier egress, optional ingress scoping, documented owner-deployment gaps |
| `tests/infrastructure/test_monitoring_qa.py` | ~25 | Prometheus scrape jobs/intervals/internal targets, alert rules reference defined jobs, bounded record names, no sensitive labels, Alertmanager localhost-webhook-only receivers (no SMTP/external), inhibition + grouping, Grafana provisioning validity, 4 dashboard JSON models, MLflow compose internal-only + env-interpolated secrets + limits |
| `tests/infrastructure/test_backup_and_scripts_qa.py` | ~20 | `bash -n` on all `.sh` (WSL-stub-safe bash resolution), `.sh`/`.ps1` pairing, APPROVE=1 restore gate, non-empty-target refusal, isolated-restore design, typed PURGE gate, cleanup dry-run default, backup.yaml inventory/policy, RECOVERY.md safety coverage, credential-literal scan, no destructive rm patterns, compose-file parity across script pairs |
| `tests/security_regression/test_infrastructure_invariants.py` | 9 | INV-INFRA-1..9 below — **all pass** |

Shared helpers: `tests/fixtures/infra.py`.

## Invariants verified (INV-INFRA-1..9)

1. **Data services never host-published** — postgres/redis/qdrant/mlflow have
   no `ports:` in any compose file.
2. **NGINX proxies only to approved upstreams** — every `proxy_pass` targets
   `frontend_app`, `backend_api`, or `twin_api`.
3. **K8s services ClusterIP only** — no NodePort/LoadBalancer.
4. **No privileged containers** — compose and k8s.
5. **Non-root execution** — every non-empty Dockerfile sets non-root USER;
   every k8s workload `runAsNonRoot: true`.
6. **No secret literals in prod/k8s** — `${VAR}` interpolation and
   `secretKeyRef` only; no `Secret` manifests in VCS.
7. **Monitoring labels bounded** — no request IDs, prompts, PII, tokens in
   Prometheus rules (comment lines excluded).
8. **Destructive ops require approval** — `APPROVE=1` restore gate, typed
   `PURGE` confirmation, cleanup dry-run, `backup.yaml` policy flag.
9. **Optional configs profile-gated** — GPU, monitoring, and owner-stub
   services are opt-in profiles, never default.

## Confirmed gaps / defects (owner-attributed)

| ID | Severity | Finding | Owner |
|---|---|---|---|
| D-INFRA-1 | Medium | `security/Dockerfile` and `knowledge_security/Dockerfile` are **0-byte stubs**; root `docker-compose.yml` is an untracked 0-byte file. compose references them under `phase2`/`phase4` profiles so default `up` still works, but those profiles cannot build. | Devin, Qwen |
| D-INFRA-2 | Low | `ml_engine/Dockerfile` has no HEALTHCHECK — it is a batch `ENTRYPOINT` preprocessing image, not a long-running service, so this is arguably N/A; documented for completeness. | DeepSeek |
| D-INFRA-3 | Low | `docker-compose.prod.yml` `ml_engine_gpu` declares an nvidia device reservation but **no cpu/memory limits** — the only prod service without a memory cap. | Cline |

## Non-blocking observations

- Dev/test literal credentials (`sentinel`, `test`, `admin-dev`) are
  documented throwaway values confined to dev/test compose; prod uses
  `${VAR}` only. Verified by scan.
- Prometheus scrape config references `postgres-exporter`, `redis-exporter`,
  and `cadvisor` targets that have **no compose services defined** — those
  jobs will report `up=0` until sidecars are added at integration. Alerts on
  `pg_up`/`redis_up` depend on exporter metrics that don't exist yet.
- NGINX TLS server block is intentionally commented (dev HTTP on localhost);
  prod TLS is a documented deployment decision.
- Backup encryption-at-rest is a documented gap in `RECOVERY.md`
  (`encryption_required: true` items are plaintext at rest today).
- Grafana dashboard provisioning sets `allowUiUpdates: false`
  (code-managed) — consistent with repo-as-source-of-truth.
- `frontend/Dockerfile.dockerignore` correctly excludes `**/.env*` and
  `**/.npmrc` from the build context.

## Verification results

- `pytest tests/infrastructure tests/security_regression/test_infrastructure_invariants.py`
  → **169 passed, 1 skipped** (ml_engine healthcheck exemption).
- `pytest tests/` → **1818 passed, 2 skipped, 8 xfailed, 1 failed** — the only
  failure is the intentional R-09 frozen-contract drift (Codex-owned),
  unchanged by this work.
- `ruff check tests/` → clean.
- `bash -n` → all 8 shell scripts pass (backup + restore + 6 ops scripts).

## Limitations (honest status)

- **No builds**: Dockerfiles are statically validated only; `docker build`
  never ran. Shell-form vs exec-form, base-image pullability, and
  `pip install --require-hashes` resolution are unverified.
- **No `docker compose config`**: schema validation is via PyYAML + manual
  referential checks, not the Compose Specification validator.
- **No `nginx -t`**: directive correctness is textual; nginx binary absent.
- **No K8s dry-run/apply**: manifests are YAML-validated only.
- **No runtime probes**: healthcheck commands were not executed.
- **PS1 scripts**: verified for pairing/parity markers only; not executed
  (PowerShell syntax check not automated).
- Multi-service startup verification is explicitly deferred to **Claude
  Code** (integration owner).
