# Frontend API contract status for Claude Code

Checked against `backend/contracts/v1/README.md`, `backend/contracts/rest_v1.md`,
`backend/contracts/openapi.yaml`, `backend/contracts/dashboard_frames.json`, and
`docs/agent_handoffs/matrices_v1.md`. The checked-in OpenAPI-derived types live
in `src/types/generated-api.ts`; `npm run generate:api-types` regenerates them.

## Routes represented by typed clients

All paths below are relative to the configured same-origin `/api/v1` proxy.
Collection parameters are restricted to the contract's `limit`, `offset`,
`sort`, `since`, and `id` fields. Organization scope comes from verified server
session context; the browser does not send a tenant selector.

| Client | Contract operation | Frontend status |
| --- | --- | --- |
| Agents | `GET /agents` | Typed paginated read |
| Sessions | `GET /sessions` | Typed paginated metadata read; this is not a human login session API |
| Security assessments | `GET, POST /security/assessments` | Typed page and evidence-reference submission |
| Risk assessments | `GET, POST /risk/assessments`; `GET /risk/assessments/{assessment_id}` | Typed page, detail, and signal submission |
| Events | `GET /events` | Typed paginated event read |
| Approvals | `GET /approvals` | Typed reference metadata read |
| Policies | `GET /policies` | Typed reference metadata read |
| Audit | `GET /audit`, `GET /events`, `GET /approvals` | Audit reference inventory and separately authorized related metadata. No full audit event, sequence, retention, integrity report, or export endpoint is published. See `frontend/src/components/audit-center/README.md`. |
| Models | `GET /models` | Typed metadata read |
| Experiments | `GET /experiments` | Typed metadata read |
| Benchmarks | `GET /benchmarks` | Typed numeric result read |
| Behavioral intelligence | `POST /behavior` | Typed evidence/agent reference submission |
| Graph intelligence | `POST /graph` | Typed evidence/graph reference submission |
| Explainability | `POST /explainability` | Typed evidence/decision reference submission and operation receipt. No authorized result, operation polling, history, version history, metrics or export route is published. DeepSeek's `DecisionExplanation.to_frontend()` v1.0.0 is available as a producer contract without Gateway transport. |
| MCP | `POST /mcp` | Typed evidence/tool reference submission and operation receipt. No MCP inventory, effective grants, histories, validation results, telemetry, health, lifecycle action, or review-result endpoint is published. See `frontend/src/components/mcp-security/README.md`. |
| RAG | `POST /rag`, `GET /events` | Evidence/collection reference submission and receipt. Generic events can identify the RAG producer. Catalog, uploads, lifecycle actions, source trust, retrieval results, citation reports, vector metadata and health require separate authorized interfaces. See `frontend/src/components/rag-security/README.md`. |
| Privacy | `POST /privacy`, `GET /events`, `GET /risk/assessments` | Reference submission receipt, privacy event metadata and published risk observations. No result, transformation, review, policy, retention, incident or deletion endpoint is published. See `frontend/src/components/privacy-center/README.md`. |
| Digital twin | `POST /digital-twin`, Cline `/twin/v1` | Gateway accepts scenario/evidence references and returns a receipt only. Cline's lifecycle, catalog, resource, policy and dataset client requires a verified same-origin integration and remains disabled with the current development auth stub. See `frontend/src/components/digital-twin/README.md`. |
| Reports | `POST /reports` | Evidence/experiment reference submission and receipt only. Browser previews and exports use separately authorized metadata or committed research evidence. No backend status, history, or download route is published. See `frontend/src/components/reports/README.md`. |
| Dashboard | `GET /dashboard` | Typed organization/feed metadata only; it is not a metrics aggregate |
| Settings | `GET /settings` | Typed public API limits only |
| Service health | `GET /health/live`, `GET /health/ready`, Cline `GET /twin/health`, `GET /events` | Gateway checks, Twin process self-report and generic event metadata. No active alerts, aggregate service telemetry, independent dependency readiness, or per-service uptime endpoint. See `frontend/src/components/observability/README.md`. |
| Inference | `POST /inference` | Typed request and decision interface; this client does not retry |

The REST contract specifies that domain-operation POSTs return `501 not_implemented`
when the relevant owner adapter is not registered. A typed route is not evidence
that an adapter is installed or that a finding exists. Client mutations disable
automatic retry; uncertain submissions must be reconciled by the integration
owner before any manual resend.

## Unavailable or incomplete operations

These operations are not promised by the frozen v1 HTTP contract. The frontend
does not call speculative routes for them. Claude Code should report them as
unavailable unless an approved, versioned contract is supplied by the owner.

| Capability | Contract boundary / incompatibility | Current frontend behavior |
| --- | --- | --- |
| Browser human login, logout, session snapshot, organization switch | No human-auth route appears in v1 OpenAPI. Gateway bearer authentication is not a browser session API. | `CookieSessionAuthenticationProvider` requires explicitly configured same-origin paths from the identity integration; otherwise the provider reports unavailable. No credential is persisted by the frontend. |
| Browser WebSocket cookie proxy | Server contract is `WSS /api/v1/events/ws` with a bearer-capable client/proxy and dashboard grant; it does not define the browser cookie proxy route. | One scoped connection via `SameOriginCookieProxyAdapter` requires `NEXT_PUBLIC_EVENTS_WS_PATH`; without it live events are unavailable. REST history remains the source for reconciliation. |
| Global search and notification archive | No cross-resource search service, authorized document inventory, completed report inventory, or durable notification API is published. | Search uses bounded authorized collections and committed metadata. Notifications are session-local and derived from supported events only. |
| Agent create/update/delete, detail, lifecycle controls | v1 only specifies `GET /agents` | No client operation |
| Human session detail/revoke | v1 `GET /sessions` returns stored agent/session references, not auth sessions | No client operation |
| Approval decision/resolution | v1 only specifies `GET /approvals`; resolution belongs to the Zero Trust owner | No client operation |
| Policy mutation or integrity verification | v1 only specifies `GET /policies`; mutation/integrity belong to the Zero Trust owner | No client operation |
| Audit verification or export | v1 only specifies `GET /audit` reference metadata | No client operation |
| Behavior, graph, explanation, MCP, RAG, privacy, simulation result history/detail | v1 exposes submission operations only for these domains; no result polling/read route is promised | No fabricated history or result client |
| Experiment or benchmark detail/management | v1 specifies collection reads only | No client operation |
| Report retrieval/status/download | v1 specifies `POST /reports` only and promises no completion/polling route | Submission receipt only; no result client |
| Settings mutation | v1 specifies `GET /settings` only | No client operation |
| Dashboard aggregate metrics | v1 dashboard response contains verified organization/feed URLs, not overview counts or chart series | Dashboard data remains unavailable unless returned by a separately contracted endpoint |
| WebSocket category/severity query filters | Event protocol permits optional server filters, but frontend adapter deliberately rejects URL query parameters to prevent query credentials and has no filter contract in the browser proxy config | Client validates incoming frames; UI filtering stays local. Integration proxy filtering is unverified. |

The development mock adapter is opt-in (`NODE_ENV=development` and
`NEXT_PUBLIC_ENABLE_API_MOCKS=true`), labels responses `development-mock`, and
returns only empty collection previews. It does not simulate metrics, findings,
authorization outcomes, or domain submission success.

## Integration checks for Claude Code

1. Bind the human identity/session paths and browser cookie proxy, or confirm
   those interfaces are intentionally unavailable; do not infer them from the
   gateway bearer scheme.
2. Register and verify owner adapters for each domain POST before presenting
   accepted submissions as operational capabilities. Reconcile timed-out
   submissions before retrying.
3. Confirm runtime error and envelope schemas against the pinned v1 OpenAPI;
   the generated TypeScript file alone does not certify deployed compatibility.
4. Confirm organization-scoped DashboardAccess grants, close codes and history
   reconciliation through `GET /events`.
5. Keep unavailable metrics and service results explicitly unavailable; do not
   substitute the empty development collection adapter in production.
