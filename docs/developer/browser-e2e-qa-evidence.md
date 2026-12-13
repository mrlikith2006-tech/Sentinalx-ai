# Browser E2E QA Evidence — Phase 7

Scope: `frontend/` browser workflows driven by Playwright (`playwright-core`
1.65.2, already a devDependency). QA owner: GitHub Copilot.
Branch: `feature/quality-assurance`.

## Harness

| File | Role |
|---|---|
| `frontend/tests/e2e/run.mjs` | Matrix runner: browser×viewport plan, artifact capture, JSON report, `--mode mock|live` |
| `frontend/tests/e2e/fixtures.mjs` | Deterministic synthetic route mocks (session, org switch, Gateway collections, Twin API, `/api/v1/events/ws` WebSocket) |
| `frontend/tests/e2e/workflows.mjs` | 26 workflow definitions covering all 30 requested areas + 18-route smoke matrix |
| `tests/end_to_end/test_browser_full_system.py` | Phase 8 placeholders — `requires_integrated_system`, skip unless `SENTINEL_E2E_URL`; invokes the same runner in `--mode=live` (no mocks) |
| `frontend/package.json` | `npm run test:e2e` |

Run (Phase 7, mock mode):

```bash
cd frontend
npm run dev -- -p 3118   # .env.local supplies auth/WS/twin-proxy paths
npm run test:e2e         # or --browser/--viewport/--suite/--only filters
```

`.env.local` (git-ignored) must define `NEXT_PUBLIC_AUTH_{SESSION,LOGIN,
LOGOUT,ORGANIZATION}_PATH`, `NEXT_PUBLIC_EVENTS_WS_PATH=/api/v1/events/ws`,
`NEXT_PUBLIC_API_BASE_URL=/api/v1`, `NEXT_PUBLIC_ENABLE_API_MOCKS=false`,
`TWIN_VERIFIED_PROXY_ENABLED=true`. Without them the app correctly reports
"Authentication service unavailable" / read-only Twin catalog — verified
during harness bring-up.

## Execution matrix and actual results

Command: `node tests/e2e/run.mjs` against `next dev` on
`http://localhost:3118` (localhost origin required — Next 16 dev blocks
cross-origin `/_next/hmr` from `127.0.0.1`).

| Browser | Version | Viewports run | Result |
|---|---|---|---|
| Chrome (channel) | 158.0.8127.109 | desktop, laptop, tablet, mobile | 100 passed |
| Edge (channel, Chromium) | 158.0.4370.61 | desktop | 18 passed |
| Firefox | 159.0 | desktop | 35 passed |
| WebKit | 27.2 | desktop | 18 passed |

**Total: 171 passed, 0 failed, 0 blocked** (report:
`frontend/test-artifacts/e2e-2026-12-13T06-55-40-849Z/e2e-report.json`).

Per-cell counts: chrome/desktop 44 (18 smoke + 26 workflows),
chrome/laptop 18, chrome/tablet 18, chrome/mobile 20 (18 smoke + theme +
responsive-navigation), firefox/desktop 35 (18 smoke + 17 cross-browser
workflows), msedge/desktop 18, webkit/desktop 18.

## Area coverage (30 requested)

1–4 startup/login/logout/session-expiry, 5 dashboard, 6 org switching
(`/auth/organization` POST verified, session re-scoped), 7 threat
monitoring (table/chart/dialog), 8–9 agent inventory + detail navigation,
10–11 zero-trust approvals read-only (no approve/reject controls),
12–18 intelligence/RAG/privacy pages render with honest states,
19 twin lifecycle (start/pause/resume + cancel confirmation dialog,
verified action sequence), 20–21 research lab + benchmark sections,
22 infrastructure health via dashboard/settings surfaces, 23 audit
center, 24 reports preview + JSON download artifact, 25 settings
preferences (select → Save → `data-theme` flips), 26 global search
navigation, 27 notifications (synthetic WS `dashboard.event` → unread →
mark-read), 28 theme toggle, 29 API-failure → unavailable → retry
recovery, 30 mobile/tablet navigation drawer.

## Artifacts

Screenshots per smoke route and per workflow failure; Playwright traces
(`*-trace.zip`) on workflow failures; `e2e-report.json` summary. All
artifacts come from actual browser runs only. `test-artifacts/` is
git-ignored.

## Phase 8 separation

`tests/end_to_end/test_browser_full_system.py` is marked
`requires_integrated_system` + `skipif(!SENTINEL_E2E_URL)`; collected run
shows **4 skipped, 0 run** — no integrated system exists yet. When
`SENTINEL_E2E_URL` is set in an authorized environment, the tests invoke
`run.mjs --mode=live` (route mocks disabled) for smoke + workflows.
`tests/end_to_end/test_full_system_smoke.py` remains the API-level
placeholder.

## Defects and observations

- **No product defects confirmed.** All observed failures were
  test-harness issues, fixed test-side:
  - Module-level mock agent IDs leaked org-B fixtures across tests
    (deterministic `agent-inventory` failure) → moved into per-test state.
  - `page()` helper shadowed by Playwright `page` param in twin routes.
  - Settings preferences require an explicit "Save preferences" click.
  - Real clicks can land before hydration attaches handlers → bounded
    retries + `networkidle` settle in `gotoApp`.
  - `NEXT_PUBLIC_EVENTS_WS_PATH` unset → no WS; documented in `.env.local`.
  - `TWIN_VERIFIED_PROXY_ENABLED` unset → Twin controls correctly hidden
    (read-only catalog); enabled for the controls workflow.
- WebKit 27.2 and Firefox 159 ran successfully via the repo's bundled
  browsers (`PLAYWRIGHT_BROWSERS_PATH=.test-dist/playwright-browsers`,
  auto-detected by the runner).
- Earlier blocked run (before the env fix) is superseded; nothing was
  fabricated — every reported result above is from the final green run.

## Limitations (honest)

- **Mock-mode only for Phase 7**: all API/WebSocket traffic is intercepted
  synthetic fixtures; no real backend, identity provider, or Twin service
  was exercised. Config validity ≠ integration.
- Dev-server (`next dev`) execution; production `next build && next start`
  not exercised in this pass.
- Workflow assertions cover the listed interactions; pixel-level visual
  regression and real IdP redirects are out of scope.
- Mobile/tablet coverage is Chromium-only (viewport + touch); Firefox
  mobile emulation not run.
- Residual flake risk: dev-mode compile latency; timeouts are bounded
  (30s) and retries exist for hydration races.
