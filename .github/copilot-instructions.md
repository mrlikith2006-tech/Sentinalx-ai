# Copilot instructions — SentinelAI X

Project-specific instructions for GitHub Copilot and any coding agent
working in this repository. **Read `AGENTS.md` first** — its ownership
boundaries and shared-contract rules override anything here. Handoff
documents live in `docs/agent_handoffs/` (`matrices_v1.md`,
`PHASE_*_COMPLETION_REPORT.md`, `phase_0*_*.md`); consult the relevant
one before touching a service area. Do not rely on phase-status claims
copied into this file — the handoff reports are authoritative.

## 1. Project purpose

SentinelAI X is a zero-trust AI security research platform: a gateway
that brokers inference requests through independent identity,
authorization, policy, approval, privacy, retrieval-security, ML-risk
and digital-twin components, with append-only audit evidence. It is a
research project, not a production product.

## 2. Research objectives

- Study adaptive/behavioral risk signals, graph intelligence, RAG
  security, privacy-preserving retrieval, multimodal validation,
  simulation (digital twin) and reproducible benchmarking.
- Produce verifiable, reproducible artifacts: hashed model registries,
  contract freezes, SBOMs, QA evidence reports.
- Keep every security experiment defensive, isolated and authorized.

## 3. System architecture

Gateway-only enforcement (ADR-001): all inference/tool intents pass the
backend gateway; no downstream service is an authorization authority.
Logical service boundaries with typed ports and named mocks where
implementations are absent (ADR-002). PostgreSQL authoritative for
durable state, Redis ephemeral only (ADR-003). Transactional outbox,
at-least-once events, idempotent consumers (ADR-004). Explicit
dependency workflow runner — LangGraph deferred (ADR-005). Security
service owns identity/policy/approvals/MCP/audit behind frozen ports
(ADR-007..010). Full detail: `docs/architecture/decisions.md`,
`docs/architecture/architecture_diagram.md`, `data_flow.md`.

## 4. Technology stack

Python 3.12 target (see §8 conflict note), FastAPI, Pydantic v2,
SQLAlchemy 2.x, PostgreSQL 16, Redis (ephemeral), Alembic, pytest +
pytest-asyncio, Ruff, mypy. Frontend: Next.js, TypeScript strict,
node:test + React Testing Library, Playwright (mock-mode only until
Phase 8). Tooling: pre-commit (ruff/ruff-format/prettier), Dependabot,
GitHub Actions, CycloneDX SBOM, detect-secrets, pip-audit, npm audit,
Trivy, gitleaks (CI).

## 5. Repository directory structure

```
backend/            gateway, contracts (contracts/v1 frozen), core, llm_providers
security/           identity, zero_trust, policies, approvals, mcp_gateway, audit
ml_engine/          inference, behavior, graph, multi_agent, training, models
knowledge_security/ privacy, rag_security, multimodal, vector_store, research
digital_twin/       simulations, sandbox, benchmarks
integration/        service registry, boundary adapters (Claude Code, Phase 8)
frontend/           Next.js app, tests (RTL, browser fixture/e2e)
infrastructure/    docker compose profiles, kubernetes manifests (reference)
tests/              cross-project acceptance suites per owner area
docs/               architecture/, developer/ (QA evidence), agent_handoffs/
.github/            workflows, dependabot, copilot-instructions.md
```

## 6. Development agent ownership

Eight agents; modify only your owned area (full table in `AGENTS.md`):
Codex `backend/` · Devin `security/` · DeepSeek `ml_engine/` · Qwen
`knowledge_security/` · Cline `digital_twin/`+`infrastructure/` ·
OpenCode `frontend/` · Copilot `tests/`+`.github/workflows/`+QA
evidence · **Claude Code `integration/` only — owns final system
integration**. Cross-module edits require an explicit recorded
ownership change; file mismatches with the owner, don't fix silently.

## 7. Coding conventions

snake_case modules/functions, PascalCase types, UPPER_SNAKE constants;
interfaces named by role (`RiskScorer`), implementations by
technology/mode (`HttpRiskScorer`, `MockRiskScorer`). UTC timestamps,
UUIDs, correlation/request IDs, stable error codes. Validate at
boundaries; never trust caller-supplied role/trust/tenant claims.
Async calls get explicit timeouts; retries only for idempotent ops;
no retry loops around authorization denials. No broad automated
rewrites; preserve directory structure and existing files.

## 8. Python quality requirements

`ruff check` clean for `tests/` (hard gate); service trees are
advisory-baselined per owner (see `docs/developer/code-quality-report.md`).
`ruff format` where configured; mypy per-area ratcheting. **Conflict
to resolve:** `AGENTS.md` targets Python 3.12 while `pyproject.toml`
ruff target is `py311` (matches the verified 3.11.9 interpreter) —
align one side via an ADR before relying on 3.12-only syntax.
Lint/format/type configs: `pyproject.toml`, per-service `ruff.toml`,
`.pre-commit-config.yaml`.

## 9. TypeScript quality requirements

`npm run typecheck` (strict), `npm run lint`, `npm run format:check`,
`npm run test`, `npm run test:coverage`, `npm run build` must pass in
`frontend/`. React Hooks/Next.js ESLint rules are a known gap —
recommendation recorded in the quality report; don't claim they run.
Verify scripts against `frontend/package.json` — never invent npm
commands.

## 10. API contract requirements

Frozen v1 surface: `backend/contracts/v1/` + index README. Versioned,
backward-compatible within a major; preserve `event_id`,
`occurred_at`, `schema_version`, `producer`, `correlation_id`,
`organization_id`. Breaking changes need a documented proposal +
approval from Codex and affected owners, then a new major version.
Contract freeze/breaking-change tests live in `tests/api_contract/`.

## 11. Test requirements

Add tests only when asked or required by a scoped task. Deterministic
synthetic fixtures; loopback/mock services only. Report only checks
that actually ran — skipped prerequisites are evidence of absence.
Never remove or weaken a failing test to get green CI; fix the defect
or record a strict xfail with owner + defect ID (e.g. D-MCP-1,
D-TWIN-1). Phase-8 `requires_integrated_system` tests stay gated until
Claude Code wires real services.

## 12. Security requirements

Fail closed for authorization; independent policy decisions; least
privilege; org isolation; session expiry; revocation; human approval
for sensitive tool intents; MCP tool authorization; append-only hash-
chained audit. Regression coverage: `tests/security_regression/`
(SR-01..SR-28) — all mandatory invariants must pass before release.
Secret scanning via detect-secrets (local) + gitleaks (CI). Dependency
findings tracked in `tests/supply_chain/exceptions.yaml` with owner +
expiry — never silently suppressed.

## 13. Privacy requirements

PII detection/redaction before logging or persistence; metadata-only
handling where classification requires; privacy fixtures use
obviously fictional values (`jane.doe@example.com`, `fx_live_...` test
strings are allowlisted synthetics). No real personal data in tests,
reports, notebooks, or artifacts — ever.

## 14. Independent authorization requirements

Model risk scores are signals, **never** authorization decisions.
Authorization comes only from the independent policy/identity path
through frozen ports. The gateway orchestrates; it does not grant.
Downstream services must not re-derive or bypass policy.

## 15. Model uncertainty handling

ML outputs carry confidence/uncertainty; low-confidence or stubbed
paths must be labelled, not smoothed over. `behavioral_analysis` and
other stubbed detectors are documented limitations — do not present
them as functional. Experiment reports record exact versions, seeds,
and artifact hashes (`ml_engine` registry verification, SR-19/20).

## 16. Synthetic data requirements

All tests, fixtures, demos and benchmarks use synthetic or
public-fixture data. No confidential, customer, or production data in
the repository, CI artifacts, reports, or notebooks.

## 17. Research reproducibility requirements

Pin experiment configs; record dataset/artifact/config SHA-256 in
registries; keep `configs/` and experiment manifests; benchmark runs
must be re-runnable from committed code + documented env. Never
fabricate or backfill experimental results — report what actually ran,
including failures.

## 18. Documentation requirements

Update docs with the code they describe (`docs/architecture/decisions.md`
for material decisions, handoff matrices for contract changes, QA
evidence reports for verification claims). Markdown must be accurate —
a doc claiming a pass that didn't run is a defect.

## 19. Dependency management requirements

Dependabot (`.github/dependabot.yml`) proposes grouped updates;
`dependency-check.yml` validates manifests/lockfiles; `security-scan.yml`
assesses vulnerabilities; `tests/supply_chain/` owns inventory, SBOM and
exceptions. Never auto-merge dependency PRs; majors for ML/GPU-adjacent
deps are manual; never upgrade majors just to silence a scanner; no
floating `latest`/`*` specs.

## 20. Git workflow requirements

Work on feature branches; conventional-style messages; don't push or
merge to `main` without approval; don't rewrite shared history; keep
commits scoped to owned areas. Pre-commit hooks (ruff/format/prettier)
are configured — fix, don't bypass.

## 21. Human approval requirements

Required for: merges to `main`, contract-breaking changes, dependency
majors, release candidates, any deployment, credential/secret handling,
and ownership-boundary changes. GitHub `environment:` protection rules
gate release/deploy jobs — they are effective only once configured in
repo settings.

## 22. Release quality requirements

`code-quality.yml` gates: syntax, lint, types, ESLint/Prettier,
dependency consistency, API contracts, mandatory security invariants,
per-component coverage (proposed targets: backend 85%, authorization
90%, ML 85%, knowledge 85%, privacy/retrieval 90%, twin 85%, frontend
85% — pending human approval). `cd.yml` produces release *candidates*
only — Phase 7 output is not a production release. Zero unresolved
critical security findings or application defects for release.

## 23. Final integration ownership

**Claude Code owns final system integration** (`integration/`:
registry, boundary adapters, version negotiation, wiring, compatibility
checks, integration smoke evidence). It does not implement missing
features, fix upstream internals, author research or CI policy, own
deployment, or change schemas/migrations. Report integration failures
to the owning agent with a synthetic reproducer.

## Mandatory rules — never

- Never fabricate experimental results, test results, or security
  findings.
- Never expose credentials or commit secrets; never use confidential
  data in fixtures.
- Never treat model risk scores as authorization.
- Never silently substitute mocks for real functionality — name the
  mock and its limits.
- Never remove failing tests just to pass CI.
- Never modify another agent's architecture or ownership area without
  recorded approval.
- Never perform unauthorized external/offensive security testing.
- Never automatically deploy to production or publish releases,
  images, or packages.
- Never merge into `main` without approval.

## Conflicts and stale guidance

If this file, `AGENTS.md`, or a handoff doc disagree, escalate via
`docs/architecture/decisions.md` — do not silently pick one. Known open
conflict: Python 3.12 target (AGENTS.md) vs `pyproject.toml` py311
ruff target (§8).
