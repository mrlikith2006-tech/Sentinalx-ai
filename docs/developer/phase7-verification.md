# Phase 7 local verification record

**Date:** 2026-12-11 · **Branch:** `feature/quality-assurance` · **Host:** Windows 11 (10.0.26300), Python 3.11.9 (`python`), Python 3.12.10 available via `py -3.12`, Node 24.16.0, no Docker daemon, no git remote configured.

Only checks actually executed are listed. CI has not run (no remote); all
workflow YAML was statically validated by parsing.

## Executed checks

| Check | Command | Result |
|---|---|---|
| Acceptance suite | `python -m pytest tests/ -q` | **71 passed, 1 failed, 1 skipped** in ~25 s (after framework restructure; earlier flat layout: 32/1/0) |
| └ contract freeze (v1 validator) | `python -m backend.contracts.v1.validate --candidate` | PASS — "24 synthetic exchanges and three wire exports validated" |
| └ release contract manifest | `python -m backend.verification.release_contracts` | **FAIL** — frozen manifest drift (see below) |
| └ repo config / secret hygiene | inside `tests/` | PASS — manifests bounded, all YAML parses, no credential patterns (AWS docs example key exempted) |
| └ infra presence | inside `tests/` | PASS — owner test dirs collect; `.github/` populated |
| Workflow YAML validity | `yaml.safe_load_all` over `.github/**/*.yml` | PASS — 10 files parse |
| Owner suite collectability (via tests/) | `pytest <dir> --collect-only` | backend 108, security 173, knowledge_security 321, ml_engine ~350, digital_twin 138 collected |

## Framework verification (centralized tests/ layout)

- `tests/pytest.ini` confirmed active for anything under `tests/` (asyncio
  auto mode executed a bare `async def` test; `faulthandler_timeout=300`).
- Marker taxonomy registered via `conftest.pytest_configure`; `-m`
  selection verified (`-m "unit or contract"` collected 62/72).
- Autouse production guard verified: `SENTINEL_ENVIRONMENT=production` and
  non-loopback `SENTINEL_*_URL` values raise `AssertionError`.
- `tests/reports/latest-run.json` generated each run (gitignored).
- One environment fix during bring-up: `SENTINEL_ENVIRONMENT` default is
  `testing` (not `test`) because `backend.config.Settings` validates the
  literal and subprocesses inherit the variable.
- `pytest-xdist` is documented but not installed locally; CI installs it.

## The one failing check — real finding, not a test defect

`backend/verification/release_contracts.py` exits 1:
`Frozen contract content or file membership changed`.

Drift vs `backend/contracts/v1/freeze.json` (28 hashed files):

- **10 files added after freeze:** `PHASE_1`–`PHASE_6_COMPLETION_REPORT.md`,
  `handoff_phase5_{claude_code,copilot,opencode}.md`, `twin_api_integration.md`
- **5 files content-changed:** `phase_02_devin.md`, `phase_03_deepseek.md`,
  `phase_04_qwen.md`, `phase_05_cline.md`, `phase_06_opencode.md`

The Phase 1 checker was explicitly designed to permit exactly one added
report. Phases 2–6 added nine more handoff documents and amended five
handoff specs without a freeze-manifest amendment. Contract surface is
Codex-owned; Phase 7 reports the drift and does not modify frozen files.
The test fails with full drift detail on every run until resolved.

## Not executed (recorded as not-run, not passed)

- Any CI workflow run — no git remote exists; workflows are statically validated only.
- Docker-dependent checks (image builds, compose config, nginx -t) — no daemon on host; `cd.yml`/`security-scan.yml` trivy jobs cover this in CI.
- Python 3.12 test runs — suites were smoke-collected on 3.11; the 3.12 job is authoritative.
- Full owner suite *execution* (not just collection) — owner suites run in CI; collection was verified to catch import breakage.
- Frontend `npm` gates — node_modules present from Phase 6; not re-run here (owner evidence stands; CI reproduces).
