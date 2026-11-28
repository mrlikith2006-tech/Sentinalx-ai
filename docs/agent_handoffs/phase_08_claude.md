# Claude Code — Integration only — contract 1.0.0

**Ownership:** integration/. Compose owner-provided identity, assessment, domain, dashboard and event adapters. Publish compatibility results and report upstream mismatches.

| Contract ID | Responsibility and acceptance check |
|---|---|
| compatibility | Consume CompatibilityProbe and record CompatibilityResult. Test supported versions, tenant propagation, readiness, independent authorization, unavailable service behavior and event/schema round trips. Reject incompatible contracts before wiring a dependency. |

## Dependencies, security and readiness

Start with the backend application factory and published ports. Wire adapters in integration composition, using verified service identities and bounded deadlines. Treat absent clients as unavailable or mock_only; do not infer a working service from a successful schema parse or a 202 receipt. Do not implement missing identity, ML, RAG, simulation, frontend, audit or CI features. Do not edit owner modules, create database migrations, weaken checks, translate deny to allow or introduce private schema forks. Send reproducible incompatibilities to the owning agent. Integration smoke evidence does not replace Copilot's release gates.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.
