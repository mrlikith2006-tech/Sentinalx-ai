# Phase 8 Integration Readiness

**Decision: NOT READY** — see
[PHASE_7_FINAL_REMEDIATION_REPORT.md](PHASE_7_FINAL_REMEDIATION_REPORT.md) §15.

## Blockers before Phase 8 acceptance can pass

1. **Merge decision (human):** `codex/phase1-qa-remediation` @f7a5f9b
   contains verified fixes for R-09 and D-DEP-1. Until merged (or an
   approved waiver is recorded), `G-API-CONTRACT` fails and starlette
   0.52.1 advisories remain open on `feature/quality-assurance`.
2. **Owner P1 defects:** D-TWIN-1/2 lifecycle crashes (Cline),
   D-ML-1 behavioral stubs (DeepSeek), D-CONTRACT-1/4 outcome/state
   vocabulary (Codex+Cline), D-MCP-1/2 (Devin — strict xfails will
   XPASS-fail on fix; triage required).
3. **Integration contracts:** `integration/contracts/*.yaml`
   (D-CONTRACT-7) and boundary adapters — Claude Code scope.
4. **Environment:** docker daemon for container builds/Trivy, pdflatex
   for manuscript, `SENTINEL_E2E_URL` integrated system for ACC-01..18
   and INT-P8-01..05.

## What Phase 7 has already de-risked

- Component suites green: 3,112 central + 1,088 service + 147 frontend
  unit tests; 125 browser e2e; 90 accessibility scans clean.
- Contract surface frozen and verifiable (28 records, 24 exchanges);
  drift gate works as designed.
- Dependency/SBOM/secret-scan pipelines produce real artifacts each run.
- Coverage baselines measured per component (ml_engine below proposed
  target — known backlog item, not a surprise at integration).

## Handoff to Claude Code

Phase 8 may begin scaffolding (service registry, boundary adapters,
version negotiation) against the frozen v1 contracts at any time; final
acceptance execution must wait for items 1–4 above.
