# Frontend authentication boundary

## Contract availability

The current Gateway OpenAPI contract does not publish human browser login, browser session snapshot, browser logout, or human organization-selection routes. Devin's Phase 2 `security.identity.authentication` and `security.identity.session_manager` interfaces describe workload OIDC/JWT verification and service sessions; they are not a browser-facing human SSO/BFF contract. The frontend therefore does not call those internal Python interfaces or treat agent credentials as human credentials.

`CookieSessionAuthenticationProvider` is an integration port for a trusted same-origin browser session adapter. It is enabled only when these non-secret route paths are all configured: `NEXT_PUBLIC_AUTH_SESSION_PATH` (GET), `NEXT_PUBLIC_AUTH_LOGIN_PATH` (POST; returns an HTTPS `redirect_url`), `NEXT_PUBLIC_AUTH_LOGOUT_PATH` (POST), and `NEXT_PUBLIC_AUTH_ORGANIZATION_PATH` (POST). The expected browser-safe session snapshot is described by `mapSessionSnapshot`; deployments with another frozen DTO must inject a mapper or adapter. Until an approved browser-facing implementation provides these routes, the provider remains explicitly unavailable and protected data calls remain disabled.

## Session and trust behavior

- The browser uses same-origin cookies with `credentials: "same-origin"` and `cache: "no-store"`. It does not store passwords, bearer tokens or session credentials in local storage, cookies managed by JavaScript, Zustand, or query caches.
- The session snapshot contains display identity, verified organization choices, role/permission claims, and expiry. These claims are informational. Backend API authorization remains authoritative.
- Organization changes are accepted only after the provider returns a snapshot confirming the requested organization. A rejected or mismatched response does not change the active scope.
- HTTP 401 expires the session; HTTP 403 denies access. Protected queries require a server-sourced session. Failed sign-out clears protected client access, reports that revocation was not confirmed, and permits a retry/session check.
- Mock sign-in is created only when both `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`. It creates a visibly synthetic, in-memory preview with no permissions; protected API hooks reject mock sessions.
- The email field is an optional identity-provider hint only. SentinelAI X does not collect an identity-provider password or implement cryptography.

## Verification

`tests/auth-session.test.ts` covers initialization, successful and failed login states, expired sessions, logout success/failure, denied access, unavailable services, organization confirmation, same-origin cookie behavior, mock-mode gating, and 401/403 session notifications.
