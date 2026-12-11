# Frontend API contract handoff for Claude Code

This document records the frontend boundary against the checked-in `backend/contracts/openapi.yaml` and `backend/contracts/dashboard_frames.json` as of 2026-12-08. The frontend uses only declared paths and HTTP methods. OpenAPI generation command: `npm run generate:api-types` from `frontend/`.

## Contracted frontend operations

| Frontend client | Contract operation | Caveat |
|---|---|---|
| Agents, sessions, security assessments, approvals, policies, audit, models, experiments, benchmarks, events | `GET /api/v1/{resource}` | Organization-scoped metadata/list records, bounded offset pagination. Sessions are agent/session metadata, not interactive user-authentication sessions. |
| Risk assessments | `GET /api/v1/risk/assessments`, `GET /api/v1/risk/assessments/{assessment_id}`, `POST /api/v1/risk/assessments` | POST evaluates supplied signal metadata. |
| Dashboard, settings | `GET /api/v1/dashboard`, `GET /api/v1/settings` | Dashboard exposes event paths; it does not return security findings. |
| Inference | `POST /api/v1/inference` | Included as a typed operation; mutation retry remains disabled. |
| Security assessment submission | `POST /api/v1/security/assessments` | Contract declares the route but its description says it returns 501 until the owner adapter is connected. |
| Behavior, graph, explainability, MCP, RAG, privacy, digital twin, reports | `POST /api/v1/{behavior,graph,explainability,mcp,rag,privacy,digital-twin,reports}` | Routes accept typed requests and return a service receipt; their OpenAPI descriptions report 501 until the respective owner service is connected. A receipt means accepted, not completed or evaluated. |

No unsupported CRUD operations are fabricated. In particular, there are no approval/policy/audit/settings mutations, no experiment or benchmark creation route, and no reports list/history or report-job polling endpoint.

## Authentication and tenant context

- No human login, logout, organization-selection, or browser-readable session API is present in the Gateway OpenAPI contract. The separate auth provider contract remains an integration dependency.
- Browser data hooks run only for a server-managed authenticated session and include the active organization in cache keys. They do not send an organization override; the gateway must derive tenant context from verified identity.
- Browser API calls use same-origin HttpOnly-cookie transport. Direct cross-origin bearer forwarding is not supported.
- WebSocket contract: `/api/v1/events/ws`, frames in `backend/contracts/dashboard_frames.json`. The contract requires bearer authentication or a trusted browser proxy. Native browser WebSocket cannot set an Authorization header. A trusted same-origin cookie proxy must be provided/configured through `NEXT_PUBLIC_EVENTS_WS_PATH`; no bearer token is put in a URL.

## Known integration gaps / Claude actions

1. Provide the trusted same-origin HTTP proxy that validates the browser's server-managed session and supplies gateway bearer credentials server-side, then preserves 401/403 semantics. The browser must not create, read, store or forward bearer credentials.
2. Provide the trusted same-origin WebSocket proxy for `/api/v1/events/ws` (or the contract's browser-auth adapter). Until configured, live event connection reports unavailable and cached REST data remains usable/stale-indicated.
3. Connect/verify the service-owner adapters behind the 501-declared POST routes above. The frontend currently surfaces the server's stable API error and does not fabricate success or results.
4. Confirm the separate `digital_twin` service contract is represented in versioned machine-readable OpenAPI. The frontend currently implements only the Gateway's `/api/v1/digital-twin` receipt operation.
5. If the UI needs approval actions, policy edits, audit integrity verification, settings changes, model details, service result polling/history, or report history, producers must publish versioned paths and schemas first.
6. Reconcile any authentication provider endpoints with the existing frontend authentication integration note before wiring login/session flows.

## Development mock behavior

`createDevelopmentMockApiClient()` can be constructed only with `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_API_MOCKS=true`. It returns empty collection pages labelled `source: "development-mock"`; it never creates findings, records, identity, permissions, or successful state-changing results. It is opt-in and is not the default service client.
