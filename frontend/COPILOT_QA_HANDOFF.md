# Phase 6 quality assurance handoff for GitHub Copilot

Use the frontend-owned scripts and evidence below when designing repository gates. Repository CI and cross-project acceptance are Copilot-owned. Keep the isolated frontend fixture jobs distinct from the assembled integration job owned by Claude Code.

For the future project-wide pipeline, run frontend jobs on an immutable candidate revision and preserve checked artifacts such as coverage, Playwright traces, accessibility JSON, advisories and benchmark measurements with their fixture versions. Keep browser fixture jobs free of production credentials, retain failure diagnostics, and require review for gate exceptions and final promotion. [Phase 6 review decision](../docs/agent_handoffs/PHASE_6_COMPLETION_REPORT.md)

## Reproduce the frontend gates

Run from `frontend/` on Node 24 with an npm version compatible with the lockfile. Keep `npm ci` and start browser targets on loopback. Record the commit, Node and npm versions, browser engine and version, OS, viewport, fixture revision, and build mode with the results.

| Gate | Command or method | Acceptance |
| --- | --- | --- |
| Build and static analysis | `npm run typecheck`, `npm run lint`, `npm run build` and start the built application | Clean exit and successful rendering with mock flags disabled. Verify auth and security headers in the running build. |
| Formatting | `npm run format:check` | All files matched by the script pass. Verify generated TypeScript with the separate contract-drift gate. |
| Components and application logic | `npm run test`, `npm run test:coverage` | All tests pass and line coverage is at least 85% over the explicit core module list. Publish lines, branches, functions, and the measured scope. Add new core security and state paths to the test scope when introduced. |
| Contract drift | Compare a fresh `openapi-typescript` generation from `backend/contracts/openapi.yaml` with `src/types/generated-api.ts` | The generated files match after line-ending normalization. Exercise runtime request and response schemas even when generated types match. |
| Dependency and secret checks | `npm audit`, `npm run scan:secrets`, lockfile verification | Record findings with tool version, reviewed dispositions, and severity. Run audit with registry access and distinguish a successful clean result from a failed fetch. The local scanner checks supported credential patterns only. Keep synthetic fixtures free of working credentials. |
| Browser workflows | `npm run test:workflows`, `npm run test:security` | Chromium on the production build with bounded loopback fixtures. Run the documented Edge, Firefox and WebKit smoke variants. Exercise unavailable responses, recovery, denial and data isolation. |
| Accessibility | `npm run test:accessibility` and manual keyboard and assistive technology sessions | Pass automated and manual criteria below. Document device, browser, assistive technology, affected state and unresolved findings. |
| Performance | `npm run test:performance` with the documented production fixture | Compare with the measured baseline and review any regressions using equivalent hardware, browsers, and workload. |

## Component, API and browser coverage

- Unit and React Testing Library coverage should include accessible names, focus transfer and restoration, controlled forms, validation, table pagination and sorting, loading and errors, and empty or unavailable data. Exercise notification interactions, safe text rendering, and chart summaries with table alternatives. Verify focus remains in a modal until dismissal and returns to its trigger.
- Validate request and response schema mismatches, unauthorized and forbidden handling, error redaction, cancel versus timeout behavior, bounded read retries, and zero automatic write retries. Verify login states, session expiry, protected-route gating, logout, service failure and recovery, and cross-organization cache removal. Assert the production application ignores development mock flags.
- Exercise all primary navigation and public or identity routes with Playwright. Verify responsive reflow, dashboards with absent data, chart totals matching the supplied records, table filtering and status, graph controls and canvas, search scope, non-sensitive notification previews, and a denied export without a success receipt. Use database-free synthetic fixtures for frontend-owned checks.
- Verify WebSocket handshake, retryable disconnect and restoration, malformed frames, expiry or logout cleanup, stale-data notices, deduplication and bounded buffering. Verify a read-only approval reference displays its unavailable decision controls. Exercise Twin lifecycle controls only against the explicitly enabled, authorized fixture and confirm denial states and cancel confirmation.
- For previously unsupported controls, add browser coverage after a published contract is integrated. Include empty responses, unknown state, denied authorization, and ambiguous submission outcomes. Research and benchmark views should render archive data with source, experimental conditions, and missing values preserved.

## Accessibility and performance acceptance

- Target WCAG 2.2 AA. Assess landmarks, heading order, labels, error associations, visible focus, focus obstruction, meaningful status announcements, reduced motion, alternatives to color, and minimum contrast of 4.5:1 for normal text and 3:1 for large text and relevant UI elements. Verify 24×24 CSS pixel target sizing or a documented WCAG exception. Test keyboard-only operation of shell, filters, dialogs, search, notifications and representative workflows.
- Check seven viewport widths and both themes, including 390px mobile width, a standard laptop and a desktop. Test reflow at 320 CSS pixels and with browser zoom, and confirm any deliberate internal scrolling stays inside labeled tables or charts. Include a screen reader session and physical mobile or Safari coverage before any corresponding compatibility claim. Automated axe scans establish coverage of the sampled states.
- Keep local synthetic performance targets at LCP ≤ 2.5 s, CLS ≤ 0.1 and INP ≤ 200 ms when enough interactions are measured. Run at least three comparable desktop samples per route and label single-run mobile samples. Record queue-to-render time, qualifying interaction duration, graph and chart render timing, table row and frame limits, bundle size, heap, and route transitions. Do not substitute a lab event duration for field INP.

The latest recorded frontend pass has 48 tests and 90.40% line coverage, 82.20% branch coverage and 78.86% function coverage across 11 compiled core modules. The formatting check passed. Chromium passed 294 layout checks, 90 axe scans and six keyboard scenarios. The production fixture benchmark measured desktop median LCP of 176–200 ms across three routes and a sampled maximum CLS of 0.044. Physical-device coverage, screen-reader coverage and field INP remain open. [Verification evidence](PHASE6_VERIFICATION.md) · [Accessibility review](ACCESSIBILITY_REVIEW.md) · [Performance conditions](PERFORMANCE_REVIEW.md)
