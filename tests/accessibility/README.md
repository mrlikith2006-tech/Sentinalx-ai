# tests/accessibility — accessibility checks

Frontend accessibility evidence is owned and produced by OpenCode:

- `frontend/tests/accessibility-browser.mjs` — axe-core scans + reflow
  checks across routes/viewports/themes (Phase 6 record: 90 scans,
  294 layout checks)
- `frontend/tests/a11y-report.mjs` — Copilot's findings-oriented runner:
  axe-core scans plus targeted DOM assertions covering the 25 WCAG 2.2 AA
  QA areas; emits raw JSON for classification
- `frontend/ACCESSIBILITY_REVIEW.md` — manual keyboard/screen-reader record
- `.github/workflows/frontend-tests.yml` — CI reproduction

This directory holds the cross-project QA layer (Copilot-owned):

- `a11y_classification.py` — severity taxonomy (CRITICAL / SERIOUS /
  MODERATE / MINOR), axe-impact mapping, remediation guidance, and the
  finding/report schema (`sentinelai-x/a11y-report/1`)
- `build_report.py` — classifies raw runner output into
  `findings/a11y-report.json` and renders `docs/developer/accessibility-report.md`
- `test_accessibility_contracts.py` — contract checks: harness presence,
  pinned axe-core, CI wiring, taxonomy completeness, committed-report
  schema/field/severity/status validation, and the explicit no-compliance-
  claim guard

It does not duplicate axe scans; browser execution stays in `frontend/tests/`.

Marker: `accessibility`. Run: `python -m pytest tests/accessibility -m accessibility`.

Regenerate the report:

```powershell
cd frontend
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH = 'true'
npm run dev -- --hostname 127.0.0.1 --port 3108   # terminal 1
node tests/a11y-report.mjs --out test-artifacts/a11y-raw.json  # terminal 2
cd ..
python tests/accessibility/build_report.py `
  --raw frontend/test-artifacts/a11y-raw.json `
  --out tests/accessibility/findings/a11y-report.json `
  --md docs/developer/accessibility-report.md
```
