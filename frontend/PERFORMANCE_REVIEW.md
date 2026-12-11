# SentinelAI X frontend performance review

Review date: 2026-12-10. Branch: `feature/frontend`.

## Changes and scope

- The App Router already splits route entry points. The shared shell now loads global search on first use. Most sidebar links fetch route code on navigation. The Threat Monitoring to Graph Intelligence path retains prefetching after a trial without prefetching showed substantially slower first navigation.
- Graph exploration splits Cytoscape from its route shell and reserves space during fixture and canvas loading. Snapshot comparison uses sets for identifier matching. Search is deferred, the renderer limits each view to 500 nodes and 1,500 edges, and paginated tables and filtered export retain the full matching data. The compact public fixture preserves the same parsed values and reduces decoded JSON size from 791,567 to 421,998 bytes. The fixture and graph engine load only inside graph exploration.
- Recorded benchmark workspaces load near the viewport, with an explicit keyboard-operable load action and a loading skeleton. The Digital Twin and Research Laboratory share the same implementation.
- The threat view caps its mounted table at 50 rows for desktop and mobile. Contiguous local pages cover all currently loaded records, alongside the existing server-side pagination. A native paginated table keeps keyboard and screen-reader access to rows. Additional row virtualization would add focus and measurement complexity for a maximum merged window of 300 records. Chart and export data use the full filtered window. Chart category counts and summary metrics each use one pass. Typing a filter can defer the more expensive view updates.
- Live events are deduplicated and published in short batches. Each publish updates the scoped notification store once, and shell and dashboard consumers subscribe to connection state independently of event rows. The session boundary still cancels authenticated requests, clears caches, closes the socket, and discards pending batches. The shared TanStack Query client retains request deduplication and caching within the verified session scope. Manual threat refresh targets event and agent data.
- The application uses system font fallbacks without downloading a font. Existing SVG branding remains local. Changes use the existing framework and dependencies.

## Measurement method

The same Playwright script ran before and after against Next.js production builds on Windows 10.0.26300 (x64), Intel Core i7-14650HX, 24 logical CPUs, 15.7 GiB system RAM, Node 24.16.0, and Chromium 158.0.8127.108. The browser was headless with a fresh context per run, dark mode, reduced motion, and no artificial network or CPU throttling. The server and synthetic API and socket fixtures ran on the same machine. There were three runs per desktop route at 1366×768 and one mobile-width threat run at 390×844. The threat page used 100 REST events and a burst of 125 additional events. The initial graph snapshot contained 42 nodes and 81 edges.

Load latency is Navigation Timing’s load event end relative to navigation start. LCP and CLS come from browser performance observers. Interaction latency is the largest measured Event Timing duration for the sampled actions, with a 16 ms observer threshold. This small local sample does not estimate field INP. Route navigation time runs from the automated click call to the destination heading. The chart, table, and graph readiness proxies run from network response end to the first matched DOM element plus two animation frames. The table threshold is 50 mounted rows. The graph proxy uses the first mounted canvas. These include client work and scheduling. They do not isolate pure render CPU time.

Live burst latency includes Playwright delivery and waiting overhead. Long-task overhead counts main-thread tasks of at least 50 ms after the burst starts, through a 200 ms observation period after the count appears. Browser memory is sampled with Chrome DevTools Protocol and reports used JavaScript heap for the inspected target. It excludes browser-wide RAM, GPU memory, and system memory. Production bundle totals sum emitted JavaScript and CSS from `.next/static/chunks`. The gzip column compresses each file independently as a comparable size estimate. Per-route scripts use Chromium’s encoded response bytes during the initial observation period, including any background prefetch.

## Measured results

Desktop values are medians of three runs. Mobile values are single-run observations.

- **Production assets.** JavaScript changed from 2,113,960 to 2,139,105 bytes raw and from 657,565 to 667,532 bytes gzip. CSS changed from 165,726 to 165,786 bytes raw and from 34,886 to 33,803 bytes gzip. The total compressed build grew 1.3%, while initial script transfer fell on every sampled route.
- **Public design system, desktop.** Initial script transfer fell from 274 to 266 KiB. Load event time increased from 121 to 143 ms. LCP fell from 560 to 156 ms. CLS remained 0. The JavaScript heap snapshot fell from 7.80 to 7.14 MiB.
- **Threat Monitoring, desktop.** Initial script transfer fell from 399 to 294 KiB. Load event time fell from 159 to 97 ms, LCP from 388 to 196 ms, and JavaScript heap from 9.92 to 9.38 MiB. CLS remained 0.022. From the first event response, the chart and 50th table row reached their readiness mark together, in 133 ms before and 59 ms after. The mounted table fell from 100 to 50 initial rows and from 225 to 50 after the burst.
- **Graph Intelligence, desktop.** Initial script transfer fell from 522 to 419 KiB. Load event time fell from 176 to 97 ms, LCP from 484 to 188 ms, and JavaScript heap from 15.50 to 14.49 MiB. Graph readiness after the fixture response changed from 490 to 437 ms. CLS fell from 0.1325 to 0.0014 after reserving loading space. Selective prefetching reduced Threat Monitoring to Graph Intelligence navigation from 92 to 45 ms on the tested path. An intermediate build with no sidebar prefetch took 837 ms on that same path.
- **Threat Monitoring, mobile width.** Initial script transfer fell from 290 to 283 KiB. Load event time fell from 135 to 91 ms, LCP from 440 to 192 ms, and JavaScript heap from 10.85 to 9.13 MiB. CLS remained 0.044. The chart and table reached their readiness mark together, in 149 ms before and 61 ms after.
- **Live event processing.** After sending 125 frames, desktop time to the updated count fell from 1,043 to 60 ms. The mobile-width sample fell from 1,584 to 72 ms. Both builds recorded zero long tasks in the sampled burst windows.
- **Targets and verification.** The final local sample had a maximum LCP of 272 ms and CLS of 0.044. The baseline desktop threat runs recorded longest qualifying interaction durations of 88–96 ms. The final sample recorded no interaction entries at the observer’s threshold, so no numeric after value or field INP is available. The unit and component suite passed 38 tests. The default production build and TypeScript checks passed. The development browser suite passed 294 layout checks, 90 axe scans, and six keyboard scenarios after the main changes. A focused rerun after the graph loading placeholder change passed 56 layout checks, 22 scans, and six keyboard scenarios.

These measurements cover a local synthetic workload, a single Chromium build, and one physical computer. They do not establish performance over a real network, on a physical mobile device, or with populated integrated services. The mobile sample has no statistical uncertainty estimate, and the graph renderer cap is a safeguard rather than a measured production capacity.

## Reproduction

From `frontend/`, set the following in a temporary PowerShell session. The browser runner supplies synthetic responses on loopback. Use the ordinary deployment configuration for release builds.

```powershell
$env:NEXT_PUBLIC_AUTH_SESSION_PATH = '/auth/session'
$env:NEXT_PUBLIC_AUTH_LOGIN_PATH = '/auth/login'
$env:NEXT_PUBLIC_AUTH_LOGOUT_PATH = '/auth/logout'
$env:NEXT_PUBLIC_AUTH_ORGANIZATION_PATH = '/auth/organization'
$env:NEXT_PUBLIC_EVENTS_WS_PATH = '/api/v1/events/ws'
npm run build
npm run start -- --hostname 127.0.0.1 --port 3114
```

In a separate terminal, run `npm run test:performance`. It emits the raw samples as JSON. Production build output and any measurements in `.test-dist` are generated artifacts.
