# Release checklist: v1.0.0-rc.1 (proposed)

**Current classification: NOT_READY_FOR_RELEASE** (2026-12-17). An item is ticked only with evidence from this session.

## Governance (human)
- [ ] `main` release branch created; remote decided
- [ ] Coverage targets approved (currently *proposed*)
- [ ] Phase 8 integration baseline approved
- [ ] Release approved by a human. No tag, GitHub release, push or merge has been made

## Mandatory gates
- [ ] G-API-CONTRACT: **FAILED** (R-09, Codex)
- [ ] G-PRETTIER: **FAILED** (D-QA-1, Copilot)
- [ ] G-E2E-ACCEPTANCE: **BLOCKED** (0/18)
- [ ] G-INTEGRATED-CONTRACTS: **BLOCKED**
- [ ] G-BUILD-PYTHON / container builds: **BLOCKED** (no Docker, D-INFRA-1)
- [x] Component test suites: 4352 passed, 1 failed (R-09)
- [x] Dependency security: 0 findings across 14 manifests
- [x] Secret scanning: 0 medium or high findings, history clean
- [x] TypeScript typecheck and ESLint clean
- [ ] Integrated security invariants (18): NOT_RUN
- [ ] Container image scan (Trivy): NOT_RUN

## Owner defects to close
- [ ] D-ML-1 behavioral analysis (DeepSeek), or an ADR descoping it
- [ ] D-TWIN-1/2 lifecycle crashes (Cline)
- [ ] D-MCP-1/2 fail-closed gaps (Devin)
- [ ] D-CONTRACT-1/4/5 vocabulary ADRs (Codex, Devin, Cline)
- [ ] D-INFRA-1 Dockerfiles (Devin, Qwen)
- [ ] Persistent stores for the security domain (Devin)

## Integration (Claude Code), after the gate passes
- [ ] Branch consolidation onto `feature/final-integration`
- [ ] `service_registry.yaml` and `compatibility_matrix.yaml` populated
- [ ] Boundary adapters (backend, security, ML, RAG, twin)
- [ ] Configuration validation and environment inventory
- [ ] Full-stack startup smoke on Docker
- [ ] Acceptance ACC-01..18 executed

## Documentation
- [x] Release package under `integration/release/`
- [ ] Root `README.md`, `CHANGELOG.md`, `SECURITY.md`, `CONTRIBUTING.md`, `CITATION.cff` and `AGENTS.md` updated by their owners. Claude Code did not edit them (ownership)
- [ ] `scripts/*` and `configs/*` implemented (Cline, Copilot). Currently 0 bytes
