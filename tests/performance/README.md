# tests/performance — centralized performance regression framework

Registry-driven benchmark framework covering all 26 performance areas.
Lightweight `lightweight`/`standard` profiles are CI-smoke benchmarks;
`extended` is for research runs. Performance checks are **advisory by
default** — promotion to a hard gate requires approved (non-provisional)
baselines on recorded hardware and owner sign-off.

## Layout

| File | Role |
|---|---|
| `registry.py` | 26 benchmark specs: status (`wired` / `owner-suite` / `planned`), owner, metrics, provisional thresholds |
| `workloads.py` | Offline synthetic workloads for the 5 wired benchmarks (mocks/loopback only) |
| `harness.py` | Environment/hardware capture, baseline + result storage, comparability rules |
| `run.py` | CLI: `list`, `run`, `baseline`, `compare`, `report` |
| `report.py` | Renders `docs/developer/performance-report.md` |
| `baselines/` | Provisional baselines (`<id>.json`), committed |
| `results/` | Raw runs — git-ignored |

Reuses Cline's `digital_twin.benchmarks.latency_benchmark.BenchmarkHarness`
(warmup, bounded trials, p50/p95/p99 with n-guard, throughput, error rate,
CPU/memory sampling, reproducibility hash) rather than duplicating it.

## Usage

```bash
python tests/performance/run.py list
python tests/performance/run.py run --bench BEN-RISK --profile lightweight
python tests/performance/run.py baseline --bench BEN-RISK   # provisional
python tests/performance/run.py compare --bench BEN-RISK   # regression check
python tests/performance/run.py report                     # -> docs report
```

## Wired vs delegated

- **Wired (5)**: BEN-API-LAT (gateway mock path), BEN-RISK, BEN-EVT,
  SEC-AUTHZ, SEC-MCP — measured here with synthetic fixtures.
- **Owner-suite (20)**: DB ops, permissions, approvals, all ML areas,
  all knowledge-security areas, twin execution/memory, all frontend
  rendering/vitals/bundle, service startup — authoritative numbers live
  in each owner's harness (`backend/tests`, `security/tests`,
  `ml_engine` research_eval, `knowledge_security/tests`,
  `digital_twin/benchmarks/`, `frontend/tests/performance-browser.mjs`).
  The framework reports them NOT_RUN with pointers — never substitutes.
- **Planned (1)**: GPU consumption — no GPU here; recorded only when
  CUDA is actually present.

## Rules

- Synthetic workloads only; loopback/mocks only; no external services.
- Compare only under comparable conditions (OS + Python + profile must
  match; CPU-count mismatch → "low comparability" warning).
- All thresholds provisional until validated on recorded hardware.
- p99 reported only when n≥100.
