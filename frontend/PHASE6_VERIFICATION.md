# Phase 6 frontend verification

Review date: 2026-12-11. Branch: `feature/frontend`. Scope: `frontend/`.

## Result

The frontend was checked with its local development preview and a production build backed by loopback Playwright fixtures. No final cross-service integration or project-wide CI/CD changes were performed.

- **Core coverage.** 48 tests passed. Node's V8 coverage reported **90.41% lines**, **82.20% branches**, and **78.86% functions** over the 11 compiled modules listed in `scripts/core-coverage.mjs`. The 85% line gate passed. These modules cover the authenticated transport, API schemas and errors, query keys, browser authentication, session controller, privacy presentation, WebSocket lifecycle, and dashboard metric calculations. The figure does not represent every frontend component, hook, adapter, or render path.
- **Static and build checks.** The production compilation and the full frontend TypeScript and ESLint checks passed. The generated OpenAPI types matched an independently generated copy after normalizing line endings. The initial Prettier check flagged 162 files. See the formatting follow-up for the passing rerun.
- **Dependency and secret checks.** `npm audit` reported zero known advisories across the installed production and development dependency tree. The frontend scanner reported zero matches across 221 files for its supported high-confidence credential formats. It scans source, configuration, documentation, and text fixtures and excludes dependencies, Git history, generated builds, and test-output caches. It does not detect arbitrary secrets.

## Application coverage

- **React component and API tests.** React Testing Library covered focus behavior, accessible validation, dialogs, loading and error states, pagination, sorting, selection, controls, and literal text rendering. Core tests checked accepted and rejected requests, response schema mismatches, error sanitization, retries, timeouts and cancellations, authenticated request scope, IdP destination checks, session expiration, organization switches, and socket transitions. The dashboard tests verify UTC day buckets and distinguish partial, empty, and unavailable counts.
- **Chromium production workflows.** The browser rendered an unavailable dashboard, matched chart counts to two authorized synthetic events, inspected their table and detail dialog, searched for a graph route, rendered the canvas, and filtered nodes. The live feed reconnected after a synthetic restart, updated the notification center, and moved to unavailable after a malformed frame. Additional workflows verified read-only approval references, Twin start/pause/resume and cancel confirmation, an archived JSON report download, recovery after a synthetic Gateway failure, and an HTTP 403 report denial with no success receipt.
- **Authentication and isolation.** The separate production browser suite verified response headers, ignored development mock flags in production, masked contact information, removed previous-organization data while a switch was pending, and stopped protected requests after logout. Real IdP and server-side session revocation were outside the fixture environment.
- **Browser compatibility.** Chrome 158.0.8127.109 completed the production workflows. Edge 158.0.4370.61, Playwright Firefox 159.0, and Playwright WebKit 27.2 passed the focused threat chart, table and detail, search, and graph checks. Playwright WebKit provides engine coverage on Windows. Physical devices and Safari were outside the matrix.
- **Navigation, reflow, and accessibility.** The Chromium development preview exercised all 16 primary navigation targets and five public or identity views. Across seven viewport sizes and both themes, all 294 layout checks, 90 axe scans, and six keyboard scenarios passed. The scans reported no violations in the tested states and do not establish full accessibility conformance.
- **Research provenance.** Browser export assertions use the committed archive and check the exported report shape. Operational fixture records remain synthetic. These tests verify display and transport behavior and do not reproduce or independently validate reported research results.

## Defects corrected

- Browser-initiated WebSocket protocol rejection now uses an allowed application close code, and malformed input reaches the unavailable state. This is checked in both the unit and Chromium workflows.
- Gateway timeouts and caller cancellation remain distinguishable when the response has started and its body read is interrupted.
- Dashboard grouping and Threat Monitoring filtering use UTC dates for offset timestamps. Event and service chronology use actual timestamps.
- Removed a trailing unclosed stylesheet rule and unused frontend symbols surfaced by the static checks.

## Performance rerun

The production benchmark ran on Windows 10.0.26300 x64, Intel Core i7-14650HX with 24 logical CPUs, 15.7 GiB RAM, Node 24.16.0, and headless Chrome 158.0.8127.109. It used three desktop runs per route at 1366×768, one 390×844 threat view, no artificial throttling, 100 synthetic REST events, and a 125-frame burst.

- Emitted JavaScript was 2,139,575 bytes raw and 667,683 bytes gzip. CSS was 165,786 bytes raw and 33,803 bytes gzip.
- Median desktop load times were 173 ms for the design system, 230 ms for Threat Monitoring, and 236 ms for Graph Intelligence. Their median LCP values were 636, 572, and 524 ms. The mobile-width Threat Monitoring run measured 178 ms load and 476 ms LCP.
- Maximum CLS in the sampled routes was 0.044. Desktop Threat Monitoring took a median of 123 ms to show the updated burst count, and the measured route transition took 142 ms. The desktop median qualifying Event Timing duration was 32 ms and the single mobile-width value was 16 ms. This sample is insufficient to infer field INP.
- Measured Threat Monitoring JavaScript heap was about 9.49 MiB on desktop and 9.48 MiB at mobile width. Measurement definitions and the benchmark workload are in [the performance review](./PERFORMANCE_REVIEW.md).

## Outstanding integration and verification limits

The checked-in Gateway contract exposes read-only approval references. It provides no decision endpoint or sufficient metadata for a pending queue, so approval and rejection controls remain unavailable. Published contract limits for the other services are documented in [the integration handoff](./src/services/CONTRACT_STATUS_FOR_CLAUDE.md). Live authorization, identity-provider behavior, data provenance, real-device accessibility, and effects of authenticated production services require independent integration verification. The component and browser suites cover representative interactions and unavailable states. They do not exhaust every control, backend response, or role. No unresolved critical defect was observed in the completed frontend checks.

## Reproduction

Run these from `frontend/`.

```powershell
npm ci
npm run typecheck
npm run lint
npm run format:check
npm run test
npm run test:coverage
npm run build
npm audit
npm run scan:secrets
```

For the development browser suite, start Next in a temporary shell with `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true` and point `SENTINEL_A11Y_URL` to that loopback server.

For production workflows, use the temporary fixture settings in [the security review](./SECURITY_HARDENING.md) and [the performance review](./PERFORMANCE_REVIEW.md). Also set `TWIN_VERIFIED_PROXY_ENABLED=true` for the browser Twin fixtures. Start on port 3118. Point `SENTINEL_SECURITY_URL` and `SENTINEL_PERF_URL` there, then run `npm run test:security`, `npm run test:workflows`, and `npm run test:performance`. The workflow script defaults to that loopback address. Set `SENTINEL_BROWSER` to `msedge`, `firefox`, or `webkit` and pass `-- --smoke` to exercise the compatibility subset. Firefox and WebKit can be installed with the existing Playwright Core CLI.

## v0.6.0 candidate rerun

The initial candidate review reran both default and fixture-enabled production builds successfully. The fixture build then served the ten Chrome production workflows and separate browser security checks successfully. TypeScript, ESLint, the 48-test scoped coverage gate, and canonical OpenAPI type comparison passed. Formatting still flagged 162 files at this point. `npm audit` initially failed due to sandbox DNS and returned zero vulnerabilities when rerun with registry access. The secret-pattern scan reported zero findings across 229 files.

Edge 158.0.4370.61, Firefox 159.0 and Playwright WebKit 27.2 passed the compatibility rerun. The development accessibility rerun passed 294 layout checks, 90 axe scans and six keyboard scenarios with no reported reflow, accessibility or runtime findings. Scope and manual keyboard evidence are in the [accessibility review](ACCESSIBILITY_REVIEW.md).

The final benchmark repeated three desktop samples per route and one mobile-width Threat Monitoring sample. Raw and gzip totals were unchanged. Median desktop LCP was 408, 352 and 332 ms for design system, threat and graph respectively, with 348 ms for the mobile-width threat case. Peak sampled CLS was 0.044. The threat chart and table reached the measured ready state together at a median of 401 ms since navigation, while the graph reached it at 943 ms. Full lab metrics, hardware and candidate disposition are in the [completion review](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md#screenshots-and-verification-evidence). Field INP remains unmeasured.

## Formatting follow-up

`npm run format:check` now passes. Prettier formatted 161 files. The other flagged file, `src/types/generated-api.ts`, retains the generator's exact output and is excluded from Prettier. Fresh generation from the canonical OpenAPI contract matched after line-ending normalization.

TypeScript, ESLint, both production builds, and all 48 tests passed. V8 reported 90.40% line, 82.20% branch, and 78.86% function coverage on the same 11 compiled modules. The formatter shifted which emitted JavaScript lines V8 counted. `npm audit` returned zero vulnerabilities and the secret-pattern scan returned zero findings across 229 files.

Chrome 158.0.8127.109 passed all ten fixture workflows and the separate production browser security checks. Edge 158.0.4370.61, Firefox 159.0, and Playwright WebKit 27.2 passed the focused compatibility workflows. The development accessibility suite passed 294 layout checks, 90 axe scans, and six keyboard scenarios without reported reflow, accessibility, or runtime findings. Live integration and deployment acceptance remain outside this rerun.

In the repeated production fixture benchmark, desktop median LCP was 200, 192 and 176 ms for design, threat and graph respectively. The single 390×844 Threat Monitoring sample measured 172 ms LCP. Peak sampled CLS was 0.044. The build emitted 2,139,749 bytes of JavaScript and 165,786 bytes of CSS across all static chunks. The small loopback sample captures build output and local timing variability. The observer reported no qualifying interaction durations in this batch. [Benchmark table and conditions](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md#screenshots-and-verification-evidence)
