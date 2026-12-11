# OpenCode Phase 6 frontend handoff

Phase 6 owns `frontend/`. This handoff reflects the `feature/frontend` branch as of 2026-12-11 and consumes the frozen v1 contracts. The frontend and its isolated fixtures have been verified locally. Claude Code owns assembled integration. GitHub Copilot owns cross-project acceptance and delivery gates.

`v0.6.0` is the proposed milestone and the working tree is ready for scoped human review. Phase 6 remains open pending the acceptance items below. [Completion review](PHASE_6_COMPLETION_REPORT.md)

| Deliverable | Reference |
| --- | --- |
| Architecture, locked stack, routes, design system, state, auth, mocks and runbooks | [Phase 6 frontend guide](../../frontend/PHASE6_FRONTEND_GUIDE.md) |
| Per-route request and response schemas, access requirements, compatibility and unsupported features | [API compatibility matrix](../../frontend/API_COMPATIBILITY_MATRIX.md) |
| GitHub Copilot testing, build, accessibility, dependency and performance acceptance | [Copilot QA handoff](../../frontend/COPILOT_QA_HANDOFF.md) |
| Claude Code API, identity, WebSocket, proxy, environment, container and acceptance requirements | [Claude integration handoff](../../frontend/CLAUDE_INTEGRATION_HANDOFF.md) |
| Actual test, accessibility, build and performance evidence | [Phase 6 verification](../../frontend/PHASE6_VERIFICATION.md) |
| Actual rendered pages, environment and provenance | [Screenshot index](../../frontend/docs/screenshots/README.md) |

## Frozen v1 exchange obligations

| Contract ID | Frontend responsibility and integration acceptance |
| --- | --- |
| `dashboard` | Consume `GET /api/v1/dashboard` for verified scope and feed metadata. Read paginated `GET /api/v1/events` history. Preserve differences between empty, forbidden and unavailable data. Metrics derived from capped collections identify the loaded scope. |
| `dashboard-stream` | Process `dashboard.connected` and `dashboard.event` frames with verified organization, `event_id` deduplication and preserved `correlation_id`. The Gateway supports category and minimum-severity filters. The current browser connects using an explicitly configured same-origin proxy and filters views locally. Reconcile REST history after a reconnect and stop retries after an authorization close. |

Use the [synthetic exchange catalog](../../backend/contracts/v1/examples.json), [protocol profiles](../../backend/contracts/v1/README.md), and [dependency and readiness matrices](matrices_v1.md). Request contract changes through the v1 approval and versioning process. An authorized `202` confirms receipt, `501` denotes an unimplemented dependency after access checks, and `UNKNOWN` identifies insufficient evidence where applicable.

## Release blockers and remaining evidence

- Browser identity endpoints and the trusted cookie-to-Gateway access adapter are pending. The Gateway's agent sessions collection serves a different purpose. Administrative actions and source fields missing from published contracts remain unavailable.
- The Nginx upgrade rule targets `/api/v1/ws`, while the Gateway publishes `/api/v1/events/ws`. A session-aware upgrade route and the verified `DashboardAccess` grant are required. Twin, Grafana and MLflow require independently reviewed proxy paths and authorization before enablement.
- The standalone frontend image built on local Docker and reached healthy as non-root on port 3000 with a read-only root. Align the reference Compose mapping and Nginx upstream, which target port 80. [Local smoke results](PHASE_6_COMPLETION_REPORT.md#local-container-verification) · [Container handoff](../../frontend/CLAUDE_INTEGRATION_HANDOFF.md#build-and-container-requirements)
- Local verification passed 48 tests, TypeScript, ESLint, Prettier and the production build. The scoped core suite measured 90.40% line coverage after formatting. Physical-device and screen-reader checks, browser-to-service authorization and deployment acceptance remain open.
