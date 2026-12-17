# Phase 3 architecture and acceptance

```mermaid
flowchart TD
 A[Approved synthetic or licensed input] --> B[Normalize redact deduplicate]
 B --> C[Group-isolated train validation test]
 C --> D[Training and validation selection]
 D --> E[Independent evaluation]
 E --> F[Human approval boundary]
 F --> G[Hash-verified model registry]
 G --> H[Typed inference and uncertainty]
 H --> I[Advisory signals and explanations]
 I --> J[External security gateway]
 H --> K[Drift monitoring]
 K --> E
```

Runtime integration is pending Claude Code. The ML service is not the authorization authority.

Threat, behavior and graph advisory agents feed confidence/coverage aggregation. Unknown/stale/failed evidence is represented explicitly. Four tests fail in timeout reason, capability schema, aggregation expectation and UNKNOWN metric accounting. See verification output; do not relax fail-closed behavior simply to satisfy a test.

```mermaid
flowchart LR
 T[Threat evidence] --> A[Advisory aggregator]
 B[Behavior proxy] --> A
 G[Graph evidence] --> A
 A --> U[Risk confidence coverage uncertainty]
 U --> X[External gateway]
```

Acceptance is blocked. See ../../docs/agent_handoffs/PHASE_3_COMPLETION_REPORT.md for inventory, evidence and owner boundaries.
