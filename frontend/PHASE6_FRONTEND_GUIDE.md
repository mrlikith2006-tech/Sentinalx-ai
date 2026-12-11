# SentinelAI X Phase 6 frontend guide

## Scope and status

Phase 6 owns `frontend/`. The application renders local design examples, isolated development previews, archived research evidence, and contracted service data when a verified server session and authorized endpoints are available. Final cross-service integration belongs to Claude Code. Project-wide delivery gates belong to GitHub Copilot. Use the [API compatibility matrix](API_COMPATIBILITY_MATRIX.md), [Copilot QA handoff](COPILOT_QA_HANDOFF.md), and [Claude integration handoff](CLAUDE_INTEGRATION_HANDOFF.md) as the implementation and acceptance references.

The [v0.6.0 completion review](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md) records candidate status and the remaining acceptance items. Development preview requires Chrome for the screenshot script and an explicitly enabled mock identity. Use separate dev and production-test shells so temporary fixture configuration stays out of release builds.

## Architecture and directory structure

```mermaid
flowchart TD
    A["App Router pages and server projections"] --> B["Session provider and application shell"]
    B --> C["Session-scoped TanStack Query client"]
    B --> D["Zustand display preferences and notices"]
    B --> E["Scoped live event provider"]
    C --> F["Typed service clients and Zod validation"]
    F --> G["Same-origin cookie transport"]
    E --> H["Same-origin WebSocket proxy"]
    G --> I["Integration-owned authorization boundary"]
    H --> I
    A --> J["Labeled static fixtures and recorded archives"]
```

- `src/app/` contains route entries, layout and metadata, and loading and error boundaries. Server components pass feature flags, route parameters and bounded local artifact projections. The client owns interactive filters, chart controls, session-aware requests, and navigation.
- `src/components/` contains feature dashboards and `ui/`, `security/`, `auth/`, `navigation/`, `providers/`, and `visualization/`. Import reusable elements through the existing frontend component entry points.
- `src/hooks/`, `src/store/`, and `src/lib/` own React subscriptions, lifecycle and display state, schemas, API transport configuration, query keys, privacy helpers, and session control. `src/services/` groups Gateway, authentication, Twin, observability, search, reporting, and mock adapters. `src/types/` contains generated and application-level types. `src/utils/` carries shared filtering, pagination, and sorting helpers.
- `src/styles/` contains the global design system, accessibility overrides, and shared dashboard styles. Feature-local styles live beside their components. `public/` holds the brand SVGs and the public synthetic graph JSON. `scripts/` projects research artifacts and runs supporting verification. `tests/` holds unit, component, and Playwright checks. `docs/screenshots/` contains rendered evidence and its capture manifest.

## Stack and locked versions

The following are installed direct dependencies resolved by `package-lock.json`. Node 24.16.0 and npm 11.13.0 were used for Phase 6 verification. Use `npm ci` for reproducible dependency resolution.

| Area | Locked packages |
|---|---|
| Framework and build | Next.js 16.5.0 App Router and Turbopack, React and React DOM 19.3.1, TypeScript 5.9.3 |
| Styling and accessible primitives | Native CSS and Radix UI 1.8.4, Lucide React 1.89.0 |
| State and contracts | TanStack Query 5.108.6, Zustand 5.1.0, Zod 4.6.7, openapi-typescript 7.13.0 |
| Visualization | Cytoscape.js 3.35.0, native SVG and CSS |
| Unit and DOM checks | Node test runner, jsdom 31.0.1, Testing Library React 16.3.3, DOM 10.4.2, user-event 14.6.14 |
| Browser and static checks | Playwright Core 1.65.2, axe-core 4.14.1, ESLint 10.16.0, typescript-eslint 8.75.0, Prettier 3.10.2 |
| Type packages | Node 24.19.4, React 19.3.3, React DOM 19.3.0 |

## Routes and navigation

| Group | Routes | Boundary |
|---|---|---|
| Public and identity | `/`, `/components`, `/login`, `/access-denied`, `/workspace` | Design catalog, authentication, and session identity. Workspace requires an authenticated session or explicit development preview. |
| Overview | `/dashboard`, `/threat-monitoring` | Gateway metadata and live-feed presentation |
| AI Intelligence | `/agent-management`, `/agent-management/[agentId]`, `/behavioral-intelligence`, `/graph-intelligence`, `/risk-analysis`, `/explainable-ai` | Organization-authorized metadata, evidence requests and labeled fixtures |
| Security | `/zero-trust`, `/mcp-security`, `/rag-security`, `/privacy-center`, `/audit-center` | Read-only metadata and approved reference submissions |
| Research | `/digital-twin`, `/research-lab`, `/research-lab/[experimentId]`, `/reports` | Committed artifacts, conditional Twin operations and scoped exports |
| Administration | `/settings` | Local display preferences, identity, service and policy metadata |
| Fallback | `/[slug]` | Reserved unavailable feature view for registered placeholders and framework 404 for unknown paths |

The 16 primary navigation links live in [navigation-config.ts](src/components/navigation/navigation-config.ts). The shell handles active-route markers, breadcrumbs, a collapsible desktop sidebar, modal mobile navigation, a main-content skip link, session profile, organization picker, theme switch, notifications, and global search. Ctrl+K or Command+K opens search. Search queries authorized bounded collections and committed navigation or research metadata. Notifications show a bounded in-memory session window. Only selected high-value route transitions prefetch.

## Design system, charts, and data presentation

- The SentinelAI X mark, favicon, text size, semantic status palettes, spacing, borders, surfaces, elevation, responsive grids and focus states are defined in `public/` and `src/styles/`. Dark and light modes use the same semantic tokens. Display defaults follow system theme and motion, comfortable tables, and no automatic dashboard refresh. The initial server-rendered theme is dark until client preferences resolve.
- `src/components/ui/` supplies buttons, form controls, modal dialogs and drawers, menus, cards, tabs, accordions, tables and pagination, skeletons, empty and error states, and status feedback. Security indicators add text to colors for risk, severity, authorization, confidence, service health and simulation states. See the [component catalog](src/components/README.md), `/` design system and `/components` examples.
- Native SVG and CSS implement trends and distributions. Trends use UTC day buckets and disclose the loaded record scope. Tables and text summaries expose values and uncertainty. Cytoscape loads only in graph exploration, with up to 500 nodes and 1,500 edges rendered on canvas and paginated tables for the full filtered selection. Benchmark charts load near the viewport. Research and benchmark charts preserve units, conditions, and recorded or synthetic provenance.
- The [dashboard metric dictionary](src/components/dashboard/README.md) defines every KPI and chart. Registered agents count returned metadata. High risk counts `HIGH` and `CRITICAL` categories. Authorization and privacy counts reflect matching event kinds. Knowledge security counts RAG-produced events. Pending approvals, active or suspended agent totals, model confidence and active simulations lack required Gateway fields or reads. Readiness describes the Gateway check, and each collection is capped at 100 rows with partial counts disclosed. Successful empty sets can be zero. Failed or unsupported metrics are unavailable. `live` identifies a Gateway response, while the contract supplies no independent research or production attestation for its records.

## State, interfaces, and mock behavior

- Session controller state includes initialization, authentication, expiration, denial and availability. The proposed same-origin cookie adapter owns browser login entry, session read, logout and organization switch. Verify the [auth DTO and paths](AUTHENTICATION_INTEGRATION.md) with the integration owner. Roles and permissions render as claims. The service independently authorizes all effects.
- TanStack Query owns bounded reads, request deduplication, query freshness, cancellation and invalidation. The verified subject, session and organization scope the cache. The boundary clears queries, mutations, notifications and in-flight work on logout or tenant change. Zustand persists only validated display preferences. Form drafts and route filters are local where possible. The live event provider batches validated frames, tracks recent IDs, bounds retained rows, and separates connection state from consumers of event data.
- `ApiClient` validates query and request bodies, applies timeouts, requires same-origin cookie transport for protected requests, rejects redirects and bearer headers, parses Zod response schemas, and returns provenance, receipt time and UUID request ID. Gateway responses use `{data, request_id}`. The Twin and browser auth adapters use their own DTOs. Writes never automatically retry. Safe read retries are bounded. Some feature reads and report permissions surface a scoped `403` instead of resetting the whole session.
- The Gateway socket uses a configured cookie proxy URL with no credentials or filters in its query. It checks connection frame order, size and organization, deduplicates and bounds updates, stops on denial, and reconciles history through REST after disruption. A missing proxy leaves the historical view available to authorized users. The service publishes no replay.
- Development identity requires `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`. The mock uses synthetic claims and cannot make protected requests. The separately constructed empty-collection client requires development plus `NEXT_PUBLIC_ENABLE_API_MOCKS=true`. It returns labeled empty collections for allowlisted reads and denies unsupported operations. Static fixtures and committed archived measurements have their own provenance. Playwright network fixtures only exist inside the test browser context.

## Development and production

From this directory, install the locked dependencies and start a local preview.

```powershell
npm ci
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH = 'true'
npm run dev -- --hostname 127.0.0.1 --port 3120
```

Open `/login?returnTo=%2Fdashboard` and choose **Enter isolated preview**. Capture local visual evidence by running `node scripts/capture-handoff.mjs` with Chrome installed. The [screenshot index](docs/screenshots/README.md) links captures and their viewport, browser and provenance metadata. Captures show rendered frontend states only.

Run `npm run build` then `npm run start` for production-mode validation. Configure the [environment inventory](CLAUDE_INTEGRATION_HANDOFF.md#environment-inventory) before building. Next.js inlines `NEXT_PUBLIC_*` values. Rendered server features may also be captured at build time. Build and start deployment candidates with matching feature flags.

### Local container

Run from the repository root with a Linux Docker engine and BuildKit.

```powershell
docker build --file frontend/Dockerfile --tag sentinelai-x-frontend:phase6-local .
docker run --rm --name sentinelai-x-frontend-local --publish 127.0.0.1:3136:3000 sentinelai-x-frontend:phase6-local
```

Open `http://127.0.0.1:3136/login`. The image health check fetches `/login` on the container's loopback address. The isolated image starts with mocks off and the live session and socket paths unconfigured. Use the [container handoff](CLAUDE_INTEGRATION_HANDOFF.md#build-and-container-requirements) for build arguments, read-only deployment requirements, and the pending proxy alignment.

To reproduce the hardened smoke configuration, use the following run command in place of the basic run command.

```powershell
docker run --rm --name sentinelai-x-frontend-local --publish 127.0.0.1:3136:3000 `
  --read-only --memory 256m --cpus 0.5 --cap-drop ALL --security-opt no-new-privileges `
  --tmpfs /tmp:size=64m --tmpfs /app/.next/cache:uid=1000,gid=1000,mode=0755,size=16m `
  sentinelai-x-frontend:phase6-local
```

Check `docker inspect --format '{{.State.Health.Status}}' sentinelai-x-frontend-local` from a second terminal. [Recorded smoke results](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md#local-container-verification)

## Quality and limitations

- [Phase 6 verification](PHASE6_VERIFICATION.md) records 48 passing tests, 90.41% core line coverage, validated production build, dependency and secret scans, 21-page browser matrix, and historical formatting debt.
- [Accessibility review](ACCESSIBILITY_REVIEW.md) documents responsive and keyboard behavior, chart alternatives, contrast, reduced motion and actual checks. The target is WCAG 2.2 AA. Screen-reader speech, physical devices, and full workflow conformance remain outside the recorded checks.
- [Security hardening](SECURITY_HARDENING.md) documents the CSP, safe rendering, cookie and CSRF dependencies, session isolation, URL handling and export minimization. Browser guards support the interface. Gateway, identity provider, and domain adapters authorize independently.
- [Performance review](PERFORMANCE_REVIEW.md) covers route splitting, deferred components, pagination, bounded rendering, live batching and actual lab metrics. Local browser data does not establish production field performance.
- [API compatibility matrix](API_COMPATIBILITY_MATRIX.md) lists required, partial and unsupported operations. Keep real-service UI failure states until publisher contracts, grant policies and proxy configuration have been verified.
