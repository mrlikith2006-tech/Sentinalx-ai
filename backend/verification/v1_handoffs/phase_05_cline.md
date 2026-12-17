# Cline — Digital twin and infrastructure — contract 1.0.0

**Ownership:** digital_twin/ and infrastructure/. Run isolated synthetic simulations, collect measurements and supply deployment infrastructure and readiness probes.

| Contract ID | Responsibility and acceptance check |
|---|---|
| digital-twin | Submit scenario_ref and evidence_ref, return ServiceReceipt on real queue acceptance. Validate synthetic scenario ownership and apply resource limits. Twin downtime must not prevent unrelated production authorization. |
| benchmark | Backend GET exposes Benchmark with experiment_id, metric, unit and finite value. Cline supplies measurements linked to the correct experiment and unit. Verify deterministic fixture identity and tenant scope. |
| infra-readiness | Probe gateway readiness after migrating PostgreSQL to the backend's expected head. Test unavailable database gives 503 and healthy migrated database gives 200. Use liveness separately for process monitoring. |

## Dependencies, security and readiness

Depends on synthetic scenario catalog, Qwen's opaque dataset references, resource isolation, backend event and metadata APIs, PostgreSQL and optional Redis. Do not use production credentials or send simulation workload to a production tool. Real simulation queue, benchmark runs and deployment configuration are owner work. Read-only backend metadata and health routes are implemented.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.
