# Known limitations: SentinelAI X v1.0.0-rc.1 (proposed)

Status: **NOT_READY_FOR_RELEASE**. Each item cites its evidence.

## Integration (Claude Code)
1. **No integrated system exists.** `integration/adapters/*.py` are 0 bytes, and every backend gateway port is the fail-closed `mock_unavailable` (`backend/core/gateway_mocks.py`).
2. All 18 acceptance workflows are BLOCKED (`full_system_acceptance_report.md`).
3. `integration/contracts/service_registry.yaml` and `compatibility_matrix.yaml` are still 0 bytes (D-CONTRACT-7).

## Release governance
4. R-09 / `G-API-CONTRACT` fails: 7 handoff docs are missing from Codex's reviewed hash list. The Phase 8 completion report added in this commit adds 1 more (owner: Codex).
5. There is no `main` branch and no git remote.

## Product gaps (owners)
6. `ml_engine/behavioral_analysis/*` are unimplemented (D-ML-1, DeepSeek).
7. Digital twin pause/cancel during a run crashes the engine (D-TWIN-1/2, Cline).
8. MCP gateway fail-closed gaps (D-MCP-1/2, Devin).
9. Outcome and state vocabulary splits between services (D-CONTRACT-1/4/5).
10. The security domain has no persistence: identity, session, policy, approval, audit, MCP registry and invocations all use in-memory stores (`mock_transition_report.md`, Devin).
11. Privacy vault and retention records are in-memory. `qdrant-client` is undeclared, so RAG uses `LocalVectorStore` (Qwen).
12. There is no production LLM provider adapter, only `LocalMockProvider` (dev/test).
13. ML coverage is 75.6% against a proposed 85% (G-COV-ML).

## Environment and infrastructure
14. Docker has never been run here. No container builds and no image scans (D-INFRA-1: two 0-byte Dockerfiles. The root compose file is 0 bytes).
15. Frontend port (3000 vs 80) and nginx WebSocket path (`/api/v1/ws` vs `/api/v1/events/ws`) mismatches.
16. Python 3.11.9 was used locally. The target is 3.12.
17. `configs/*.yaml` and `scripts/*` are 0-byte placeholders.
18. `SENTINEL_ENVIRONMENT` defaults to `development`, which enables dev fallbacks if left unset.

## Verification
19. Integrated security invariants, performance and research are unmeasured (see the respective reports).
20. Browser e2e and accessibility results come from Phase 7 (mock mode) and were not re-run in Phase 8.
21. GitHub Actions has never executed (no remote).
22. No claim of production readiness, absolute security, regulatory compliance, anonymity or peer review is made.
