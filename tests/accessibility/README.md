# tests/accessibility — accessibility checks

Frontend accessibility evidence is owned and produced by OpenCode:

- `frontend/tests/accessibility-browser.mjs` — axe-core scans (90 scans,
  294 layout checks recorded in Phase 6)
- `frontend/ACCESSIBILITY_REVIEW.md` — manual keyboard/screen-reader record
- `.github/workflows/frontend-tests.yml` — CI reproduction

This directory holds only cross-project a11y *contract* checks (e.g.
asserting the frontend test suite exists and its evidence format is
stable). It does not duplicate axe scans.

Marker: `accessibility`. Run: `python -m pytest tests/accessibility -m accessibility`.
