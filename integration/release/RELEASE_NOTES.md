# SentinelAI X: release notes for the proposed v1.0.0-rc.1

**Status: PROPOSED, NOT APPROVED, NOT_READY_FOR_RELEASE.** No tag, GitHub release or published artifact exists.
SentinelAI X is **not production-ready**, and the components have **not been integrated**.

## What this candidate contains

Eight phases of component work, in one local branch history (`feature/quality-assurance`):

| Phase | Owner | Verified at component level (this session) | Not verified |
|---|---|---|---|
| 1 Backend gateway, contracts v1, persistence, events | Codex | 112 backend tests. Lightweight startup. Fail-closed placeholders | Contract freeze (R-09). Postgres and Redis paths |
| 2 Zero Trust, identity, approval, MCP, audit | Devin | 173 service + 315 authorization tests | Persistence. D-MCP-1/2 |
| 3 ML: detection, graph, XAI, adaptive, multi-agent | DeepSeek | 350 tests. Research bundle `research_eval_v1` | Behavioral analysis (D-ML-1). Serving |
| 4 RAG security, privacy, multimodal, research | Qwen | 321 tests | Qdrant. Committed for the first time in `95aa893` |
| 5 Digital twin and infrastructure | Cline | 137 tests. Lightweight startup | Pause/cancel (D-TWIN-1/2). Containers |
| 6 Frontend | OpenCode | 147 unit tests, typecheck, lint. Dev-server startup | Live mode. Prettier (D-QA-1) |
| 7 QA and CI/CD | Copilot | 3112 central tests | CI has never executed (no remote) |
| 8 Integration | Claude Code | Audits, mock inventory, lightweight smoke, release package | **All integration wiring (gate blocked)** |

## Changes in Phase 8

- `95aa893`: put Phase 4 and other uncommitted work under version control.
- `6901de5`: merged the D-DEP-1 fix (starlette 1.3.1, fastapi 0.133.0) and the handoff verification work.
- Added the integration reports, a smoke-test script with recorded results, and this release package. No product code
  was changed.

## Security
- 0 known dependency vulnerabilities across 14 manifests (pip-audit, 2026-12-17).
- Secret scan: no medium or high findings. Git history (64 revisions) is clean.
- The 18 integrated security invariants are unverified. See `final_security_validation_report.md`.

## Known issues
See `KNOWN_LIMITATIONS.md` (22 items) and `final_quality_gate_report.md`.

## AI assistance and human contribution
All eight phases were produced by AI coding agents (Codex, Devin, DeepSeek V4 Flash, Qwen, Cline, OpenCode, GitHub
Copilot, Claude Code), working under the repository owner's direction. The commit author recorded for every Phase 8
commit is the repository owner's git identity, with Claude Code co-authorship trailers. Human decisions in Phase 8 so
far: approving the commit of the outstanding work and the merge of `codex/phase1-qa-remediation`. The extent of human
authorship in other phases is not recorded in the repository and is not asserted here.

## Research
No integrated experiments were run. The research question is unanswered at integrated level. No publication or peer
review is claimed.
