# Data flows and event model

## Protected inference sequence

```mermaid
sequenceDiagram
  autonumber
  participant U as Client / UI
  participant G as AI Security Gateway
  participant Z as Zero Trust
  participant R as RAG Security
  participant M as ML Risk
  participant P as Model Provider
  participant D as PostgreSQL / Outbox
  participant B as Event Broker
  U->>G: POST /v1/inference (request, auth)
  G->>G: Validate schema, size, tenant context, idempotency
  G->>Z: Verify principal + authorize action/resource
  Z-->>G: identity context + allow/deny/approval + policy version
  alt deny
    G->>D: Persist decision/audit metadata
    G-->>U: 403 decision_id (no provider call)
  else requires approval
    G->>D: Persist pending approval + outbox event
    G-->>U: 202 pending decision_id
  else allowed
    opt retrieval requested
      G->>R: Validate retrieval scope and sources
      R-->>G: cleared context + citations/provenance
    end
    G->>M: Assess risk (bounded, policy-controlled)
    M-->>G: score + labels + model/version + explanation refs
    G->>G: Compose final policy decision
    alt permitted
      G->>P: Generate with minimized approved input
      P-->>G: Candidate response
      G->>G: Validate output and tool intents
    else blocked
      G->>G: Create denial result
    end
    G->>D: Persist decision, audit metadata, outbox record
    G-->>U: response + decision_id
  end
  D-->>B: Relay committed outbox event (at least once)
```

## Request and response data rules

- **Ingress:** Accept a tenant-scoped request ID or generate one; derive actor and tenant from authenticated claims, not body fields. Validate supported modality, maximum size, schema version, and allowed tool names. Record hashes/references where raw payload retention is unnecessary.
- **Privacy:** Apply the configured classification/retention policy before sending data to ML, RAG, or a provider. Send the minimum fields each service needs. Record redaction metadata, not sensitive values.
- **Downstream:** Carry an explicit propagation object with actor/service identity, tenant, requested action, scopes, correlation ID, deadline, and policy context. Do not forward bearer tokens or arbitrary headers.
- **Egress:** Validate provider output and proposed tool calls as untrusted. The model cannot directly execute tools or expand scopes. Return decision metadata and sanitized errors.
- **Persistence:** Commit the durable decision/audit metadata and outbox row in one PostgreSQL transaction. Raw prompts and completions are excluded by default; retention opt-in requires policy and explicit configuration.

## Event envelope

The existing `backend/contracts/events.json` is empty; this is the proposed v1 envelope:

```json
{
  "event_id": "uuid",
  "event_type": "security.decision.recorded",
  "schema_version": "1.0",
  "occurred_at": "2026-11-28T00:00:00Z",
  "producer": "sentinelai-backend",
  "tenant_id": "uuid",
  "request_id": "uuid",
  "trace_id": "string",
  "subject": {"kind": "agent", "id": "uuid"},
  "data_classification": "restricted_metadata",
  "payload": {"decision_id": "uuid", "outcome": "allow|deny|approval_required", "policy_version": "string"}
}
```

Events contain references and minimized metadata, never credentials, full prompts, retrieved documents, or completions by default. Consumers must validate schema/version, authorize producer and tenant, deduplicate by `event_id`, and tolerate reordering. Event families include `security.decision.recorded`, `security.approval.requested`, `security.approval.resolved`, `security.audit.integrity_alert`, and operational service-health events. Event names and schemas remain proposals pending owner review.

## WebSocket flow

`/v1/events` is an authenticated, tenant-scoped subscription for decision/approval/health notifications. The server must revalidate session state, enforce per-connection limits and heartbeat/deadline behavior, authorize each subscription filter, and send only events the principal can read. WebSocket delivery is best effort; clients recover via REST queries using sequence/cursor tokens. No authorization action is accepted through a notification channel.
