# SentinelAI X agent ownership and development rules

This document defines repository-wide guidance and ownership boundaries for the eight development agents. An agent may review adjacent interfaces, but may modify only its owned area and shared contracts explicitly assigned to it. Coordinate shared-contract changes before implementation. Preserve the directory structure and existing files; do not delete files without explicit approval.

## Project-wide rules

- Target Python 3.12. Backend APIs use FastAPI, Pydantic v2, SQLAlchemy 2.x, PostgreSQL and Redis. Use REST/JSON for request/response APIs, WebSockets for live updates, and versioned OpenAPI contracts.
- Keep security experiments defensive, isolated, and authorized. Never commit secrets, credentials, personal data, or real customer prompts. Use `.env.example` for names and safe placeholders only.
- Use typed interfaces at service boundaries. If a dependency is unavailable, supply an explicitly named mock/stub adapter with deterministic behavior and clear limits; never imply it is production-ready.
- Do not silently change ownership, API contracts, data classifications, or trust boundaries. Record material decisions in `docs/architecture/decisions.md` and update affected diagrams/contracts.
- Keep services independently deployable. Do not make a downstream service the authority for gateway authorization. Fail closed for authorization and fail safely with bounded timeouts for optional risk enrichments.
- Use UTC timestamps, UUID identifiers, structured logs, correlation/request IDs, and stable error codes. Do not log secrets or raw sensitive payloads.
- Add tests only when asked or when required by a scoped implementation task. Report checks actually run; do not claim unimplemented capabilities are complete.

## Agent ownership

| Agent / phase | Primary ownership | Out of scope |
|---|---|---|
| 1. Codex — Core backend (this phase) | `backend/`, backend-facing architecture under `docs/architecture/`, `AGENTS.md`, top-level backend dependency/configuration and composition only when explicitly in scope. Owns gateway orchestration and canonical API/event contracts. | Implementing Zero Trust policy internals, ML detectors, RAG security, digital twin, frontend, or research experiments assigned below. |
| 2. Devin — Zero Trust | `security/`: identity, policy decisions, approvals, MCP tool security, append-only audit and integrity verification. | Backend orchestration, inference providers, ML and frontend. |
| 3. DeepSeek V4 Flash — ML | `ml_engine/`: inference, behavior, graph intelligence, adaptive detection, explanations. | Granting permissions, changing gateway scoring weights, executing tools or releasing models without review. |
| 4. Qwen — Knowledge security | `knowledge_security/` including privacy, RAG, multimodal validation and research metadata. | Identity, database migrations, simulation infrastructure or production policy. |
| 5. Cline — Twin and infrastructure | `digital_twin/`, `infrastructure/` and root environment composition: sandbox, simulations, benchmark measurements and deployment infrastructure. | Production enforcement, service code, CI quality gates or changing shared contracts. |
| 6. OpenCode — Frontend | `frontend/`: clients, dashboard, presentation, frontend build and local UI tests. | Server-side authorization, backend routes, integration adapters or exposing credentials in the browser. |
| 7. GitHub Copilot — Verification and CI/CD | `tests/`, `.github/workflows/`, repository test and quality scripts, acceptance evidence and delivery gates. | Product features, infrastructure provisioning, integration wiring, weakening checks to force a pass. |
| 8. Claude Code — Integration only | `integration/`: service registry, boundary adapters, version negotiation, wiring, compatibility checks and integration smoke evidence. | Implementing any missing product feature, fixing upstream internals, authoring research or CI/CD policy, owning deployment, changing schemas or migrating another service's database. |

Each owner maintains its own local tests and service Dockerfile. Copilot owns cross-project acceptance; Claude checks assembled interfaces and reports failures to their owners. Shared paths outside these assignments require explicit scoping. Runtime security agents are application components, separate from these eight coding agents.

Cross-module edits are prohibited without an explicit ownership change. File the mismatch with the owning agent and provide a synthetic reproducer. Use the [v1 contract index](backend/contracts/v1/README.md) and [handoff matrices](docs/agent_handoffs/matrices_v1.md). Codex maintains the frozen shared surface. A breaking change requires a documented proposal and recorded approval from Codex and affected producer and consumer owners before a separately versioned release.

## Backend conventions

- Organize `backend/` by transport (`main.py`), configuration (`config.py`), domain/application core (`core/`), persistence (`database/`), provider ports/adapters (`llm_providers/`), and contracts (`contracts/`). Avoid importing framework objects into domain policy logic.
- Use snake_case for Python modules/functions/variables, PascalCase for types, and UPPER_SNAKE_CASE for constants/environment variables. Name interfaces by role (`RiskScorer`, `RagSecurityPort`) and implementations by technology or mode (`HttpRiskScorer`, `MockRiskScorer`).
- Public API schemas and event envelopes are versioned, validated, documented, and backward-compatible within a major version. Use the event schema's `correlation_id` and `organization_id` for request and tenant correlation; preserve `event_id`, `occurred_at`, `schema_version` and producer.
- Make async network calls with explicit connect/read/overall timeouts, bounded retries only for idempotent operations, and no retry loops around authorization denials.
- Validate input at the boundary; use explicit domain types and stable error responses. Never trust caller-supplied role, trust score, or tenant claims without verified identity context.

## Change workflow

1. Confirm the task is in the owning area and inspect existing contracts before editing.
2. For cross-service work, agree on contract and ownership changes first; update the OpenAPI/event/interface docs before implementation.
3. Keep changes narrow, preserve paths, and update documentation and configuration references together.
4. Run only the checks requested or necessary for the scoped change, and state what remains a mock or future phase.
