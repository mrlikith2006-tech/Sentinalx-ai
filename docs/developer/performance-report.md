# Performance regression report

Generated: 2026-12-13T15:13:45+00:00

Central framework: `tests/performance/` (registry + harness +
run/compare/report). **All thresholds are provisional** pending
validation on recorded hardware; shared CI runners are noisy.

## Wired benchmarks (measured here)

| Benchmark | Owner | Profile | n | Mean ms | P50 | P95 | P99 | Err% | vs baseline |
|---|---|---|---|---|---|---|---|---|---|
| `BEN-API-LAT` Backend API latency (gateway mock path) | Codex | lightweight | 150 | 1.6678 | 1.2178 | 3.2395 | 3.8571 | 0.00 | +0.0% p95 |
| `BEN-RISK` Risk aggregation (six-signal scorer) | Codex | lightweight | 150 | 0.4203 | 0.3856 | 0.6321 | 0.7888 | 0.00 | +0.0% p95 |
| `BEN-EVT` Event processing (publish/subscribe) | Codex | lightweight | 150 | 2.0758 | 1.5497 | 3.151 | 21.0467 | 0.00 | +0.0% p95 |
| `SEC-AUTHZ` Authorization evaluation (policy engine) | Devin | lightweight | 150 | 0.7355 | 0.6657 | 1.1906 | 1.4132 | 0.00 | +0.0% p95 |
| `SEC-MCP` MCP gateway tool validation | Devin | lightweight | 150 | 1.9677 | 1.7965 | 2.8307 | 3.3847 | 0.00 | +0.0% p95 |

Measured this environment: **5** wired benchmark(s).

## Delegated benchmarks (authoritative owner harnesses)

| Benchmark | Owner | Harness |
|---|---|---|
| `BEN-DB` Database operations | Codex | `backend/tests (postgres service)` |
| `SEC-PERM` Permission verification | Devin | `security/tests` |
| `SEC-APPROVAL` Human approval processing | Devin | `security/tests` |
| `ML-INFER` ML inference | DeepSeek | `ml_engine research_eval + tests` |
| `ML-BEHAVIOR` Behavioral assessment | DeepSeek | `ml_engine/tests` |
| `ML-GRAPH` Graph assessment | DeepSeek | `ml_engine/tests` |
| `ML-EXPLAIN` Explanation generation | DeepSeek | `ml_engine/tests` |
| `KNOW-RAG` RAG retrieval | Qwen | `knowledge_security/tests` |
| `KNOW-PRIVACY` Privacy detection | Qwen | `knowledge_security/tests` |
| `KNOW-REDACT` Data redaction | Qwen | `knowledge_security/tests` |
| `KNOW-MULTIMODAL` Multimodal processing | Qwen | `knowledge_security/tests` |
| `KNOW-VECTOR` Vector database retrieval | Qwen | `knowledge_security/vector_store + tests` |
| `TWIN-EXEC` Digital twin execution | Cline | `digital_twin/benchmarks/latency_benchmark.py` |
| `MEM` Memory consumption | Cline | `digital_twin/benchmarks/memory_benchmark.py` |
| `FE-RENDER` Frontend page rendering | OpenCode | `frontend/tests/performance-browser.mjs` |
| `FE-CHART` Chart rendering | OpenCode | `frontend/tests/performance-browser.mjs` |
| `FE-GRAPH` Graph visualization | OpenCode | `frontend/tests/performance-browser.mjs` |
| `FE-VITALS` LCP / INP / CLS | OpenCode | `frontend/tests/performance-browser.mjs` |
| `FE-BUNDLE` Frontend bundle size | OpenCode | `next build output / frontend-tests.yml production-build` |
| `SVC-STARTUP` Service startup time | Cline | `docker healthchecks / backend verification` |

## Planned (no harness yet)

- `GPU` GPU consumption — no GPU in CI/dev environment; recorded only when CUDA is actually present — never assumed

## Environment of this report

- OS: Windows 10 AMD64
- Python: 3.11.9
- CPU count: 24
- GPU: unavailable

## Limitations

- Wired benchmarks use mocks/in-memory transports: they measure
  code-path cost, not production latency (DB, network, GPU).
- Async workloads pay per-call `asyncio.run` overhead; treat
  absolute values as relative regression signals only.
- p99 is only reported when n>=100 (small profiles suppress it).
- Comparisons require matching OS/Python/profile; CPU-count
  mismatches are flagged low-comparability, not hidden.
- Owner-suite numbers live in each owner's evidence docs; this
  report does not duplicate or restate them.
- No uncontrolled workloads or external services were used.
