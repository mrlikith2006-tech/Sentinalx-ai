# Integrated performance and reliability report (Phase 8, Prompt 25)

**Agent:** Claude Code
**Date:** 2026-12-17 (UTC)
**Result:** **No integrated measurement exists.** There is no integrated system. Below are (a) the actual
component-level benchmarks from Copilot's framework, run in this session, and (b) the actual lightweight startup and
shutdown timings. Everything else is marked UNAVAILABLE. Nothing here is estimated or invented.

## 1. Conditions

| Item | Value |
|---|---|
| Host | Windows 11 (platform string `Windows-10-10.0.26300`), 24 logical CPUs, 15.7 GB RAM (**3.2–3.4 GB free**), no GPU |
| Power | **On battery (BatteryStatus 1, 64%), Windows "Balanced" plan** |
| Host CPU load | 15% average at measurement |
| Python / Node | 3.11.9 (global interpreter for benchmarks) / 24.16.0 |
| Framework | `tests/performance/run.py`, profile `lightweight`, seed 42, n=150 per run, framework warm-up, bounded synthetic workloads |
| Raw results | `tests/performance/results/*-20261217T15*.json` (git-ignored by design) |

## 2. Component benchmarks (measured)

| Benchmark | What it measures | Mean ms | p95 ms | p99 ms | Throughput/s | Errors | Baseline mean (2026-12-13) |
|---|---|---|---|---|---|---|---|
| BEN-API-LAT | Gateway **mock path** latency | 5.09 | 5.83 | 7.62 | 149.0 | 0 | 1.67 |
| BEN-RISK | Six-signal risk scorer (pure function) | 1.70 (repeats 1.70, 1.66) | 2.11 | 2.51 | 332.1 | 0 | 0.42 |
| BEN-EVT | Event publish/subscribe (memory transport) | 3.81 | 4.38 | 5.26 | 191.5 | 0 | 2.08 |
| SEC-AUTHZ | Policy-engine evaluation | 2.72 (repeats 2.46, 2.56) | 3.25 | 6.03 | 245.2 | 0 | 0.74 |
| SEC-MCP | MCP tool validation | 8.39 | 10.16 | 14.58 | 101.3 | 0 | 1.97 |

`run.py compare` flags all five as **REGRESSION DETECTED** against the provisional 25% threshold, at roughly 1.8–4.3×
the baseline mean. **Interpretation: inconclusive. This is probably a host condition, not a code regression.**
- The slowdown is uniform across five unrelated code paths, including a pure-function scorer whose code
  (`backend/core/risk_engine.py`) has not changed since the baseline commit (`git log 3bd065e..HEAD` shows no change).
- It was measured on battery power with the Balanced plan and little free memory. The baseline's power state was not
  recorded.
- Peak benchmark-process memory was 0.6–0.9 MB and CPU 7–11%.

Recommendation for Copilot: record the power source and plan in `harness.py` environment capture, and do not treat
these runs as regression evidence until a run on AC power reproduces them.

## 3. Lightweight startup and recovery (measured, `integration/smoke_tests/results/20261217T150550Z`)

| Service | Startup to ready | Graceful stop | Restart to ready |
|---|---|---|---|
| Backend (dev, memory adapters) | 3.62 s | 0.23 s | 3.61 s |
| Digital twin | 3.08 s | 0.16 s | — |
| Frontend (`next dev`) | 10.39 s | 0.06 s | — |

## 4. Requested metrics that are UNAVAILABLE

These need the integrated system, Docker, or a running service that does not exist here: integrated backend request
latency (through real authorization), authorization latency over the network, ML inference latency (no inference
service launched), integrated risk aggregation, RAG retrieval against Qdrant, privacy assessment through the gateway,
event delivery over Redis, WebSocket update latency (no authorized subscription), digital twin simulation time in the
integrated system, frontend rendering against live data, monitoring overhead, GPU utilization (no GPU), storage
consumption of the deployed stack, and recovery time after a controlled dependency interruption.

Component-level owner benchmarks exist for ML, knowledge security, twin and frontend (owner-suite entries in
`python tests/performance/run.py list`). I did not re-run them, and none of them is comparable to integrated
measurements.

## 5. Bottlenecks and opportunities

No integrated bottleneck can be identified without an integrated system. The only data-backed observation: in this
component microbench run, SEC-MCP schema validation is the slowest of the five, but these figures have a host-condition
caveat.
