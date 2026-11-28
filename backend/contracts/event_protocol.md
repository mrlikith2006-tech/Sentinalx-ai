# Security event protocol v1

The canonical wire schema is [events.json](events.json). Each event has a stable UUID event_id, a verified organization_id, a correlation_id shared across the request or experiment, a subject_ref UUID, an offset-aware occurred_at timestamp, schema_version "1.0", producer and kind. The subject is a decision, assessment, approval, agent, service registration or experiment reference. Keep the same envelope including timestamp for every retry. Reusing an ID with altered contents is rejected.

| Category | Kinds | Typical producer and subject |
|---|---|---|
| security | security.assessed, security.blocked | Gateway or ML service, assessment or gateway decision |
| authorization | authorization.allowed, authorization.denied | Gateway or Zero Trust service, decision |
| approval | approval.requested | Security service, approval request or associated decision |
| privacy | privacy.assessed, privacy.blocked | Privacy service, assessment |
| risk | risk.updated | ML, RAG or gateway, assessment or decision |
| agent | agent.started, agent.stopped | Runtime, agent reference |
| service | service.healthy, service.failed | Health monitor or gateway, monitored service or affected decision |
| research | research.started, research.finished | Research or twin service, experiment |

Category is the prefix of kind. Severity is error for service.failed, warning for blocked, denied and approval-requested events, and info for other kinds. An assessment notification signals that an assessment took place. It conveys no policy grant. The gateway maps terminal records to notifications only for known organizations. Unattributed failures emit a local correlation-only log entry.

## Publishing and recovery

Trusted backend adapters call `await manager.publish(verified_org, event)`. Bind the producer and organization from authenticated workload context. Construct a new Event from allowlisted labels and opaque references. Exclude prompts, completions, retrieved content, user names, credentials, exception messages, research datasets and policy text. There is no arbitrary metadata field or external event submission endpoint. Other services use an authenticated adapter to enter this boundary. Restrict Redis publication privileges to the event publisher and subscription ACLs to approved channels. The producer label itself is not a credential.

PostgreSQL revision 0005 adds tenant-scoped event_deliveries. Grant SELECT, INSERT and UPDATE(state) to the publisher. The event manager stores a pending envelope before sending and marks it delivered after transport acceptance. On exhausted retry it records failed and raises DeliveryFailed. Database errors also propagate to the caller. A trusted recovery job calls `await manager.recover(verified_org, limit=50)` for pending and failed entries and receives counts of successful and failed sends. Recovery is explicitly invoked. Lookup by stable ID uses `await manager.store.get(verified_org, event_id)`. Domain owners needing atomicity with their own writes must persist an outbox intent in the same domain transaction and reuse that envelope on delivery. Gateway notifications and the existing domain outbox have distinct schemas.

Default transport delivery allows three attempts per invocation, each with a one-second deadline and bounded exponential backoff. The in-memory test adapters keep bounded queues and history. Redis Pub/Sub sends UTF-8 JSON on sentinel:events:v1:{organization UUID}. Redis acceptance includes the case of no connected subscribers. A post-send crash, concurrent workers or lost acknowledgement can produce duplicate notifications. Each subscription remembers the last 1024 delivered IDs. Long-lived consumers persist their own idempotency keys.

## Dashboard and application subscribers

The frontend connects to /v1/events with an authenticated bearer credential via a compatible client or trusted browser-facing proxy. The DashboardAccess adapter must verify identity and event-read permission and return the authorized organization and expiry. No organization override is accepted. Production requires an injected access verifier. The local demo credential maps only to SENTINEL_DASHBOARD_ORGANIZATION_ID. Connections expire after at most five minutes and must reauthenticate.

Optional query parameters are category and min_severity. The first frame is {"type":"dashboard.connected","version":1}. Subsequent frames have type "dashboard.event", version 1, category, severity and the canonical event. The channel is read-only. Client commands close it with 1008. Queue overflow or transport failure closes with 1013. Dashboard notifications are live and best effort; reconnecting does not replay history. In-process consumers use `async with manager.subscribe(verified_org, EventFilter(...)) as receive` followed by `await receive()`.

Integration owns deployed workload adapters and recovery scheduling. Security owns identity verification and audit integrity. Frontend consumes the filtered dashboard contract. ML, RAG, runtime and twin owners publish their own domain references through the same contract.
