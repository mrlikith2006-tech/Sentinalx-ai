# Copilot / agent instructions — SentinelAI X

This repository is developed by eight scoped agents. Read `AGENTS.md`
first — it defines ownership boundaries that override any local
convenience.

## Non-negotiables

- Modify only your owned area. Cross-module edits require an explicit
  ownership change recorded in `docs/architecture/decisions.md`.
- Frozen contracts live in `backend/contracts/` (v1 index:
  `backend/contracts/v1/README.md`). Breaking changes need the documented
  proposal + Codex and affected-owner approval.
- Python target is 3.12; FastAPI + Pydantic v2 + SQLAlchemy 2.x for backend
  services. UTC timestamps, UUIDs, correlation IDs, stable error codes.
- Never commit secrets, credentials, personal data, or real customer
  prompts. `.env.example` holds names/placeholders only.
- Missing dependencies get explicitly named mock/stub adapters with
  deterministic behavior — never implied production-ready.
- Fail closed for authorization; bounded timeouts for optional enrichments.
- Tests use synthetic data and loopback fixtures only.

## Verification commands

```bash
python -m pytest tests/ -q                                  # cross-project acceptance
python -m backend.contracts.v1.validate --candidate          # frozen contract gate
python -m backend.verification.release_contracts             # release manifest gate
python -m pytest backend/tests security/tests -q             # core + zero-trust suites
python -m pytest ml_engine/tests -q                          # ML suite (heavy deps)
python -m pytest knowledge_security/tests -q                 # knowledge security suite
python -m pytest digital_twin/tests -q                       # twin suite
cd frontend && npm ci && npm run typecheck && npm run lint && npm run test
```

Report only checks that actually ran. A skipped prerequisite is evidence
of absence, not a pass.

## Phase status snapshot (see docs/agent_handoffs/PHASE_*_COMPLETION_REPORT.md)

- Phase 1 backend: functional, pending idempotency/container/owner-review gates.
- Phase 2 security: **NOT COMPLETE** — five acceptance criteria fail (see report §17).
- Phase 3 ML: **BLOCKED** — 4 failing tests, coverage below gate, empty behavioral modules.
- Phase 4 knowledge security: implemented, 321 tests / 89% coverage.
- Phase 5 twin+infra: implemented, 137 tests / 92%; Docker-dependent checks pending.
- Phase 6 frontend: human-review candidate; integration dependencies pending.
- Phase 7 QA/CI: this directory's workflows and `tests/` suite.
- Phase 8 integration: Claude Code only.
