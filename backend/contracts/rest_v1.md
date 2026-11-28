# SentinelAI X REST and WebSocket API v1

Use `/api/v1` as the base URL. OpenCode can generate a frontend client from [openapi.yaml](openapi.yaml) or the running application's `/openapi.json`. Interactive documentation is available at `/docs`. Claude Code can bind the owner adapters through `create_app` and run the contract suite against the same routes. Earlier health, inference, risk and WebSocket paths remain available to existing callers.

## Routes and ownership

| Relative path | Method | Phase 1 behavior |
|---|---|---|
| /health, /health/live, /health/ready | GET | Public liveness and readiness. Production readiness requires the current database revision. |
| /agents, /sessions | GET | Stored agent and session references. |
| /security/assessments | GET, POST | GET lists recorded security observations. POST submits an evidence reference to the security owner's adapter. |
| /risk/assessments | GET, POST | List recorded reports or score a trusted assessment publisher's signals. POST returns 201. |
| /risk/assessments/{assessment_id} | GET | Read a risk report with resource authorization. UNKNOWN is a valid result when evidence is insufficient. |
| /events | GET | List recorded event envelopes, including pending or failed deliveries. Event presence does not prove a subscriber received it. |
| /approvals, /policies, /audit | GET | Reference metadata. Approval resolution, policy mutation and integrity verification belong to the Zero Trust owner. |
| /models | GET | Persisted model metadata and versions. |
| /experiments, /benchmarks | GET | Persisted experiment metadata and numeric benchmark results. |
| /behavior, /graph, /explainability | POST | Owner operations for behavioral assessment, graph analysis and decision explanation. |
| /mcp, /rag, /privacy | POST | Owner operations for tool review, retrieval review and privacy assessment. Tool review accepts references only. |
| /digital-twin, /reports | POST | Owner operations for scenario simulation and report generation. |
| /dashboard, /settings | GET | Verified organization and dashboard feed URLs, or nonsecret API limits. |
| /inference | POST | Existing gateway validation, independent authorization and approved processing. Pending approval returns 202. |
| /events/ws | WebSocket | Authorized, organization-scoped live dashboard notifications. |

## Requests, pages and responses

Send JSON request bodies using the operation's schema. Domain operations require an opaque evidence_ref, plus a typed subject reference where applicable, such as graph_ref or experiment_ref. Unknown fields are rejected. GET collections support limit (1–100, default 25), offset (0–100000), id (exact UUID), since (inclusive offset-aware timestamp), and sort (created_at or -created_at, default descending). Rows with the same timestamp sort by UUID in the same direction. Events use occurred_at and risk reports use assessed_at. Offset pages read current data; concurrent writes can shift later pages.

For example, GET /api/v1/agents?limit=10&offset=0&sort=-created_at returns an envelope with data.items, data.offset, data.limit, data.has_more and request_id. Advance offset by limit while has_more is true. A successful empty collection means the backing store returned no matching records. An unavailable store returns 503.

HTTP responses include X-Request-ID. A valid UUID supplied in that header is preserved. Errors have the shape `{"error":{"code":"not_implemented","message":"No service adapter registered for this operation","request_id":"<uuid>","retryable":false}}`. Missing credentials return 401, denied access returns 403, an inaccessible or unknown tenant-owned risk record returns 404 after authorized lookup, invalid input returns 422, and rate limiting returns 429 with Retry-After. A missing access verifier or unavailable dependency returns 503. A 501 response after access checks means the operation has no registered adapter. A 202 service receipt identifies an operation accepted by the adapter; it contains no assessment findings.

## Integration ports

Use bearer credentials for protected REST calls. Inject ApiAccess.authenticate and ApiAccess.authorize through create_app(api_access=...). Authentication returns a verified Identity. Authorization must explicitly allow the action for that identity and optional resource ID. An invalid credential should raise the standardized 401 ApiError. Returning false denies the action. Missing or faulty verifiers fail closed. A collection read permission grants organization-wide visibility for that collection. All queries additionally constrain organization_id, and SQL transactions set the PostgreSQL row-security context. Never derive organization from client filters.

Action names are the relative path with slashes replaced by dots followed by .read or .submit. Risk operations use risk.read and risk.submit. Canonical risk submission and item reads also support the existing risk_access adapter when api_access is absent. Risk collection reads require api_access. Inference uses the gateway's own identity and independent authorization services. Dashboard WebSocket access requires a separate DashboardGrant.

Register external operations by action, for example `create_app(api_access=verifier, domain_services={"graph.submit": graph_adapter})`. DomainService.submit receives the operation, verified identity, validated body and request UUID. The adapter must enforce subject-reference access within that organization, safely enqueue the request and return ServiceReceipt. Each call has a three-second deadline; a timeout can occur after acceptance, so consumers should reconcile uncertain submissions before retrying. No remote domain services ship enabled.

## WebSocket contract

Connect to /api/v1/events/ws using a bearer-capable client or a trusted browser-facing proxy. Credentials in query strings are unsupported. Optional category and min_severity filters follow the [event protocol](event_protocol.md). After the dashboard.connected frame, clients receive dashboard.event frames containing version, category, severity and a v1 event envelope. See [dashboard frame schema](dashboard_frames.json). The server derives the tenant from the grant. This is a read-only, best-effort feed. Policy violations close with 1008 and temporary transport or backpressure failures close with 1013. Reconnect with a fresh grant and use the REST events collection for history.
