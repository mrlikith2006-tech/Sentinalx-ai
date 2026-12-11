# SentinelAI X — QA tooling dependency assessment (Phase 7)

Verified 2026-12-11 against this repository and the local toolchain.
"Available" = confirmed on this host or installable in CI; licensing noted
where it affects adoption.

## 1. Python toolchain

| Tool | License | Status | Notes |
|---|---|---|---|
| Python 3.12 | PSF | Target runtime; `py -3.12` = 3.12.10 on host; `python` = 3.11.9 | Project rule targets 3.12; several phase suites were verified on 3.11 — CI 3.12 job is authoritative |
| pytest 8.4.2 | MIT | Installed | Async mode configured in `pytest.ini` (`asyncio_mode = auto`) |
| pytest-asyncio | MIT (Apache-2.0 historically; verify pin) | Implied by asyncio_mode; confirm in each service's test requirements | Needed explicitly in CI per-service installs |
| pytest-cov | MIT | Coverage used by all owner reports | Add to backend `requirements-test.txt` consumers; per-service job installs |
| Hypothesis | MPL-2.0 | Not currently used | Adopt for cross-cutting invariants (bounds, deny-before-dispatch); opt-in per test, deterministic seeds via `derandomize` or recorded examples in CI |
| HTTPX | BSD-3 | `httpx==0.28.1` pinned in backend + security | Used for ASGI transport tests |
| Ruff | MIT | `ruff` on PATH; per-service `ruff.toml` exists for digital_twin | Phase 3 reports ~93 findings — gate is per-owner scoped |
| Mypy / Pyright | MIT | `mypy` NOT on PATH; `.mypy_cache` exists; Phase 5 reports mypy clean for `digital_twin/` | Baseline per service; do not gate the whole repo on one run |
| Bandit | Apache-2.0 | Not installed locally | CI-installed; severity gate: high/critical fail, medium triage |
| pip-audit | Apache-2.0 | Not installed locally (Phase 3 reported it absent) | CI-installed; run per requirements manifest, not one merged env |
| Gitleaks | MIT | Not installed locally | CI-installed; full-history scan on `main`, PR diff scan otherwise |

## 2. Frontend toolchain (verified in `frontend/package.json`)

| Tool | Version | License | Notes |
|---|---|---|---|
| Node | 24.16.0 (host) | — | `actions/setup-node` node-version 24 in CI |
| npm | 11.13.0 | — | `npm ci` against committed `package-lock.json` |
| Vitest | — | — | **Not used.** Frontend tests run on `node --test` + tsconfig.test.json compile; do not introduce Vitest without owner agreement |
| React Testing Library | 16.3.3 | MIT | In use |
| Playwright | playwright-core 1.65.2 | Apache-2.0 | Browser binaries via `npx playwright install`; fixture servers on loopback only |
| axe-core | 4.14.1 | MPL-2.0 (MPL — fine as devDependency) | In use |
| ESLint + typescript-eslint | 10.16.0 / 8.75.0 | MIT | In use |
| Prettier | 3.10.2 | MIT | In use |

## 3. CI/CD and scanning

| Tool | License | GitHub plan constraint | Disposition |
|---|---|---|---|
| GitHub Actions | — | Free for public repos; private repos consume minutes | All workflows use `ubuntu-24.04`; pin actions to major tags or SHAs per repo policy |
| Dependabot | — | All plans | `.github/dependabot.yml` covers pip (per manifest dir), npm (`frontend/`), docker (`*/Dockerfile`), github-actions |
| CodeQL | MIT action; analysis free for public repos | **Private repos require GitHub Advanced Security (GHAS)** | Workflow included but gated: runs only if the repository plan supports it; otherwise the job reports SKIPPED with reason — never fake-passes. Confirm plan before enabling |
| Trivy | Apache-2.0 | None (binary in CI) | Filesystem + image scanning; `aquasecurity/trivy-action` |
| Lighthouse | Apache-2.0 | None | Frontend perf suite already measures LCP/CLS/INP via custom harness; Lighthouse CI optional later — do not block Phase 7 exit on it |
| Docker / Compose | Apache-2.0 | Runner-provided | Enables the BLOCKED Phase 5 checks (image build, compose config, nginx -t) |

## 4. Per-service dependency risks (feed into CI design)

- **Intentional version skew is real:** `backend/requirements.txt` pins
  `fastapi==0.128.8`; `digital_twin/requirements.txt` pins
  `fastapi==0.162.7` + `starlette==1.3.1`. CI installs per service in
  isolated jobs. A unified environment would produce false conflicts.
- **Phase 4 flagged:** Pillow 12.1.1 has published CVEs (fix ≥12.2.0/13.x);
  environment pip-audit reported ~310 findings mostly outside Phase 4
  ownership. pip-audit runs per manifest so ownership of findings is clear.
- **Optional deps degrade gracefully:** `pyarrow` (parquet export),
  `simpy` (SimPy engine), `torch`+CUDA (GPU arm), `psutil` (richer
  benchmarks), spaCy/Presidio/Tesseract (NER/OCR ports), Qdrant grpc.
  Tests must skip-with-reason, matching existing owner behavior.
- **`ml_engine` heavy deps:** torch, scikit-learn, skops, scipy — CI job
  needs adequate runner resources; transformer tests may be slow. Consider
  `-m "not slow"` markers only if owners adopt them; otherwise accept runtime.
- **Root manifests are mostly empty placeholders** (`requirements.txt`,
  `pyproject.toml`, `Makefile`, `docker-compose.yml` at root are 0 bytes or
  stubs owned by Codex/Cline). Dependabot ignores empty manifests gracefully;
  workflows reference per-service manifests only.

## 5. Tool availability summary

| Capability | Local host | CI (planned) |
|---|---|---|
| Python 3.12 | Yes (`py -3.12`) | Yes (`setup-python`) |
| pytest ecosystem | Yes (3.11 env) | Yes (3.12 env, per-service installs) |
| Node 24 + browsers | Node yes; Playwright browsers partially (Phase 6 ran them) | Yes (`playwright install`) |
| Docker daemon | **No** | Yes (ubuntu runner) |
| Postgres/Redis | Local Postgres 16.2 reported in Phase 1; Redis unverified | Service containers |
| Scanners (bandit/pip-audit/gitleaks/trivy) | Not installed | CI-installed |
| CodeQL | — | Plan-dependent; gated |

## 6. Licensing screen

All proposed tools are permissive (MIT/Apache-2.0/BSD) or free SaaS
(GitHub Actions/Dependabot). MPL-2.0 tools (Hypothesis, axe-core) are used
as unmodified libraries/devDependencies — no copyleft contamination of
repository code. No AGPL/GPL tooling is introduced.
