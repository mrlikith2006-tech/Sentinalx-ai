# SentinelAI X responsive and accessibility review

Review date: 2026-12-09. Scope: Phase 6 frontend on `feature/frontend`.

## Coverage

The browser suite runs Chromium with Playwright Core 1.65.2 and axe-core 4.14.1. It opens every primary navigation route through the isolated development preview and covers the public design system, component examples, sign-in, access-denied, and workspace identity views. Each page is measured in dark and light themes at 1440×900, 1366×768, 1280×720, 1024×768, 768×1024, 390×844, and 320×568 CSS pixels. The browser checks document reflow separately from intentionally scrollable tables.

The accessibility scan runs at 1366 and 320 pixels and covers the open search dialog, navigation drawer, and notification popover at 390 pixels. It uses axe rules tagged for WCAG 2.0, 2.1, and 2.2 A and AA where available, plus best practices. The suite also asserts keyboard behavior and uses the browser's reduced-motion setting. The instrumented viewport and axe scan are independent of the manual walkthrough.

## Final results

- **Reflow** · 294 layout checks across 21 pages, seven viewport sizes, and two themes. The suite reported zero document-level horizontal overflow failures using a one-CSS-pixel tolerance.
- **Accessibility** · 90 axe scans reported zero violations in the scanned states. Six automated keyboard scenarios passed, covering three shared interactions in both themes. The browser runner recorded no page errors or reviewed warning regressions.
- **Frontend** · All 33 existing and updated unit and component tests passed. TypeScript checks and the production build passed.

## Findings and changes

- **Responsive reflow and focus visibility.** The compact profile control's nested content extended the shared shell by up to 53 CSS pixels. The public design-system page extended 10 pixels at 320 pixels. The behavioral metrics grid separately overflowed by 5 pixels at 1024×768. The compact header hides its long visual strings while preserving control names, KPIs wrap within their grid tracks, and the public header and token grid reflow. The app header is nonsticky at mobile widths and short heights. A 1280×720 visual walkthrough also found excessive wrapping in the readiness badge, so the compact header uses a named readiness icon at projector width.
- **Navigation, keyboard, and dialog focus.** Mobile navigation now uses a modal drawer with a single visible Close button, trapped focus, Escape handling, and focus return. The shell exposes one main landmark and a focusable skip target. Global search focuses its input on open and returns focus when dismissed. Its single-character shortcut was removed while Ctrl+K or Command+K remains available. Scrollable tables gain a named region and a tab stop when they need scrolling.
- **Names, semantics, and touch targets.** The browser found missing or mismatched names in the header, public theme buttons, readiness detail actions, and graph controls. Labels now follow the visible wording, popovers have accessible names, headings follow the page outline, and decorative layout samples are hidden from assistive technology. Graph checkboxes and public theme controls meet the 24 CSS pixel minimum in the tested states. Mobile toolbar buttons and the drawer close control use 44 CSS pixel targets.
- **Contrast, typography, and feedback.** The dark destructive buttons measured 2.61:1 with white text. The light accent swatch label measured 4.26:1. Theme-specific text colors now address both. Token calculations give 7.19:1 for the dark destructive button, 5.93:1 for the light swatch label, and 6.14:1 and 5.29:1 for muted text against the corresponding dark and light hover surfaces. Shared forms provide a visible focus indicator and associate one date-range error with both fields. Dashboard loading states announce loading, and the notification panel announces the unread count when open.
- **Charts and tables.** Dashboard trend charts use bounded heights, a named summary, and a keyboard-opened table of the same dated counts. Distribution bars pair each category with its numeric count. Benchmarks and graph views retain their existing data tables. Wide tables retain their column structure and scroll within their own regions.
- **Browser behavior.** The console exposed a sign-in logo aspect-ratio mismatch, duplicate Digital Twin panel keys, custom graph-wheel sensitivity, and global smooth scrolling during route transitions. The sign-in icon uses a square asset, Digital Twin keys include their panel type, and scrolling uses browser and graph-library defaults. The browser suite checks for regressions in these warnings.

## Manual keyboard evidence

- Enter activated isolated preview sign-in. The dashboard skip link placed focus on the main landmark.
- Ctrl+K focused the global search input. Escape closed search and restored focus to its button.
- At 390 pixels, Enter opened navigation and focused Close. Shift+Tab moved to Settings, Tab wrapped to Close, and Escape restored focus to Open navigation.
- Space opened notifications and focused Category. Escape restored focus to Notifications.
- On the component examples page, confirmation opened with Cancel focused and restored focus to its trigger on Escape. At 320 pixels, reverse Tab from the sort button reached the named table region and the arrow keys moved its horizontal position from 0 to 120 CSS pixels. The visible region was 234 pixels wide and its contents were 580 pixels wide.

## Reproduce

From `frontend/`, install the locked dependencies with `npm ci`. Start the isolated local preview and run the checks in separate terminals. Chrome is required. The suite can also connect to an explicitly configured Chromium debugging endpoint via `SENTINEL_A11Y_CDP`.

```powershell
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH = 'true'
npm run dev -- --hostname 127.0.0.1 --port 3108
```

```powershell
npm run test:accessibility
npm test
npm run typecheck
```

The browser runner emits JSON with measurement counts and actionable rule targets. Route arguments support a focused rerun, for example `npm run test:accessibility -- /dashboard /components`. Package metadata verified before installation lists axe-core as MPL-2.0 and Playwright Core as Apache-2.0, with compatible Node requirements. The review ran on Node 24.

## Remaining verification

For the v0.6.0 review, use the [verification record](PHASE6_VERIFICATION.md) for the final route and theme counts. The local screenshot preview demonstrates rendered states. It provides no additional conformance coverage. The [QA handoff](COPILOT_QA_HANDOFF.md#accessibility-and-performance-acceptance) specifies the remaining screen-reader, zoom and real-device acceptance work.

The preview exposes mock, recorded research, empty, and unavailable states. Real organization data, live event announcements, authenticated approval dialogs, and populated Gateway chart responses still require an authorized integrated session. The browser matrix covers route entry views and the specified interaction states. Individual record detail URLs and additional workflow states require separate review. The walkthrough used Chromium and its accessibility tree. Screen-reader speech and reading order, browser zoom and text-spacing overrides, physical touch devices, Safari and Firefox, and actual projector brightness and viewing distance remain unverified. Automated scans cover a subset of WCAG and do not establish conformance.

Relevant standards: [WCAG 2.2](https://www.w3.org/TR/WCAG22/), including Reflow, Contrast (Minimum), Non-text Contrast, Character Key Shortcuts, Focus Not Obscured (Minimum), Target Size (Minimum), and Status Messages.
