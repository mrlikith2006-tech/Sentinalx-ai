# tests/performance — performance budgets

Timing/throughput checks for cross-project paths. Performance tests are
**advisory by default** (`-m "not performance"` to skip); promotion to a
hard gate requires a recorded baseline in `docs/developer/` and owner
sign-off, because shared CI runners are noisy.

Existing authoritative measurements live with the owners:

- `backend/verification/benchmarks.py` — gateway/risk/event latency
- `digital_twin/benchmarks/` + `research_eval` — twin benchmarks
- `frontend/tests/performance-browser.mjs` — LCP/CLS/INP fixture runs
- `ml_engine` research evaluation — model latency/throughput records

Marker: `performance` (+ `slow`). Run: `python -m pytest tests/performance -m performance`.
