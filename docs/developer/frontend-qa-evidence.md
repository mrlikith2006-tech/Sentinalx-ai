# Frontend QA Evidence — Phase 6

Scope: `frontend/` — data-integrity logic, presentation components, and
service layer. Owner: OpenCode. QA owner: GitHub Copilot.
Branch: `feature/quality-assurance`.

Harness: the project's existing `node --test` runner on compiled
`.test-dist/` output (tsconfig.test.json, compile-only). React components
are rendered in jsdom via `react-dom/client` — the same stack the
pre-existing frontend tests use. Vitest/RTL were evaluated but the
project's established harness is `node:test` + jsdom + `@testing-library`
queries, so QA tests extend that stack rather than introducing a second
runner. `next/link` and `next/navigation` are resolved to deterministic
local stubs (`tests/stubs/`) because component tests must not boot a Next
server.

## Suites added (99 tests, all passing)

| Suite | Tests | Coverage |
|---|---|---|
| `frontend/tests/qa-data-integrity.test.ts` | 56 | collection filters/pagination/sorting contracts, display preferences schema + corrupt-storage fallback, app store notifications/preferences, navigation config integrity, dashboard metric honesty, event model (severity/category/search/CSV export), audit model category coverage, report catalog provenance, advisory-only explanation schema, benchmark `measured()` honesty, privacy-safe presentation, notification mapping |
| `frontend/tests/qa-components.test.tsx` | 22 | honest dashboard states (Unavailable never renders as zero), ChartState precedence, TrendChart SVG + unusable-timestamp fallback, DistributionChart zero categories, DashboardFreshness mock/stale labelling, SectionError/DataUnavailable ARIA, report preview metadata/rows/limitations, explanation advisory labels + missing evidence, event visualizations + detail drawer, MCP/RAG/Privacy preview panels, benchmark charts, display-preferences form persistence, session provider notices, ProtectedRoute authz matrix, display-only permission claims |
| `frontend/tests/qa-services.test.ts` | 21 | authenticated transport scope enforcement, twin health probe (parse/HTTP/schema), global search categories + org-scoped event rows + exact links, live report assembly per surface, cross-org rejection, count-only audit summary, unavailable-service labelling, archive-only report ids, development mock adapter gating |

## Requirement coverage (32 areas)

- **Layout/navigation/sidebar/theme/responsive**: navigation-config
  integrity (titles, hrefs, icons, availability flags, shell-exempt
  public paths, exact/nested path matching). Responsive breakpoints are
  CSS-level — flagged as unsupported interaction, see limitations.
- **Auth forms/session/protected routes**: ProtectedRoute redirect to
  login with `returnTo`, denied sessions → access-denied, mock sessions
  blocked unless preview allowed; session notices (expired/expiring);
  IdentitySummary masks email and labels mock identity.
- **API client/schema validation**: zod strict schemas throughout;
  ApiClient/authenticatedFetch same-origin + credential-bearing
  rejection; response schema-mismatch rejection; abort-signal handling.
- **Caching/org switching**: display preferences read/persist with
  corrupt-storage fallback; query keys centralized; organization scoping
  enforced on every service row (events, reports).
- **WebSocket/notifications**: `notificationScope` binds session +
  org; dedupe by scope+id; cap 50; `notificationForFrame` maps known
  kinds only; `fromLiveFrame` carries severity/category.
- **Search/metrics/tables/pagination/filtering/sorting**: allowlisted
  filter params only; pagination clamps to contract bounds; local
  paginate/sort non-mutating; `toApiSort` contract keys only; sort nulls
  last.
- **Forms/confirmation/loading/empty/error/status**: display-preferences
  form persists valid theme changes and rejects invalid input via schema;
  loading/error/empty/unavailable states distinguished in components.
- **Charts/graphs/reports/exports**: TrendChart/DistributionChart/
  benchmark charts render only recorded data; CSV export escapes formula
  injection (`spreadsheetCell`) and quotes cells; report catalog declares
  live/archive/unavailable modes truthfully; archive index over
  committed archives only.
- **Simulation controls/approvals**: preview panels (MCP/RAG/Privacy)
  render fixture states without implying grants; explanation schema
  rejects causal claims, non-advisory flags and authorization effects.

## Core invariants verified

- **Unavailable ≠ zero/healthy**: `DashboardMetric` renders `Unavailable`
  (never `0`), `pageCount` distinguishes complete/partial/absent pages,
  `ChartState` prefers unavailable detail over empty, infrastructure
  report marks non-gateway services unavailable, benchmark `measured()`
  drops missing/sentinel/out-of-range values.
- **Mock data labelled**: `DashboardFreshness` labels mock source and
  stale cache distinctly; `IdentitySummary` labels mock identity;
  development mock adapter requires `NODE_ENV=development` AND
  `NEXT_PUBLIC_ENABLE_API_MOCKS=true`, serves only empty labelled
  collections, refuses non-GET/non-collection paths.
- **Frontend permission checks are display-only**: session claims are
  informational; `ProtectedRoute` is UX gating, not authorization — the
  explanation schema and preview panels enforce that no frontend surface
  can express an authorization effect.
- **Data fidelity**: reports carry provenance fields; audit report emits
  count-only summaries (never raw history); cross-organization event
  payloads rejected; `reportMetadata` keeps org reference separate from
  name.

## Actual results

- New QA suites: **99 passed, 0 failed** (`node --test` on the three
  compiled files).
- Full frontend suite (`npm test`): **147 passed, 0 failed**
  (48 pre-existing + 99 new).
- Coverage (`npm run test:coverage`, 11 core lib/component modules):
  **92.18% lines / 85.68% branches / 84.55% functions** — exceeds the
  85% line-coverage target. Highlights: schemas 100%, query-keys 100%,
  config 100%, privacy-presentation 100%, metrics 100% lines; weakest
  is `authentication.js` service (~81% lines — token-refresh edge paths).
- `npm run typecheck`: clean. `npx eslint tests/`: clean.
  `npx prettier --check`: clean after formatting.

## Limitations (honest)

- **No real browser**: jsdom rendering only; no layout/paint, no real
  pointer events, no CSS breakpoint behavior. Responsive navigation and
  visual regression are **unsupported interactions** in this harness —
  `tests/accessibility-browser.mjs` exists for browser-level checks but
  was not extended here.
- **Next.js stubbed**: `next/link`/`next/navigation` are local stubs;
  App Router behaviors (server components, route handlers, middleware)
  are not exercised. `next build` was not run in this QA pass.
- **Vitest/RTL not used**: project convention is `node:test`; the ask
  said "where compatible" — the existing harness was kept for consistency.
- **WebSocket lifecycle**: tested at the frame-mapping/notification
  level with synthetic frames; no live socket server exercised.
- **Chart rendering**: SVG/DOM output asserted structurally; pixel-level
  correctness not verified.
- **No defects confirmed for OpenCode** in the covered surface; schema
  strictness, org scoping and honest-state behavior all held.
