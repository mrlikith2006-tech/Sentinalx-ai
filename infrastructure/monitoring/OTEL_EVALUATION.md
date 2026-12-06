# OpenTelemetry Evaluation — SentinelAI X (Phase 5 assessment)

## Question

Should SentinelAI X adopt OpenTelemetry (OTel) for distributed tracing,
trace correlation, service-dependency visualization, structured telemetry,
and simulation-execution tracing?

## Assessment

**Recommendation: ADOPT as optional, Phase-5-scoped instrumentation — not a
mandatory dependency.** Rationale:

- **Distributed tracing**: valuable once >2 services integrate (Claude
  Code's final integration). OTel SDK (`opentelemetry-sdk`, OTLP exporter)
  is mature and vendor-neutral.
- **Trace correlation**: aligns with existing `correlation_id`/`request_id`
  conventions — OTel `traceparent` header maps cleanly.
- **Service dependency viz**: requires a backend (Jaeger/Tempo/Zipkin or
  vendor). Adds operational weight; defer until integration phase.
- **Structured telemetry**: metrics/logs already covered by Prometheus +
  JSON logs; OTel metrics would duplicate — skip OTel metrics for now.
- **Simulation tracing**: twin scenarios are single-process today; tracing
  adds little until multi-service sim runs exist.

## Proposed (not implemented)

- `opentelemetry-sdk` + `opentelemetry-exporter-otlp` deps (pinned) —
  per-service opt-in via `OTEL_ENABLED` env.
- FastAPI auto-instrumentation (`opentelemetry-instrumentation-fastapi`).
- Trace context propagation via `traceparent` header (compatible with
  existing `X-Correlation-ID` — bridge in middleware).
- Sampling: head-based 10% default, configurable per env.
- Backend: Jaeger all-in-one for dev (`monitoring` profile), Tempo for prod.

## Constraints

- No secrets/PII/prompts in span attributes — bounded attribute allowlist
  (`service.name`, `http.route`, `http.status_code`, `twin.simulation_id`
  hashed, `twin.scenario_id`).
- Overhead: SDK adds ~1-3% CPU per request at 10% sampling — acceptable;
  measure during integration.
- Local-only until deployment approval; no external OTLP endpoints.

## Status

EVALUATED — not implemented. Adoption decision deferred to integration
phase (Claude Code) with per-service owner buy-in.
