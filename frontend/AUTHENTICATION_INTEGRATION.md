# Authentication UI integration boundary

## Current contract status

The checked-in Gateway OpenAPI contract exposes `GET /api/v1/sessions` as an
organization-scoped **session metadata collection**. It does not define human
login, current-user session, logout, or organization-switch operations. The
Phase 2 handoff describes OIDC/JWT agent and service identity verification and
an opaque agent session manager; it does not define browser human authentication.
The Phase 2 completion report also records that `DashboardAccessAdapter` is
missing. Those interfaces cannot safely be treated as an interactive browser
session API.

Accordingly, this frontend defaults to an explicit **authentication unavailable**
state. No route names or backend behavior are silently assumed. Do not configure
production paths until the integration owner publishes and deploys a compatible
browser-facing contract.

## Adapter contract expected by this UI

`CookieSessionAuthenticationProvider` accepts four same-origin, relative paths
through public, non-secret deployment configuration:

- `NEXT_PUBLIC_AUTH_SESSION_PATH` — GET returns the current verified session or
  401 when no session exists.
- `NEXT_PUBLIC_AUTH_LOGIN_PATH` — POST accepts `return_to` and optional
  `login_hint`; response is JSON containing a trusted HTTPS `redirect_url` to
  the configured identity provider.
- `NEXT_PUBLIC_AUTH_LOGOUT_PATH` — POST revokes the server session and expires
  the browser cookie.
- `NEXT_PUBLIC_AUTH_ORGANIZATION_PATH` — POST accepts `organization_id`; the
  server verifies membership and returns the refreshed session snapshot.
- `NEXT_PUBLIC_AUTH_IDP_ORIGINS` — comma-separated exact approved origins for
  cross-origin IdP redirects. Same-origin redirects are supported by default.

The adapter's default DTO mapper expects the example shape visible in the
service source, including verified user, organizations, roles, permissions and
UTC-capable session timestamps. If the approved contract differs, provide an
explicit mapper or update the adapter alongside the versioned API contract.

The browser sends only same-origin requests with `credentials: "same-origin"`
and rejects transport redirects. State-changing browser requests use JSON POST.
The backend must manage an `HttpOnly`, `Secure` (outside local development),
appropriately `SameSite` session cookie, protect state-changing routes against
CSRF, and validate the identity-provider callback on the server. No password,
access token, refresh token, or session secret is stored in local storage,
session storage, Zustand, or React state. `authenticatedFetch` never forwards
credentials to a cross-origin URL.

## Authorization and development preview

`ProtectedRoute` is a navigation and presentation guard; it is not a security
boundary. Every data service and route must still enforce server-side identity,
organization isolation and permission checks. The identity panel labels roles
and permissions as informational claims and does not make permission decisions.

The mock provider is available only in a development build with
`NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`. Its identity and organization are visibly
synthetic, use the reserved `.invalid` email domain, contain no permissions and
never produce credentials. It can render only explicitly opted-in mock-preview
content; protected API access remains unavailable.

## Integration release checklist

1. Publish the human browser-session endpoints and exact request/response schemas
   in the approved OpenAPI contract.
2. Confirm the cookie, CSRF, OIDC state/nonce, callback and logout behavior with
   the backend and identity-provider owners. Cryptography remains server-owned.
3. Verify Origin or Fetch Metadata checks, rejection of unsupported mutation
   content types, and any CSRF token exchange in the approved integration. Add
   trusted role and permission display claims only if the backend contract
   provides them; they remain non-authoritative in the browser.
4. Verify 401, expired session, 403, provider outage, malformed DTO, logout
   failure and cross-organization denial against the assembled service.
