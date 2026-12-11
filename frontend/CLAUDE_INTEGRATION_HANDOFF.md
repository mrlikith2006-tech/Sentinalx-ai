# Phase 6 integration handoff for Claude Code

Phase 6 verified the Next.js UI with loopback fixtures. Use the [API compatibility matrix](API_COMPATIBILITY_MATRIX.md) for route-level schemas, authorization, and missing capabilities. Connect only reviewed, compatible producer contracts in the assembled environment.

### Evidence to collect by producer

- **ML and risk.** Compare the authorized source result and frontend rendering, including model or configuration version, freshness, confidence and missing signals. Behavior, graph and explanation submissions continue to show receipts until contract owners publish authorized result readers. Correlate evidence and authorization without inferring a policy grant.
- **Zero Trust and MCP.** Verify denied requests and read-only policy, approvals and audit references against independently scoped identities. Enable an approval or administration operation only after actor separation, explicit authorization, confirmation, and expected audit output pass.
- **RAG and privacy.** Verify retrieval and privacy receipt identifiers, authorized metadata, redaction and provenance before adding detailed result or history readers. Exercise masked values and denial of unauthorized document access or deletion.
- **Digital Twin and research.** Compare tracker states and benchmark measurements to checked responses. Confirm synthetic labels, units, configuration, artifact lineage and applicable access rights. Keep archived empirical or synthetic results separate from verified operational streams.

## Human sessions and REST

1. Supply same-origin routes for session lookup, login initiation, logout, and organization switching. The Gateway sessions collection is agent-session metadata. The human session response is the [browser session DTO](AUTHENTICATION_INTEGRATION.md), which includes server-issued timestamps, identity, organization memberships, active organization, roles and permissions. Verify expiry, membership, and active organization on the server.
2. Initiate sign-in with `{return_to, login_hint?}` and return `{redirect_url}` as JSON. Browser fetch rejects HTTP redirects from the login endpoint. Use an explicitly allowlisted HTTPS IdP origin or a reviewed same-origin callback path. Validate the return path and coordinate callback, state and nonce handling with the identity service.
3. Use a revocable server-managed session cookie. Define `HttpOnly`, `Secure`, and an appropriate `SameSite` setting with the identity owner. Enforce the backend CSRF policy on changes, including logout and organization switching. Confirm cookie and request origin behavior through the reverse proxy. Organization switching returns the verified replacement session and logout revokes the server session. The browser clears protected state on logout, expiration and organization change.
4. Translate the verified browser context to authorized Gateway credentials in the trusted adapter. Browser requests use same-origin cookies and omit bearer credentials. Bind organization, principal and action server-side, stripping spoofable headers. Keep all credential material server-side. Preserve HTTP status, JSON error envelopes and correlation IDs. Treat HTTP 202 as acceptance, 401 as unauthenticated, 403 as denied, 422 as invalid, 429 as rate-limited, 501 as an unavailable implementation after authorization, and 503 as service unavailable. Reconcile ambiguous writes before replay.
5. Align auth, policy, service data and access checks using generated types plus runtime schemas. The [route matrix](API_COMPATIBILITY_MATRIX.md) details missing lifecycle, policy, approval, privacy, MCP, graph, report and other contracts. Enable controls only after the owner publishes a compatible, independently authorized operation.

## WebSocket and reverse proxy

- Configure the browser with one same-origin path using `NEXT_PUBLIC_EVENTS_WS_PATH`. Forward it to the Gateway `GET /api/v1/events/ws` with WebSocket Upgrade and the verified server grant. Require TLS at the edge and check the browser Origin and session. Pass only supported category and minimum-severity filters. Scope the grant through `DashboardAccess` to the verified organization. Keep credentials out of URLs, previews and logs.
- Preserve the v1 `dashboard.connected` handshake and `dashboard.event` frames. Send text frames within the frontend's 8,192-character budget and preserve event IDs, timestamps, tenant scope and correlation IDs. The client deduplicates and bounds its buffer, closes malformed protocol with code `4002`, and stops after authorization-related closes `1008`, `4401`, or `4403`. Exercise retryable `1013` and reconcile authorized REST history after reconnect. The current feed supplies no replay cursor.
- The checked-in Nginx upgrade location matches `/api/v1/ws`. The canonical `/api/v1/events/ws` currently falls into generic `/api/` routing without an upgrade. Add an approved exact or canonical upgrade route and keep `/api/` REST and browser-auth routing distinct. The reference proxy forwards directly to the Gateway and does not establish the browser cookie-to-Gateway credential translation. Route Next pages and `/_next/` assets to the frontend and preserve cookie forwarding, host/scheme and request identifiers. Prevent shared caching of session and private API responses. [Gateway event contract](../backend/contracts/event_protocol.md) · [Nginx reference](../infrastructure/nginx/nginx.conf)
- Route authorized browser `/twin/v1/*` and `/twin/health` under the reviewed `/twin/` proxy, accounting for the current prefix stripping. Independently verify tenant checks and lifecycle operation readiness before setting the Twin flag. The Cline reference proxy and development service checks alone do not establish tenant enforcement. Treat missing history, results, or checkpoint semantics as unavailable according to the matrix.
- Keep Grafana and MLflow links off until authenticated `/observability/grafana/` and `/observability/mlflow/` mounts are separately reviewed. The reference Nginx configuration does not publish those mounts. Check the effective Next and proxy CSP and headers together, including same-origin fetch, WebSocket, chart assets, and signed-in response caching. [Frontend security assumptions](SECURITY_HARDENING.md)

## Environment inventory

| Variable | Integrated configuration |
| --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Same-origin API path. Default `/api/v1`. |
| `NEXT_PUBLIC_API_READ_TIMEOUT_MS`, `NEXT_PUBLIC_API_SUBMIT_TIMEOUT_MS` | Defaults 10000 and 15000. Supported range 250–60000 ms. |
| `NEXT_PUBLIC_API_READ_RETRIES` | Default 2. Supported range 0–3. Retries apply only to eligible reads. |
| `NEXT_PUBLIC_AUTH_SESSION_PATH`, `NEXT_PUBLIC_AUTH_LOGIN_PATH`, `NEXT_PUBLIC_AUTH_LOGOUT_PATH`, `NEXT_PUBLIC_AUTH_ORGANIZATION_PATH` | Configure all four reviewed same-origin paths. Defaults are unconfigured. |
| `NEXT_PUBLIC_AUTH_IDP_ORIGINS` | Optional comma-separated exact allowed origins for external IdP handoff. Use approved HTTPS origins. |
| `NEXT_PUBLIC_EVENTS_WS_PATH` | Explicit same-origin upgrade path. Default unconfigured. |
| `NEXT_PUBLIC_APP_ENV` | Optional display label. No authority or routing effect. |
| `NEXT_PUBLIC_ENABLE_MOCK_AUTH`, `NEXT_PUBLIC_ENABLE_API_MOCKS` | Leave false for integrated and production builds. Runtime UI guards restrict these to development. |
| `TWIN_VERIFIED_PROXY_ENABLED` | Server-only flag. Default false. Enable only with verified Twin proxy and authorization. |
| `OBSERVABILITY_GRAFANA_ENABLED`, `OBSERVABILITY_MLFLOW_ENABLED` | Server-only optional links. Default false. Enable only for independently authorized mounts. |

Supply public values when building the Next bundle. `NEXT_PUBLIC_*` values are visible to browsers. Resolve server flag values in the build and deployment environment consistently, and verify the served routes. `NODE_ENV` follows the Next command. `NEXT_TELEMETRY_DISABLED` is optional for CLI runs. Set the runtime host and port through the deployment command. Keep test-only `SENTINEL_*` and `PLAYWRIGHT_BROWSERS_PATH` in verification shells. [Example environment](.env.example) · [Local and production commands](PHASE6_FRONTEND_GUIDE.md)

## Build and container requirements

- The multi-stage frontend Dockerfile uses Node 24.16.0 on Debian, `npm ci` and `SENTINEL_FRONTEND_STANDALONE=1`. The final image contains the traced Next.js server, static chunks and public assets. It runs as the non-root `node` user on port 3000 and probes `/login`. The standard host build still supports `npm run start`.
- Use the repository root as build context and BuildKit for the frontend-specific allowlist. Supply approved public routing and timeout values via the Dockerfile's `NEXT_PUBLIC_*` build args, and keep credentials out of build arguments. Mock flags are forced off at build time. Set the non-secret Twin and observability opt-ins consistently at build and runtime where enabled.
- The reference Compose mapping and Nginx frontend upstream still target internal port 80. Align them with image port 3000 during integration, including the separate WebSocket route mismatch. Under a read-only root, mount writable `/tmp` and `/app/.next/cache` as needed, with UID/GID 1000 for the cache. Verify routing, health and the resource budget against actual gateway traffic during integration. [Dockerfile](Dockerfile) · [Production compose reference](../infrastructure/docker/docker-compose.prod.yml)

## Transition and acceptance

1. Disable development auth and API mocks. Build with approved paths, start and smoke-test under the production proxy, and confirm mock sign-in and development fixtures cannot populate protected operational results. Keep intentional synthetic research and graph evidence visibly labeled.
2. Verify real IdP sign-in, return routing, reload, expiry, organization switch and logout. Confirm secure cookie and CSRF behavior, cross-organization denial, approved error messages, no credentials in browser-visible configuration, and removal of stale private data on identity changes.
3. With independently scoped users, check REST schemas, pagination and reference resolutions. Verify missing evidence and services stay unavailable, advisory ML scores remain independent of authorization, and read-only approval or administrative routes make no successful write claims.
4. Exercise authorized WebSocket handshake and a denied or cross-origin upgrade. Verify disconnect, malformed data, reconnect, tenant isolation and history reconciliation. Confirm the proxy passes both upgrade and relevant HTTP error semantics.
5. For each enabled Twin or observability capability, verify permission denial, proxy routing, error recovery, actual state transitions and provenance. Record unsupported operations, exact producer contract revisions, and the evidence for enabling each flag. Leave unresolved rows unavailable and assign them to the contract owner.

Run these integration acceptance checks under Claude Code ownership. The supported client surfaces and pending compatibility issues derive from the [frontend contract notes](src/services/CONTRACT_STATUS_FOR_CLAUDE.md) and [canonical v1 profiles](../backend/contracts/v1/README.md).
