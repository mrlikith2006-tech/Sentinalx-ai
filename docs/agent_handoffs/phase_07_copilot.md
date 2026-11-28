# GitHub Copilot — Verification and CI/CD — contract 1.0.0

**Ownership:** tests/ and .github/workflows/. Own the cross-project acceptance suite, CI/CD gates and reproducible evidence. The v1 verification exchange is a CI artifact, not a production service.

| Contract ID | Responsibility and acceptance check |
|---|---|
| verify-suite | Read TestPlan; record TestEvidence for the same suite, including opaque evidence_ref, completion time and passed/failed/skipped. A skipped database or live-adapter prerequisite cannot satisfy an integration gate. |

## Dependencies, security and readiness

Run Python 3.12 CI against backend requirements and test requirements. Validate frozen hashes/examples, OpenAPI and WS drift, denial before dispatch, tenant isolation, no raw sensitive event fields, timeouts, cancellation, SQL upgrade/downgrade/upgrade, mock/live distinctions and WebSocket expiry. Use disposable PostgreSQL and synthetic provider mocks. Report runtime, revision, commands, counts, skips and dependency versions. Gate packaging on green required checks; secrets come from CI storage, and deployment uses the environment's approved release process. CI definitions are currently scaffolded. Do not patch owner features to force a pass.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.
