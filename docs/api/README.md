# Phase 1 API reference

The canonical client namespace is `/api/v1`. The [OpenAPI export](../../backend/contracts/openapi.yaml) records paths, methods, bodies, pagination and status codes. The [REST and WebSocket contract](../../backend/contracts/rest_v1.md) specifies access scopes, tenant isolation, sorting and cursor or offset behavior per operation. The [event protocol](../../backend/contracts/event_protocol.md) specifies frames, subscription filters, delivery and recovery.

Use the [validated synthetic examples](../../backend/contracts/v1/examples.json) for client fixtures. Handle unavailable owner services explicitly and keep approval-pending and authorization-denied states distinct. The [release report](../agent_handoffs/PHASE_1_COMPLETION_REPORT.md) records which dependencies were exercised.
