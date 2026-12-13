# Release operations — SentinelAI X

Controlled continuous delivery pipeline (`.github/workflows/cd.yml`).

**Phase 7 status: this pipeline produces release *candidates* and evidence.
It is not a production release system and must not be represented as one.**
Production deployment, package publishing and GitHub release creation are
all manual, approval-gated, and unimplemented by default.

## Environments (conceptual)

| Environment | Purpose | Configuration | Deployment |
|---|---|---|---|
| `development` | local/inner-loop | `infrastructure/docker/docker-compose.dev.yml` | manual, developer machines |
| `testing` | CI validation | `infrastructure/docker/docker-compose.test.yml` | CI jobs only |
| `staging` | pre-release verification | `infrastructure/docker/docker-compose.prod.yml` (staging-oriented profile) | approval-gated job; no automatic deploy |
| `production-reference` | reference deployment spec | `infrastructure/kubernetes/` manifests + compose.prod.yml | **reference only — never deployed by CI** |

Environment protection rules (required reviewers, wait timers, deployment
branches) must be configured in GitHub repo settings → Environments. The
workflow declares `environment:` on the approval job so GitHub pauses for
human review **only when those protections exist**; until then the job
runs unattended and the report says so.

## Pipeline stages

| # | Stage | Job | Status |
|---|---|---|---|
| 1 | Manual release initiation | `workflow_dispatch` (version + environment inputs) or `v*` tag push | implemented |
| 2 | Approved version validation | `release-initiation` — semver regex, env allowlist, tag-collision check | implemented (static) |
| 3 | Quality gate verification | `preflight-quality-gates` — queries the Checks API for successful `code-quality.yml`, `ci.yml`, `security-scan.yml`, `dependency-check.yml` runs on the exact SHA | implemented; **blocked until those workflows have run on the release commit** |
| 4 | Test result verification | covered by (3) — test workflows are required check runs | implemented via check-run verification |
| 5 | Dependency security report verification | `security-evidence` re-runs `tests/secret_scanning` + `tests/supply_chain` contract suites fresh | implemented |
| 6 | Secret scanning verification | same job — detect-secrets scan of HEAD tree | implemented |
| 7 | Backend build validation | `build-images` matrix — `backend/Dockerfile` + Trivy HIGH/CRITICAL gate | implemented; **untested locally (no docker daemon)** |
| 8 | Frontend production build validation | `build-images` matrix — `frontend/Dockerfile` | implemented; untested locally |
| 9 | Container image build validation | all six service Dockerfiles in matrix | implemented; untested locally |
| 10 | SBOM generation | `sbom` — CycloneDX via `tests/supply_chain/sbom.py` | implemented |
| 11 | Artifact integrity metadata | `release-package` — sha256 of every packaged file in `manifest.json` | implemented |
| 12 | Release artifact packaging | `release-artifacts.tar.gz` + per-file checksums | implemented |
| 13 | Release notes preparation | `RELEASE_NOTES.md` drafted from the CHANGELOG section | implemented (draft — human edits before any publication) |
| 14 | Changelog validation | `changelog-validation` — requires `## <version>` heading with content | implemented |
| 15 | Deployment config validation | `deploy-config-validation` — YAML parse of compose/k8s manifests + env→config mapping | implemented |
| 16 | Release candidate identification | `release-manifest.json` (`rc_id = version@sha`) | implemented |
| 17 | Human approval requirements | `release-approval` job on `environment:` + `publish` input; GitHub required-reviewers pause | implemented structurally; **effective only once environments are configured with protection rules** |
| 18 | Rollback documentation | `ROLLBACK.md` generated into every package + this doc | implemented |
| 19 | Publication interfaces | `publication-plan.md` — exact commands a human would run; **no push/release/create implemented** | interface only — awaiting credentials + approval |
| 20 | Release status reporting | `release-status` — per-stage PASSED/FAILED/BLOCKED/NOT_RUN table | implemented |

## Approval gates

- `release-approval` is the only job touching a protected `environment:`.
  Sensitive operations (image push to GHCR, GitHub Release creation,
  staging deploy) require: (a) `vars.GHCR_PUBLISH == 'true'`,
  (b) registry credentials provisioned by a human, (c) environment
  required-reviewer approval, (d) explicit `publish: true` dispatch input.
- Nothing in this workflow runs `docker push`, `gh release create`, or
  any deploy command. `permissions:` grants `contents: read` +
  `actions: read` only — no `packages: write`, no `id-token: write`.

## Rollback

`ROLLBACK.md` (generated per release) covers: redeploy previous image
tag/digest, compose profile rollback, Alembic migration reversal
cautions (test `alembic downgrade` on staging copy first — never on
production data), and verification steps. Database backups are an
operator responsibility; CI does not manage them.

## Awaiting Phase 8 / integration

- Live deployment to any environment (needs integrated services +
  environment protection rules + credentials).
- Actual GHCR push / GitHub Release publication (needs `packages: write`,
  `GHCR_PUBLISH`, tokens — deliberately not granted).
- SBOM *tool*-verified generation (current SBOM is script-generated
  CycloneDX; trivy/syft integration is a follow-up).
- Phase-7 milestone ≠ production release: acceptance workflows ACC-01..18
  and integrated contract checks remain NOT_RUN.
