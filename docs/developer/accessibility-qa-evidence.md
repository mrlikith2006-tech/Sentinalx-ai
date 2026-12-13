# Accessibility QA evidence — WCAG 2.2 AA evaluation

Owner: GitHub Copilot (verification). Frontend implementation and the
reflow/axe suite remain OpenCode-owned. This pass adds the classification
taxonomy, findings report pipeline, and contract checks under
`tests/accessibility/` plus a findings-oriented browser runner at
`frontend/tests/a11y-report.mjs`.

## What was run (real execution, this pass)

- `frontend/tests/a11y-report.mjs` against `next dev` on
  `http://127.0.0.1:3108` with `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`
  (isolated development preview; no real backend/session).
- Chromium (channel `chrome`), `reducedMotion: "reduce"`, themes seeded
  via the persisted display-preferences key.
- Scope: 20 routes × 2 themes; axe-core 4.14.1 tagged
  `wcag2a/2aa/wcag21a/aa/wcag22aa/best-practice`; targeted DOM checks
  for all 25 requested areas; 8 documented manual/blocked records.
- OpenCode's `tests/accessibility-browser.mjs` (90-scan reflow suite)
  and `frontend/ACCESSIBILITY_REVIEW.md` manual record remain the
  authoritative Phase 6 evidence and were not duplicated.

## Actual results

- **axe violations: 0** across all scanned routes/themes (desktop
  1366px plus 320px reflow scans on /dashboard, /threat-monitoring,
  /settings).
- **Targeted checks: 488** — 402 pass, 86 review, 0 fail.
- **Page errors: 0.**
- Classified report: `tests/accessibility/findings/a11y-report.json`
  (schema `sentinelai-x/a11y-report/1`); rendered summary:
  `docs/developer/accessibility-report.md`.
- Contract suite: `pytest tests/accessibility -m accessibility` →
  **16 passed**.

## Severity classification

| Severity | Count | Meaning |
|---|---|---|
| CRITICAL | 0 | Blocks AT users / Level A removal of content or operability |
| SERIOUS | 0 | Major workflow barrier (contrast, missing label, focus loss) |
| MODERATE | 0 | Measurable AA/best-practice degradation |
| MINOR | 91 | Polish-level review items |
| INFO | 405 | Passing checks recorded for traceability |

Mapping: axe `critical` impact on operability-removal rules → CRITICAL;
`serious` → SERIOUS; `moderate` → MODERATE; `minor`/best-practice →
MINOR. Runner `fail` → SERIOUS, `review` → MINOR. Automated output is
always `detected-automated`/`review`, never "verified".

## Findings (all MINOR / review — no CRITICAL/SERIOUS/MODERATE)

1. **Touch targets below 24×24 CSS px (WCAG 2.5.8, MINOR).** Recurring
   undersized controls: header brand link (~69×20), some inline-adjacent
   links, small icon buttons on graph-intelligence, form inputs at
   ~20px height on several pages. Inline text links are exempted per the
   standard; remaining items are standalone controls. Owner: OpenCode.
   Remediation: increase hit area (padding/min-height) or accept the
   spacing exception after manual verification.
2. **Chart data alternatives unassessed in mock state (MINOR/review).**
   The isolated preview renders empty/unavailable states, so no plotted
   chart SVGs were present to verify `details`-based data-table
   alternatives. Phase 6 evidence documents the pattern
   (`details.dash-chart-table` + `DataTable`); re-verify with populated
   data in Phase 8. Owner: OpenCode + Claude Code (integrated session).
3. **Static pages lack live regions (MINOR/review).** /login and
   /access-denied expose no `role=status`/`aria-live` — acceptable for
   purely static content; flagged for review, not a defect.
4. **/components title is the bare default "SentinelAI X" (MINOR).**
   Design-system page does not set a distinct document title.
5. **Confirmation-dialog semantics deferred (MINOR/review).**
   `alertdialog` role on destructive confirmations is asserted
   interactively in the Playwright e2e flows (twin cancel, settings
   reset); a static DOM check was not possible without an active dialog.

## Manual / blocked verification (honest limits)

Recorded in the report as `blocked-manual` — **not verified**:

- Screen-reader speech and reading order (axe cannot assess 1.3.2).
- Real browser zoom / text-spacing overrides at 200% (640px viewport is
  only a proxy).
- Physical touch devices (DOM measurement only).
- Windows High Contrast / forced-colors mode.
- Live notification announcements to a real AT.

Phase 6's `ACCESSIBILITY_REVIEW.md` additionally records that real
organization data, authenticated approval dialogs, and populated chart
responses still require an authorized integrated session.

## Reproduction

```powershell
cd frontend
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH = 'true'
npm run dev -- --hostname 127.0.0.1 --port 3108   # terminal 1
node tests/a11y-report.mjs --out test-artifacts/a11y-raw.json  # terminal 2
cd ..
$env:PYTHONPATH = 'tests'
python tests/accessibility/build_report.py `
  --raw frontend/test-artifacts/a11y-raw.json `
  --out tests/accessibility/findings/a11y-report.json `
  --md docs/developer/accessibility-report.md
python -m pytest tests/accessibility -m accessibility
```

## Compliance statement

This pass does **not** claim WCAG 2.2 AA conformance. Automated axe scans
cover a subset of criteria; manual items above remain open. Conformance
requires the blocked-manual verifications plus a populated-data pass in
Phase 8.
