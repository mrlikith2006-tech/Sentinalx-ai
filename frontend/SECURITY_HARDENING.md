# Phase 6 frontend security and privacy review

Review date: 2026-12-10. Branch: `feature/frontend`.

## Trust boundaries and rendering

- Browser-facing React code renders text through React children and attributes. The reviewed routes have no user-supplied Markdown renderer, rich HTML renderer, raw HTML insertion, or file upload control. Research commands, structured evidence, and JSON are displayed as text. No HTML sanitizer or upload adapter is required for the current surfaces. If introduced, these features require a maintained sanitizer or an HTML-disabled Markdown renderer, an explicit link policy, and independently authorized server-side upload validation.
- Navigation destinations come from route catalogs, fixed observability paths, or contract-validated references. The login adapter validates its return path and accepts an HTTPS destination at the same origin or an exact configured IdP origin. Local development permits HTTP only for loopback. The backend owns the allowlist and OAuth/OIDC callback, redirect chain, state, nonce, and token exchange. Public environment settings are limited to paths, approved origins, UI flags, and bounded settings. Server feature flags expose only their boolean decisions to the frontend.
- API request bodies, bounded query parameters, success envelopes, event frames, and service-specific payloads are validated at the browser boundary. The API uses a safe local error message, a whitelisted service status code where needed, and UUID correlation fields. Backend error detail and nested causes stay out of the UI and client error object. The cookie adapter maps response statuses to fixed messages and projects its session DTO onto browser-safe fields. Shared identity views mask email. Client state stores preferences locally and holds session metadata, organization claims, notifications, and protected data in memory.

## Session, authorization, and request forgery

- The authenticated Gateway and Twin clients require a verified server session before making a request. They use same-origin mode and credentials, bypass browser HTTP caching, reject redirects, and decline explicit Authorization headers. Unsafe operations in the published frontend flow use JSON POST requests. The frontend supplies no custom CSRF token protocol. The backend must reject cross-origin and simple-content mutation requests, check Origin or Fetch Metadata, and enforce its approved CSRF scheme. The browser login, logout, and organization endpoints are deployment-configured interfaces pending an approved integrated contract.
- A verified principal, session, and organization identify the in-memory query boundary. A change retires the previous query and mutation caches, cancels in-flight protected REST and WebSocket activity, clears notifications, and remounts protected views to discard selection, form, and export state. Organization switches suspend protected views until confirmed. An ambiguous switch failure requires a fresh session check. Authorization failures from retired requests cannot change the new session.
- WebSocket URLs use the same origin and matching WS or WSS scheme, without query strings, fragments, or user information. Frames are bounded, schema checked, and accepted in handshake order. Organization mismatches disconnect the stream. The reverse proxy still must check the browser Origin, validate its cookie, bind its authorization to the current tenant, and stop delivery when permission changes or the session is revoked.
- UI visibility, status claims, local validators, and confirmation dialogs are presentation safeguards. The backend independently authorizes every read and write, including administrative actions and exports. Published simulation cancellation keeps its confirmation. Unsupported administrative mutations stay unavailable, and sensitive mutations are not automatically retried. Server ownership includes approval workflow enforcement and authorization for each referenced record.

## Exports, build, and dependencies

- Threat CSV and report CSV use shared spreadsheet escaping. Threat CSV omits event subjects. Risk export uses a selected set of assessment fields and omits the user's search text, raw signals, and request, actor, decision, and review identifiers. Live downloads use the verified view scope and data already returned by that scope. Archive exports retain their recorded or synthetic labels. Once downloaded, files remain outside browser control.
- Next.js adds CSP, MIME sniffing protection, no-referrer behavior, and a permissions policy. The CSP blocks framing, plugin objects, and cross-origin scripts and connections. Static App Router output and visual styles require inline script and style compatibility. Production omits eval permission. Strict script nonces need per-request rendering or an approved alternative at deployment, with validation against the complete application. The edge owns TLS, HSTS, secure cookie flags, and private API response cache directives. No backend or edge infrastructure was altered.
- Development mocks require a development build plus their opt-in flags. A verified server scope is required for protected network activity. Frontend tests cover production CSP and headers. The later container build uses a non-root process, keeps mock flags disabled, and excludes `.env` files and local build outputs from the build context. [Container requirements](CLAUDE_INTEGRATION_HANDOFF.md#build-and-container-requirements)
- The npm advisory scan reported zero published findings for the lockfile at review time. All 221 resolved entries had integrity hashes and pointed to the public npm registry. npm verified registry signatures for 178 installed packages and verified attestations for 111 packages. The counts differ because the lockfile includes packages for multiple platforms. Advisory and registry checks do not assess application logic.

## Verification results

- 38 unit and component tests passed. New tests exercised rejecting stale responses, suspending organization access on ambiguous switch failure, using safe IdP origins, escaping exported cell text, guarding the protected transport, and rendering evidence as text.
- The production Chromium test passed against loopback-only synthetic session and Gateway responses. It checked the security headers, ignored production mock flags, verified that the old organization's inventory disappeared while a switch was pending, confirmed a fresh fetch for the new organization, verified masked profile text, and confirmed that revisiting the protected route after sign-out made no agent request.
- The default production build and TypeScript checks passed. A focused development preview rerun covered sign-in, Dashboard, Graph Intelligence, and Digital Twin. It passed 56 layout checks, 22 axe scans, and six automated keyboard scenarios with no reported issues.

## Remaining integration verification

Verify cookie attributes, CSRF defenses including cross-site and same-site subdomain cases, server revocation across tabs, OIDC redirect chaining, Gateway and Twin ownership checks, WebSocket Origin and revocation handling, and upstream cache and proxy behavior against the assembled services. Browser read and export permissions depend on the backend responses. CSP verification of the local frontend does not establish production edge enforcement across all browsers or reverse proxies.

## Reproduce the frontend checks

Run `npm ci`, `npm test`, `npm run build`, `npm audit`, and `npm audit signatures` from `frontend/`. The browser suite requires installed Chrome and a loopback production build with the test adapter paths below. The browser runner intercepts the paths with synthetic responses. Keep these settings in a temporary shell and use the approved deployment configuration for release builds.

```powershell
$env:NEXT_PUBLIC_AUTH_SESSION_PATH = '/auth/session'
$env:NEXT_PUBLIC_AUTH_LOGIN_PATH = '/auth/login'
$env:NEXT_PUBLIC_AUTH_LOGOUT_PATH = '/auth/logout'
$env:NEXT_PUBLIC_AUTH_ORGANIZATION_PATH = '/auth/organization'
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH = 'true'
$env:NEXT_PUBLIC_ENABLE_API_MOCKS = 'true'
npm run build
npm run start -- --hostname 127.0.0.1 --port 3110
```

Run `npm run test:security` in a second terminal. The mock flags are deliberately enabled during this check to verify that production ignores them.
