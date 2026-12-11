# SentinelAI X Phase 6 completion review

**Proposed milestone** `v0.6.0` · **Branch** `feature/frontend` · **Review date** 11 December 2026 (IST)

**Decision** Human review candidate. Phase 6 remains open. Phase 7 has not started.

## Executive summary

The Phase 6 workspace implements the application shell, design system, browser session interface, scoped data foundation, and all 16 primary navigation pages. Local tests verify representative behavior in the built application with isolated fixtures. The formatting gate passes and the frontend now has a multi-stage standalone image. Documented limitations include read-only security contracts, missing protected result reads, and browser-session and WebSocket proxy gaps. The platform still requires independently authorized integration and deployment validation before operational claims.

The [frontend guide](../../frontend/PHASE6_FRONTEND_GUIDE.md), [API compatibility matrix](../../frontend/API_COMPATIBILITY_MATRIX.md), and [Phase 6 file inventory](../../frontend/docs/PHASE6_FILE_INVENTORY.md) are part of this report. The inventory lists all 254 review paths against the starting branch commit, including added frontend files, changed shared handoff files, and exclusion rules for generated and unrelated work.

**Status terms.** Implemented means the frontend code and its route exist. Tested means the named check ran in the stated environment. Mocked means isolated synthetic records or a development adapter supplied the behavior. Experimental means an explicitly labeled research or synthetic demonstration. Optional means a feature stays gated until its dependencies are verified. Blocked means a missing contract or deployment dependency prevents the workflow. Pending means an assigned validation step remains. Incomplete means an acceptance criterion remains unmet.

## Architecture, state, and trust boundaries

```mermaid
flowchart LR
    Router[Next.js App Router] --> Shell[Responsive shell and protected route UI]
    Shell --> Session[Browser session controller]
    Shell --> State[Zustand display preferences and notices]
    Session --> Queries[Scoped TanStack Query cache]
    Queries --> REST[Typed clients and Zod validation]
    Session --> Stream[Bounded live event provider]
    REST --> Proxy[Same-origin session adapter pending]
    Stream --> Proxy
    Proxy --> Gateway[Gateway and authorized domain services]
    Router --> Archives[Labeled local artifacts and synthetic fixtures]
```

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant Session as Same-origin session adapter
    participant Gateway as Gateway
    UI->>Session: Initialize and verify organization
    Session-->>UI: Session DTO and expiry
    UI->>Session: Scoped REST or WebSocket request
    Session->>Gateway: Independently authorized request or grant
    Gateway-->>UI: Validated envelope or dashboard frames via adapter
    Note over UI: Suspend previous scope and clear private state on expiry, logout or tenant change
```

The browser auth interface supports login initiation, verified identity and claims, organization selection, proactive session expiration, logout, protected routes, denial and unavailable states. Its cookie adapter is wired to configurable same-origin routes and verified against browser fixtures. The human identity provider and revocable service session remain integration dependencies. The browser does not issue credentials or authorize resource access. [Authentication interface](../../frontend/AUTHENTICATION_INTEGRATION.md)

OpenAPI-generated types and Zod validate Gateway requests and responses. The API client supports cancellation, bounded read timeouts and retries, controlled errors and tenant-scoped provenance. Writes use no automatic retry. TanStack Query owns server state by verified session and organization. Zustand owns local display state and notices. Logout and scope changes stop protected requests and clear identity-bound state. The WebSocket client validates v1 frames and tenant, deduplicates events, bounds the buffer, reports staleness, reconnects on eligible failures and resynchronizes via REST. Captured shutdown and denial behaviors use loopback fixtures. [API and state architecture](../../frontend/PHASE6_FRONTEND_GUIDE.md#state-interfaces-and-mock-behavior)

## Stack, design system, and component inventory

| Area | Locked versions and implementation |
| --- | --- |
| Runtime and framework | Node 24.16.0 and npm 11.13.0 in the verification environment. Next.js 16.5.0, React and React DOM 19.3.1, TypeScript 5.9.3. |
| Design and state | Native CSS, Radix UI 1.8.4, Lucide React 1.89.0, TanStack Query 5.108.6, Zustand 5.1.0, Zod 4.6.7. |
| Visuals and contracts | Native SVG, CSS and Cytoscape.js 3.35.0. openapi-typescript 7.13.0. |
| Verification | Node test runner, Testing Library React 16.3.3, DOM 10.4.2, user-event 14.6.14, jsdom 31.0.1, Playwright Core 1.65.2, axe-core 4.14.1, ESLint 10.16.0, typescript-eslint 8.75.0 and Prettier 3.10.2. |

The original SentinelAI X mark, wordmark and favicon accompany the typography, spacing, radius, elevation, focus, responsive grid and reduced motion rules. Dark and light palettes map severity, lifecycle, authorization, confidence and service states to semantic colors and text labels. `/` and `/components` show the design and reusable states. Shared components include buttons, inputs, selects, checkboxes, radios, switches, modal dialogs and drawers, menu and tooltip primitives, tabs, accordions, cards, data tables, pagination, filtering, date range controls, indicators, skeletons, empty and error states, notifications, timelines and code or metadata viewers. Security indicators and chart containers share the same semantic styles. [Component and design inventory](../../frontend/src/components/README.md) · [Design implementation](../../frontend/src/styles/globals.css) · [Locked dependencies](../../frontend/package-lock.json)

## Application routes, implemented features and visualization inventory

| Navigation | Route or feature | Implemented and availability boundary |
| --- | --- | --- |
| Public and identity | `/`, `/components`, `/login`, `/workspace`, `/access-denied`, `/[slug]` | Design examples, sign-in, identity and denial, and a reserved unavailable-route handler. Unrecognized routes use the framework 404. |
| Overview | `/dashboard` | Scoped date and severity controls, refresh and freshness, metric cards, trend and distribution charts, event timeline, approvals and health summaries. Unsupported metrics stay unavailable. |
| Overview | `/threat-monitoring` | Historical filters, search, table, detail drawer, timeline, distributions, safe CSV and real-time stream UI. Verified stream deployment is pending. |
| AI Intelligence | `/agent-management`, `/agent-management/[agentId]` | Searchable metadata inventory, details, tabs and comparison. Registration, suspension and revocation require owner endpoints. |
| AI Intelligence | `/behavioral-intelligence` | Receipt submission and analysis presentation, with profile and baseline gaps surfaced explicitly. Authorized result and historical reads are blocked. |
| AI Intelligence | `/graph-intelligence` | Synthetic Cytoscape explorer with zoom, layout, filters, search, selection, statistics, table and snapshot comparison. Live graph snapshots and evidence reads are unsupported. |
| AI Intelligence | `/risk-analysis` | Scoped estimated-risk views, distributions, factors, trends, missing evidence, comparison, drawer and selected-field export. Authorization remains independent. |
| AI Intelligence | `/explainable-ai` | Explanation receipt form, labeled local contribution examples and provenance. Authorized result or history retrieval is unsupported. |
| Security | `/zero-trust` | Policy, decision, agent session and approval reference views. Role/permission changes and approval or rejection are unavailable. |
| Security | `/mcp-security` | Reviewed tool request lifecycle and reference submission with labeled preview artifacts. Live inventory, grants, enforcement and administration remain owner dependencies. |
| Security | `/rag-security` | Retrieval security receipt and event metadata, archived benchmarks and explicit missing evidence. Repository/document administration and detailed retrieval results are unsupported. |
| Security | `/privacy-center` | Scoped event and risk metadata, privacy receipt and synthetic masked examples. Detailed outcomes and retention or deletion workflows are unsupported. |
| Security | `/audit-center` | Read-only filters, detail, paging and related references. Complete sequence, integrity attestation, retention and export await contract support. |
| Research | `/digital-twin` | Fictional enterprise topology, scoped scenario, history, result and benchmark interfaces. Authorized Twin lifecycle controls are optional and gated. No live percentage-progress feed is published. |
| Research | `/research-lab`, `/research-lab/[experimentId]` | Experiment references and committed research evidence, with configuration, evaluation, reproducibility, limitations and benchmark views where recorded. Unrecorded studies stay unavailable. |
| Research | `/reports` | Report catalog, scoped preview, receipt submission, local selected-field exports and printable layouts for supported data. Remote status and download are unsupported. |
| Administration | `/settings` | Validated display preferences, identity and session, model and policy metadata, service availability and optional observability links. Server mutations and missing telemetry remain unavailable. |
| Shared | Application shell, search and notifications | Responsive sidebar and mobile dialog, breadcrumb and actions, search across authorized bounded collections and local navigation, session-scoped event notices and health state. Durable remote search and notification inventories are unsupported. |

Charts use accessible labels, summaries and table alternatives. Benchmark components in the Twin and Research Lab show recorded latency, throughput, resource use, variability and missing measurements when the source provides them. Graph rendering is capped at 500 nodes and 1,500 edges with a paginated alternative. Dashboard KPIs distinguish successful empty collections from errors and missing values. Registered agents count returned metadata. High-risk counts use `HIGH` and `CRITICAL`. Authorization, privacy and RAG summaries count documented event kinds or producers. Readiness describes the Gateway probe. Counts disclose the 100-record cap and partial data. Active/suspended agents, pending approvals, model confidence and active simulations cannot be derived from current Gateway reads. [Complete metrics and sources](../../frontend/src/components/dashboard/README.md)

## API compatibility, backend dependencies, and mock inventory

The [31-row API compatibility matrix](../../frontend/API_COMPATIBILITY_MATRIX.md) specifies route, endpoint, request schema, response schema, authentication, authorization, implementation status, mock availability, integration dependency and compatibility issue. Use the following dependency matrix to assign integration work.

| Dependency | Producer or integration owner | Frontend state and acceptance |
| --- | --- | --- |
| Browser authentication and tenant context | Identity/Zero Trust owner with Claude Code | Four cookie endpoints and provider callback pending. Verify revocation, CSRF, approved redirects and tenant membership. |
| Gateway REST | Core backend with Claude Code | Metadata and receipt clients wired. Verify v1 envelopes, scoped reads, redacted errors and denied mutations. |
| Gateway WebSocket | Core backend with Claude Code | Client verified against fixtures. Supply session-derived grant and fix edge upgrade routing for `/api/v1/events/ws`. |
| Zero Trust and MCP | Devin with Claude Code | Read-only references and receipt surfaces. Decisions, audited administration, detailed grants and MCP inventory require published contracts. |
| ML and risk | DeepSeek and Core backend with Claude Code | Behavioral, graph and explanation submissions are receipts. Publish authorized results, model provenance and evidence confidence fields before enabling result workflows. |
| RAG and privacy | Qwen with Claude Code | Receipt and metadata clients wired. Detailed result, catalog, retention and authorized deletion interfaces remain unavailable. |
| Twin and infrastructure | Cline with Claude Code | Twin reads and controls require authorized proxy opt-in. Actual service and observability telemetry, container and proxy readiness remain pending. |
| Research metadata | Producing phase owners with Claude Code | Local artifact projections render with recorded/synthetic labels. Approved remote experiment, artifact and benchmark reads require compatible contracts. |

Development-only mock sign-in supplies a synthetic identity with no protected API permissions. The separate opt-in collection mock returns labeled empties. Playwright intercepts loopback requests with bounded synthetic session, Gateway, socket and Twin fixtures. The deterministic enterprise graph, masked privacy and explanation examples, and fictional Twin topology are explicitly synthetic. Committed research and benchmark artifacts preserve their own recorded, synthetic or pending designations. The [integration handoff](../../frontend/CLAUDE_INTEGRATION_HANDOFF.md#transition-and-acceptance) defines the mock-to-real transition.

## Screenshots and verification evidence

The [screenshot index](../../frontend/docs/screenshots/README.md) contains 20 rendered views across Chrome desktop and mobile width. The dashboard below uses the isolated development identity and displays unavailable protected metrics. The index records a one-time development hydration warning that did not recur in a fresh check.

![Local dashboard with the development mock banner and unavailable protected metrics](../../frontend/docs/screenshots/dashboard-development-mock.png)

See [the final verification record](../../frontend/PHASE6_VERIFICATION.md) for exact commands, measurements and run scope. Core coverage covers 11 selected compiled modules. Browser and performance conditions use synthetic loopback fixtures. Values from local fixtures do not establish field or production performance.

| Check | Actual result |
| --- | --- |
| Production build | Default and fixture builds compiled and typechecked with Next.js 16.5.0. Both generated 68 static pages in Next's generation step. The fixture production server started on loopback. |
| Types, lint, generated API | TypeScript and ESLint passed. Generated types matched canonical OpenAPI after normalizing line endings. |
| Unit, React Testing Library, and core logic | 48 tests passed. 90.40% lines, 82.20% branches and 78.86% functions over 11 core modules. The 85% line coverage target passed. |
| Formatting, dependency and secret checks | Prettier passed after formatting 161 files. The generated TypeScript file is preserved verbatim and checked against fresh canonical OpenAPI output. The npm registry advisory check found zero vulnerabilities. The secret scanner found zero supported credential patterns in 229 files. |
| Browser compatibility | Chrome 158.0.8127.109 passed all ten production workflows and the separate security workflow. Edge 158.0.4370.61, Firefox 159.0 and Playwright WebKit 27.2 passed the threat chart/table/detail, global search and graph compatibility subset. |
| Responsive and accessibility | Chromium passed 294 layout checks, 90 axe scans, and six automated keyboard scenarios. Across seven viewports and both themes, the runner reported zero reflow, axe or runtime findings. The existing manual keyboard record covers focus order, modal dismissal, focus restoration and table scrolling. |
| Bundle | 45 JavaScript chunks, 2,139,749 bytes raw and 667,763 bytes gzip. 13 CSS chunks, 165,786 bytes raw and 33,803 bytes gzip. These totals cover emitted static chunks. |
| Desktop benchmark | Three samples per route at 1366×768. Median load/LCP in ms were 68/200 for the design system, 90/192 for Threat Monitoring, and 86/176 for Graph Intelligence. |
| Mobile-width benchmark | One 390×844 Threat Monitoring sample measured 76 ms load, 172 ms LCP and 0.044 CLS. This was the largest observed CLS in the rerun. |
| Render and event benchmark | Desktop medians from navigation start were 208 ms for Threat Monitoring chart and table and 581 ms for the graph. The 125-frame burst took a median of 68 ms to appear with 50 mounted table rows. Median measured route navigation was 47 ms. |
| Memory and interaction | Median sampled threat JavaScript heap was 9.52 MiB desktop and 9.17 MiB on the single mobile-width run. The observer reported no qualifying interaction durations in this batch. Field INP remains unmeasured. |

The benchmark used Windows x64 build 10.0.26300, an Intel Core i7-14650HX with 24 logical CPUs, 15.7 GiB RAM, Node 24.16.0, headless Chrome 158.0.8127.109, 100 synthetic REST events, 125 synthetic socket frames and no artificial throttling. [Performance method](../../frontend/PERFORMANCE_REVIEW.md)

## Security, UI/UX limitations, defects, and readiness

- Same-origin protected transport, schema validation, safe text rendering, masked identity and minimized exports reduce exposure. Browser security checks verify CSP and response headers, organization isolation, and mock flags being ignored in production. Independent backend authorization, session revocation, edge TLS and HSTS, deployed cookie/CSRF behavior and proxy cache controls remain unverified. [Frontend security assessment](../../frontend/SECURITY_HARDENING.md)
- Responsive checks cover both themes and seven viewports. Manual and automated keyboard evidence covers representative workflows. Screen-reader speech, physical touch devices, Safari, projector conditions and full WCAG conformance remain unverified. [Accessibility evidence](../../frontend/ACCESSIBILITY_REVIEW.md)
- Backend-dependent workflows intentionally remain in empty, unavailable, reference-only or pending states. Examples include agent lifecycle actions, approval decisions, audit integrity, source document administration, inference confidence, remote report downloads and real-time Twin progress. [Unsupported endpoints and schemas](../../frontend/API_COMPATIBILITY_MATRIX.md)
- The isolated preview had one unreproduced hydration warning. The reference proxy's WebSocket upgrade path differs from the Gateway path. The new image listens on port 3000, while the reference Compose mapping and Nginx frontend upstream target port 80. Proxy and Compose alignment remain with Claude Code.

## Deployment and owner handoffs

Use Node 24, run `npm ci` and `npm run build` from `frontend/`, and serve the artifact with `npm run start -- --hostname 127.0.0.1 --port 3000` for local verification. Build the Linux image from the repository root with `docker build --file frontend/Dockerfile --tag sentinelai-x-frontend:phase6-local .`. Configure approved browser-visible auth, API and WebSocket settings before building an integration image. The image disables development mocks and runs the standalone server as the non-root `node` user. [Local container commands](../../frontend/PHASE6_FRONTEND_GUIDE.md#local-container) · [Deployment requirements](../../frontend/CLAUDE_INTEGRATION_HANDOFF.md#build-and-container-requirements)

### Local container verification

On 11 December 2026, Docker Engine 28.3.3 with BuildKit built the image on local WSL 2 as `linux/amd64`. The build context was 2.76 MB. Next.js 16.5.0 compiled and typechecked, and the Next.js static generation step completed 68 of 68 pages. `docker image inspect` reported image ID `sha256:37303c6c20aab8d6c2384874424596cf83b6bd2c3326f3a4c49400b344b71123` and size 268,841,837 bytes.

The container reached `healthy` with Node 24.16.0 and runtime UID 1000. The smoke used a read-only root, all capabilities dropped, no new privileges, writable tmpfs mounts for `/tmp` and `/app/.next/cache`, a 256 MiB memory limit and a 0.5 CPU limit. Docker reported that the WSL kernel did not support a separate swap limit. `/`, `/login`, `/favicon.svg`, and the public synthetic graph fixture returned HTTP 200 over the loopback port mapping. Chrome 158.0.8127.109 rendered the container login, confirmed the mock sign-in control was absent and the production CSP was present, and loaded the emitted stylesheet with HTTP 200. Proxy routing, authenticated traffic, and production resource behavior remain pending with Claude Code.

- **GitHub Copilot** owns repository CI/CD and cross-project quality gates. The handoff specifies reproducible install, type/lint/format/build, test and scoped coverage gates, dependency and secret checks, production browser fixtures, WCAG review, compatibility checks, performance regression criteria and retained evidence. [Copilot QA handoff](../../frontend/COPILOT_QA_HANDOFF.md)
- **Claude Code** owns assembled authentication, REST, socket, security, ML, RAG/privacy, Twin and research wiring. Verify tenant isolation, negative authorization, data provenance, event recovery, operational proxy and container behavior, and mock replacement per feature. [Claude integration handoff](../../frontend/CLAUDE_INTEGRATION_HANDOFF.md)

**Phase 7 readiness** QA can review the Phase 6 fixture evidence after human acceptance. Closure depends on the remaining integration, deployment and validation criteria. Full-system verification and final integration acceptance remain pending with Claude Code. The proposed milestone remains untagged and unreleased. Phase 7 has not started.
