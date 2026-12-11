# SentinelAI X Phase 6 — Frontend Architecture and Roadmap

- **Status** Historical pre-implementation proposal
- **Owner** OpenCode frontend
- **Scope** `frontend/`
- **Branch target** `feature/frontend`
- **Contract baseline** Backend REST, events and dashboard WebSocket v1, plus Digital Twin API v1.0.0

Use the [as-built frontend guide](PHASE6_FRONTEND_GUIDE.md) for the current architecture and the [completion review](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md) for measured acceptance and readiness. References to empty files, planned dependencies and proposed functionality below record the initial baseline.

## 1. Executive summary

Phase 6 should deliver an operator console for security and authorization metadata, advisory risk assessments, service readiness, and isolated synthetic digital-twin research. The UI must preserve the difference between recorded operational observations, unimplemented adapters, unavailable data, and synthetic research output. It must never imply that a visible assessment authorizes an action.

The repository has no functional frontend yet: `frontend/package.json`, `tsconfig.json`, `next.config.ts`, and `Dockerfile` are empty; `src/app/` and `public/` contain only a minimal scaffold. No frontend implementation or test results are claimed by this plan.

## 2. Repository and phase readiness findings

| Area | Reported/observed status | Frontend consequence |
|---|---|---|
| Phase 1 backend | Report records 108 passing tests and frozen contracts, but identifies outstanding idempotency, adapter, deployment, and review gates. | Consume only published v1 schemas. Display operation-specific 501/503 states. |
| Phase 2 Zero Trust | Completion report says **NOT COMPLETE**; multiple tenant isolation, permission, approval, audit replay, and integration criteria fail or remain partial. | UI is a viewer/client, never a policy authority. No approval resolution or policy mutation without a shipped, reviewed route. |
| Phase 3 ML | **BLOCKED / INCOMPLETE**; standalone behavior fingerprint modules are placeholders; several results are experimental proxies. | Risk/explanations remain advisory and show confidence, coverage, freshness and UNKNOWN explicitly. |
| Phase 4 knowledge security | Implementation reported complete pending review; 321 tests reported passing, but Qdrant/NLP/OCR adapters are environment-blocked and wider dependency audit has findings. | Show capability availability and adapter mode; do not imply production RAG, OCR, or compliance certification. |
| Phase 5 twin/infrastructure | Report says complete pending human review; 137 tests pass, 1 skipped. Docker, Grafana render/runtime, nginx and cluster checks are blocked. Four research experiments are mock-kind; twin state is in-memory and its API has no WebSocket. | Twin pages poll and label every record fictional/synthetic; link out to Grafana instead of rebuilding infrastructure monitoring. |
| Current working tree | Existing branch is `feature/phase5-twin-infrastructure`, with many unrelated modified and untracked paths. This plan does not stage or alter them. | Keep Phase 6 edits scoped to frontend and avoid staging repository-wide changes. |

Reports are evidence written by phase owners, not proof that current services are running. Final assembled compatibility belongs to Claude Code; project acceptance belongs to Copilot.

## 3. Contract inventory and availability

### Backend gateway v1

Contract of record: `backend/contracts/openapi.yaml`, `rest_v1.md`, `events.json`, `dashboard_frames.json`, `event_protocol.md`, and `v1/README.md`.

- REST base: `/api/v1`. Typed collections include agents, sessions, security observations, risk assessments, events, approvals, policies, audit references, models, experiments and benchmarks, dashboard metadata and settings.
- Owner operations include behavior, graph, explainability, MCP review, RAG review, privacy assessment, digital-twin request and report generation. These are typed submissions but **no remote owner adapters ship enabled**; with successful access checks, absent adapters return 501. Do not fabricate result pages or polling APIs.
- Authentication and authorization are injected. Missing access verification fails closed (401/503). The browser must not treat a local demo grant as production identity.
- Collections use limit/offset/sort and response envelopes. Empty successful pages differ from errors. Use request IDs and stable error codes for support context.
- WebSocket `/api/v1/events/ws` is an authorized, read-only, best-effort feed. It requires a bearer-capable client or trusted browser-facing proxy; credentials in query strings are unsupported. Connections expire within five minutes; reconnect and reconcile via REST.
- Event frames contain opaque IDs, category, severity, producer, kind and timestamp, not findings or arbitrary detail. Notifications indicate that an assessment occurred; they do not convey permission or verdict evidence.

### Digital twin v1.0.0

Contract of record: `digital_twin/docs/service_contracts.md`, its `/openapi.json`, and `docs/agent_handoffs/handoff_phase5_opencode.md`.

- Separate service base is `/twin/` through the documented nginx prefix mapping, or a configured direct origin. Do not assume backend `/api/v1` routes proxy twin requests.
- Available surfaces are simulation/scenario CRUD and lifecycle, event/result polling, synthetic dataset generation, policy simulation, benchmark jobs and polling, resources, alerts, and research metadata/results.
- Lifecycle transitions must be enforced in the UI for usability and handled on the server with 409 conflict responses. Benchmark jobs are async (202 then poll); simulation event history is pull-based; there is no twin WS.
- Twin auth is a development stub (`Bearer dev-<org_uuid>`) pending integration. Never enable it as a production credential path.
- Entity views have aggregate counts only. Agent records are registrations/configuration, not execution telemetry. Twin data and datasets are fictional. Research payloads carry limitations/disclaimers and mock-kind labels.
- Benchmark missing/sentinel values (including -1/null for p99) render as “not available”, never as measured zero.

### Owner interfaces with no frontend route

Security identity/policy internals, audit integrity verification, ML inference internals, RAG/vector-store internals, privacy engine operations, and twin implementation details remain owner services or internal ports. The frontend will not call Python modules, databases, Redis, Prometheus internals, or service-private APIs. Integrations must expose an approved versioned browser-facing contract before UI consumption.

## 4. Design strategy

- **Audience:** security operators and researchers, with a high information density but clear evidence provenance.
- **Visual language:** restrained dark navy/graphite workspace, high-contrast neutral surfaces, teal for normal service state, amber for review/unknown, red for blocked/error. Color is always paired with text/icon and accessible contrast.
- **Typography:** system sans stack for offline rendering, tabular numerals for measurements, monospace for IDs and technical metadata. Keep small labels at least 10 CSS px.
- **Layout:** persistent collapsible left navigation, organization context and connection status in the header, page title/description, compact filter/action row, then responsive content grid. Tables remain primary for audit-like metadata; charts answer a specific comparison or trend question.
- **Evidence labels:** every data view carries source, environment, freshness, and state (`Live`, `Recorded`, `Synthetic`, `Mock`, `Unavailable`, `Unknown`) where applicable. Synthetic/mock badges remain visible in charts, tooltips, exports and detail views.
- **Safety UX:** confirmation for side-effecting twin lifecycle and generation calls; clear pending/accepted/failed states; no optimistic “success” before server response; conflict errors explain the current legal action. Do not expose raw prompts, credentials, private content or arbitrary exception text.
- **Accessibility:** keyboard-first navigation, visible focus, semantic landmarks, reduced motion, screen-reader chart summaries and data table alternatives.

## 5. Navigation and page map

1. **Overview** — backend/twin connectivity, recent event metadata, risk coverage/UNKNOWN summary, active simulations. Empty/unavailable states remain explicit.
2. **Security**
   - Events — filterable event table and detail drawer, correlation grouping.
   - Assessments — recorded security and risk observations; assessment detail only where schema provides it.
   - Approvals — read-only approval metadata; no decision controls because no shipped resolution route is specified.
   - Audit — read-only audit references; no integrity-verification claim.
3. **AI Ecosystem**
   - Agents and sessions — registered references and lifecycle metadata.
   - Models — persisted model metadata, with experimental/research provenance.
   - Behavior, graph and explainability — capability/adapter status and submit affordances only when contract is available; no invented findings or result polling.
4. **Knowledge & Privacy** — privacy/RAG operation availability and recorded metadata only; no direct content exposure or UI-side safety verdict.
5. **Digital Twin**
   - Simulations — list, create and legal lifecycle actions.
   - Simulation detail — aggregate synthetic environment, registered agents, event timeline, result.
   - Scenarios & datasets — catalog and bounded deterministic synthetic generation.
   - Policy lab — isolated simulation outputs explicitly labelled synthetic.
   - Benchmarks & research — job state, metrics, hardware/method notes, mock-kind and limitations.
6. **Platform**
   - Service status — backend health/readiness and twin health, separately named.
   - Infrastructure monitoring — external Grafana link when configured; no inferred platform health from twin-only `/metrics`.
   - Settings — read-only API limits/dashboard URLs supported by contract.

Navigation items are hidden or disabled with a reason when a service/route is unavailable; they do not show fabricated demo results.

## 6. Component and source hierarchy

```mermaid
flowchart TD
  App[Next App Router layouts and route pages] --> Shell[Workspace shell: nav, org context, connection status]
  Shell --> Features[Feature pages]
  Features --> Shared[Shared UI: tables, filters, state banners, evidence badges, dialogs]
  Features --> Hooks[Feature hooks: query, mutation, polling, websocket lifecycle]
  Hooks --> Services[Typed services: gateway client, twin client, event stream]
  Services --> Contracts[Zod-validated DTOs and generated OpenAPI types]
  Services --> Rest[(Gateway REST v1)]
  Services --> Twin[(Digital Twin REST v1)]
  Services --> Ws[(Gateway dashboard WebSocket)]
  Features --> Viz[Visualization adapters: chart, timeline, aggregate graph]
  Viz --> Shared
  Store[Zustand: ephemeral view state only] --> Features
  Query[TanStack Query: remote cache and async state] --> Hooks
```

Proposed directory ownership within the user-scoped frontend paths:

```text
src/app/                 route groups, layouts, loading/error boundaries
src/components/shell/    navigation, header, page frame
src/components/ui/       accessible primitives and design system
src/components/data/     data tables, filters, pagination, state labels
src/components/viz/      charts and domain visualizations
src/features/<domain>/   page sections and domain-specific components
src/hooks/               query/mutation, polling and stream hooks
src/services/            typed gateway/twin clients and transport adapters
src/store/               ephemeral UI preferences and selected filters
src/types/               API DTOs, discriminated unions, view models
src/utils/               formatters, safe error mapping, provenance helpers
src/lib/                 providers, env validation, shared configuration
src/styles/              tokens and global styles
tests/                   unit, component and browser acceptance tests
```

## 7. State and data-flow strategy

- **Server Components by default** for route composition and static explanatory content. Add client boundaries only for interactive controls, tables, charts, WebSockets and forms.
- **TanStack Query owns remote state**: keyed by service, organization context from verified session, resource and filter. Use explicit stale times, abort signals, bounded retries only for idempotent reads, and no retry on authorization denials or side-effecting POSTs.
- **Zustand owns ephemeral client state only**: sidebar collapse, active view filters, chart/table presentation, selected entity IDs. Never store bearer tokens, trusted roles, organization authority, risk scores as authorization, or duplicated server records there.
- **Typed transport**: derive OpenAPI types from the frozen backend spec; validate untrusted JSON at runtime with Zod at the service boundary. Keep hand-authored twin DTOs generated from twin `/openapi.json` when checked-in contract availability is established. Separate gateway and twin clients, base URLs, auth adapters, error types and query keys.
- **Pagination and errors**: use backend envelopes and twin `Page` schemas directly; preserve request/correlation IDs; map stable codes to concise messages. Distinguish loading, empty, denied, unavailable, unimplemented and malformed payloads.
- **Realtime**: gateway events update/invalidate matching metadata queries; REST remains canonical history. Reconnect with capped backoff and fresh authorized session, then reconcile by REST. Do not send arbitrary socket commands. Twin updates use polling with visibility-aware intervals and cancellation.
- **Mutations**: no optimistic transitions for security or lifecycle actions. Invalidate the affected query only after server acknowledgement. Reconcile uncertain submissions by documented reads where possible; don't auto-resubmit non-idempotent creates.

## 8. Visualization architecture

| View | Primary rendering | Decision |
|---|---|---|
| Events, approvals, audit refs, agents, experiments | Accessible server-paginated tables (TanStack Table) | Sort/filter/pagination remain contract-aligned; row details contain only schema fields. |
| Risk observations | Recharts small multiples for historical numeric measures only when real stored values exist; otherwise state cards and UNKNOWN coverage | Do not convert a categorical/unknown state into a numeric zero. Always show timestamp, provenance, confidence/freshness if supplied. |
| Twin timeline | Virtualizable chronological list/table with correlation grouping | Poll API pages; synthetic badge remains pinned. |
| Twin benchmarks/research | Recharts for supported scalar comparisons/time series; table below every chart | Label experiment kind, seed, sample count, hardware, unit, disclaimer and unavailable sentinels. |
| Dataset counts | Aggregate bar chart and count cards by entity kind | No entity geometry exists; never imply spatial graph/layout. |
| Agent/system relationships | React Flow only if a future API supplies typed nodes/edges and intended interaction | Current contracts do not supply graph layout/telemetry; no graph canvas in the first delivery. |
| Dense high-frequency plots | Apache ECharts only if profiling proves SVG/Recharts insufficient | Optional dependency; Apache-2.0 notice retained; defer until a concrete need. |
| Cytoscape.js | Not planned | No current UI asks for large graph algorithms or graph analytics beyond supplied metadata. |

All charts require textual title, unit, source badge, empty/error state, accessible summary and tabular equivalent. Downsampling must preserve units and mark aggregation windows.

## 9. Dependency analysis (reviewed 2026-12-06)

Versions below are registry latest stable versions observed during this architecture review; pin exact versions and commit the lockfile at implementation time after a clean compatibility install. Patch tags can change after this review.

| Package / choice | Observed stable | License / compatibility assessment | Recommendation |
|---|---:|---|---|
| Next.js | 16.5.0 | MIT; App Router; current support policy prefers Active/Maintenance LTS. Requires supported Node runtime. | Adopt; confirm Node runtime/image target before pin. |
| React / React DOM | 19.3.1 | MIT; use matching versions. | Adopt with Next's supported React range; verify peer constraints on install. |
| TypeScript | 7.0.2 | Apache-2.0; Next supports TS. | Adopt strict mode; verify Next/tooling support for TS 7 before pin; use latest supported line if needed. |
| Tailwind CSS | 4.3.5 | MIT; v4 changes setup compared with v3. | Adopt v4 only with matching PostCSS/Next config and shadcn generated primitives. |
| shadcn CLI + Radix primitives | shadcn 4.24.1; `@radix-ui/react-dialog` 1.3.1 (example primitive) | CLI/code generation, not one runtime kit version; MIT. Review each generated component's dependencies. | Use selectively; generated code stays owned in repo and is accessible. |
| Lucide React | 1.88.0 | ISC. | Adopt for consistent icons. |
| TanStack Query | 5.108.5 | MIT; transport agnostic and supports polling/reconnect patterns. | Adopt for remote cache. |
| TanStack Table | 9.3.1 | MIT; headless, styling owned by app. | Adopt for dense metadata tables; verify v9 API stability before use. |
| Zustand | 5.1.0 | MIT; warning against using global store as RSC server state. | Adopt only for ephemeral UI state; create per-client store boundaries. |
| React Hook Form + Zod | 7.89.0 + 4.6.7 | MIT; broad React/TS compatibility. | Adopt for validated forms; Zod also validates remote boundary payloads. |
| Recharts | 3.11.3 | MIT; SVG React charting. | Default chart layer for modest dashboard data. |
| Apache ECharts | 6.1.0 | Apache-2.0; powerful, larger canvas-oriented layer. | Defer; add only for a measured high-density need and include notices. |
| React Flow (`@xyflow/react`) | 13.0.3 | MIT; React-based interactive node editor. | Defer until API supplies graph data; can be dynamically loaded. |
| Cytoscape.js | Latest stable at install | MIT; network graph renderer/analysis. | Not selected; overlaps React Flow and lacks current contract need. |
| Motion (`motion` package) | 15.0.1 | MIT. | Optional subtle transitions; respect reduced-motion and avoid security signal animation. |
| Vitest + Testing Library | Vitest 5.1.2; Testing Library latest stable at install | MIT; Vite transform stack can be separate from Next build. | Use for unit/component checks if compatible Next aliases are straightforward. |
| Playwright (`@playwright/test`) | 1.65.2 | Apache-2.0; browser binaries add setup cost. | Use for critical navigation, error-state and twin lifecycle browser flows. |

The proposed stack is compatible in principle around React 19 and Next 16, but exact peer compatibility, accessibility behavior, security advisories, Node support, and transitive licenses must be checked together from the final lockfile before installation/acceptance. Avoid installing both ECharts and Cytoscape/React Flow without a shipped feature need.

## 10. Measurable acceptance criteria

1. **Contract fidelity:** all implemented gateway requests/responses validate against frozen v1 schemas; twin requests/responses validate against pinned twin OpenAPI. No UI sends tenant override fields or socket credentials in query strings.
2. **Evidence provenance:** 100% of synthetic/mock research views carry persistent visible labels in page, chart, tooltip and table/export. Benchmark `null`/`-1` values never render as zero.
3. **Unavailable behavior:** 401, 403, 409, 422, 429, 501, 503, timeout, malformed payload and disconnected WebSocket each produce a distinct, non-crashing state; 501 never becomes an empty-success result.
4. **Authorization UX:** no approval/policy mutation, server authorization, or capability grant is implemented in the frontend. No caller-selected organization ID is treated as trusted context.
5. **Realtime integrity:** gateway feed is read-only, reconnects within bounded backoff, deduplicates event IDs, and reconciles via REST after reconnect; twin views use polling only.
6. **Lifecycle correctness:** only server-documented legal twin transitions are offered; 409 leaves state consistent with a refetched resource; side-effecting actions are not auto-retried.
7. **Accessibility:** keyboard completes all primary flows; focus visibility, semantic labels, reduced-motion behavior, non-color status indicators and chart table alternatives pass automated and manual review.
8. **Responsive UX:** navigation and data views remain usable at 360 px, 768 px and 1280 px viewports without horizontal page overflow (wide data tables may scroll within their region).
9. **Performance target:** production initial route JS ≤250 KB gzip excluding lazy visualization chunks; overview LCP ≤2.5 s on the agreed CI profile; heavy chart libraries load only on routes that need them.
10. **Quality gates:** strict TypeScript and lint clean; unit/component tests cover transport/error mapping, provenance labels and legal transition helpers; Playwright covers one principal flow per route group. Report exact commands/results; do not claim tests before running them.

## 11. Implementation roadmap

1. **Foundation and dependency lock** — confirm Node/runtime target; install compatible exact package set; establish strict TypeScript, Tailwind tokens, providers, route shell, accessible primitives, error/loading boundaries. Gate: clean production build and dependency/license inventory.
2. **Contracts and service clients** — generate gateway types from frozen OpenAPI; establish separate gateway/twin transport, Zod response guards, request IDs, bounded timeouts and error mapping; record unavailable capabilities. Gate: fixtures validate and 401/501/503 are distinct.
3. **Core operator views** — overview, events, risk/assessment metadata, agents/sessions, approvals/audit read-only, settings/service status. Gate: all real data only, robust empty/unknown/unavailable states, query caching/pagination.
4. **Twin workspace** — scenario selection, create/list/detail, legal lifecycle controls, poll events/results, dataset aggregates and benchmark job polling. Gate: synthetic labeling, conflict handling, no unsafe retries.
5. **Research visualization** — provenance-aware charts/tables, mock-kind treatment, limitations/hardware/sample metadata. Gate: chart/table consistency and missing-value handling.
6. **Realtime and responsive/accessibility pass** — gateway WebSocket auth transport, dedupe/reconcile, responsive layouts and reduced motion. Gate: reconnect test against contract harness and manual keyboard/screen reader review.
7. **Frontend verification and handoff** — run requested frontend tests/build/a11y checks, document actual results and known limitations, produce Claude handoff describing exact consumed versions and unavailable services. No cross-service integration or deployment claim in Phase 6.

## 12. Architecture diagrams

### Runtime and trust boundaries

```mermaid
sequenceDiagram
  actor Operator
  participant UI as Next.js browser UI
  participant GW as Gateway REST / dashboard WS v1
  participant DT as Digital Twin REST v1
  Operator->>UI: select view / action
  UI->>GW: authorized metadata request with session transport
  GW-->>UI: typed envelope or stable error
  UI->>DT: separate twin request (when twin view is selected)
  DT-->>UI: synthetic response / TwinError
  UI->>GW: read-only dashboard WebSocket (optional)
  GW-->>UI: filtered event metadata
  Note over UI,DT: No browser-side policy authority; no secrets or raw sensitive payloads
```

### Route and domain ownership

```mermaid
flowchart LR
  Nav[Operator navigation] --> Core[Gateway metadata views]
  Nav --> Twin[Twin research workspace]
  Nav --> Platform[Health and external Grafana link]
  Core --> GREST[Backend REST v1]
  Core --> GWS[Gateway event WebSocket]
  Twin --> TREST[Digital Twin REST v1]
  Platform --> Health[Backend and twin health endpoints]
  Platform --> Grafana[Configured Grafana link]
  GREST --> State[Live data or explicit 401/403/501/503/UNKNOWN]
  TREST --> Fictional[Fictional synthetic data + mock-kind disclosures]
```

## 13. Open decisions before implementation

- Which supported Node LTS/runtime is guaranteed by the frontend container and developer environment?
- What browser-safe production authentication/session transport will Claude/integration provide for REST and bearer-capable WebSocket? The frozen contract does not permit query-string credentials.
- Where will the generated twin OpenAPI snapshot be pinned for reproducible type generation?
- Which design tokens/brand assets, if any, are approved beyond the existing SVG logo?

These decisions do not block this architecture proposal. They must be resolved before the dependent build, auth transport, or generated twin client work.
