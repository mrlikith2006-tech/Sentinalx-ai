# Dependency management

Automated dependency update and validation policy for SentinelAI X.

## Components

| Component | Path | Role |
|---|---|---|
| Dependabot config | `.github/dependabot.yml` | Ecosystem coverage, schedules, grouping, ignore rules |
| Dependency check workflow | `.github/workflows/dependency-check.yml` | Manifest resolution, lockfile integrity, inventory/vulnerability/license reporting on dependency-touching PRs, weekly schedule, manual dispatch |
| Contract tests | `tests/dependency_management/test_dependency_management.py` | Static verification that the Dependabot config stays complete and bounded |
| Report generator | `tests/dependency_management/report.py` | Renders `results/dependency-report.md` + `dependency-summary.json` from the static supply-chain inventory |

## Ecosystem coverage

| Ecosystem | Directories | Schedule | Grouping |
|---|---|---|---|
| pip | `/`, `/backend`, `/security`, `/ml_engine`, `/knowledge_security`, `/digital_twin` | weekly, Monday | `python-minor-patch` (minor+patch), `python-major` (major) |
| npm | `/frontend` | weekly, Monday | `npm-minor-patch`, `npm-major` |
| docker | all six Dockerfile directories | weekly, Monday | `docker-all` (one PR per service) |
| github-actions | `/` | weekly, Monday | `github-actions-all` |

All entries use a `cooldown` (7 days; 14 for `ml_engine`) so freshly
published versions are not proposed immediately, and bounded
`open-pull-requests-limit` values (3–5) to limit noise.

## Update policies

- **Patch / minor**: grouped into a single PR per ecosystem per week.
  Must pass `dependency-check.yml` (manifest resolution, lockfile
  integrity) plus the standard test workflows before merge.
- **Major**: grouped into a separate PR labelled by ecosystem. Requires
  explicit compatibility review by the owning agent — Dependabot PRs are
  never auto-merged and never merged to silence a scanner warning.
- **Security updates**: delivered by Dependabot independently of version
  update rules (`ignore` conditions do not suppress security updates).
  They follow the same review path; dispositions are recorded in
  `tests/supply_chain/exceptions.yaml` where a documented exception is
  approved.
- **Experimental ML / GPU-adjacent dependencies** (`ml_engine`
  transformer and graph manifests): `torch`, `transformers`,
  `torch_geometric`, and `scikit-learn`/`sklearn` semver-major updates
  are ignored in Dependabot. Majors are applied manually after the ML
  owner verifies training/inference compatibility. The transformer
  manifest intentionally leaves `torch` unpinned (CPU wheel chosen per
  host) — Dependabot cannot manage that pin and none is implied.
- **Infrastructure dependencies** (Docker base images): grouped per
  service, weekly. Base images remain mutable tags; digest pinning is
  tracked as a supply-chain hardening item, not automated here.
- **GitHub Actions**: tag references are kept current weekly. The repo
  currently has 0/64 SHA-pinned `uses:` refs; migrating to SHA pins is a
  manual hardening task documented in the supply-chain report.

## What `dependency-check.yml` verifies

- `dependabot.yml` parses and satisfies the contract tests (ecosystem and
  directory coverage, schedules, labels, cooldowns, groups, bounded PR
  limits, no auto-merge keys).
- Every `requirements*.txt` still resolves (`pip install --dry-run`) and
  contains no floating `latest`/`*` specs.
- `frontend/package-lock.json` is consistent with `package.json`
  (`npm ci --dry-run`).
- Static inventory report: Python pinning posture, npm direct/transitive
  counts, Docker base images and digest status, GitHub Actions pin
  statistics, npm license histogram.
- Vulnerability assessment (pip-audit per manifest + `npm audit`) is run
  as an **advisory** job with JSON artifacts — blocking decisions belong
  to `security-scan.yml`'s `security-gate`, which owns exception
  handling. Known findings (starlette, pytest, skops — see
  `dependency-security-report.md`) are reported, not suppressed.

## Compatibility validation for dependency PRs

Any Dependabot PR touching manifests must show, before merge:

1. Green `dependency-check.yml` and `ci.yml` quality-gate jobs.
2. The owning service's test workflow (`backend-tests.yml`,
   `python-services-tests.yml`, `frontend-tests.yml`) green.
3. For `ml_engine` dependency changes: ML smoke tests plus owner sign-off
   in the PR; transformer/GPU-adjacent bumps additionally require the
   experiment-reproducibility check described in `ml_engine/docs/`.
4. License review when a new direct dependency is added (license
   histogram is in the dependency report artifact).

## Unsupported ecosystems / limitations

- **Poetry/Pipenv/uv**: not used; all Python deps are plain
  `requirements*.txt`.
- **Private registries**: no private package indexes are configured;
  if one is added, Dependabot `registries:` support and CI
  `pip config`/`npmrc` credentials must be configured first.
- **GitHub plan**: Dependabot version/security updates and grouped
  updates require GitHub's dependency graph and security features,
  available on private repos only with GitHub Advanced Security for
  *security updates* — version updates work regardless. CodeQL (a
  separate feature) remains gated on `vars.ENABLE_CODEQL`.
- **Verification status**: the Dependabot configuration is validated
  statically by contract tests. Whether Dependabot actually opens update
  PRs can only be confirmed from the repository's **Insights →
  Dependency graph → Dependabot** page after the config lands on the
  default branch — it has not been executed from this environment and
  is not claimed to be operational.
