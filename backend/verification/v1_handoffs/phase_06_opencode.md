# OpenCode — Frontend — contract 1.0.0

**Ownership:** frontend/. Build the UI using canonical REST and WebSocket contracts, including access errors, unavailable services, pending approvals, risk uncertainty and dashboard data.

| Contract ID | Responsibility and acceptance check |
|---|---|
| dashboard | GET /api/v1/dashboard returns Envelope[Dashboard] with the verified organization and relative REST/WS paths. Read paginated history via GET /api/v1/events. Test empty, forbidden, unavailable and paginated states. |
| dashboard-stream | Use dashboard.connected and dashboard.event frames, category/min_severity filters, event_id deduplication and correlation_id. Reject tenant overrides. Reconnect with fresh credentials and reconcile persisted events after a gap. |

## Dependencies, security and readiness

Depends on OpenAPI, the dashboard frame schema, event protocol and a bearer-capable client/proxy with a real DashboardAccess adapter. Do not put tokens in query strings or treat UI role flags as authorization. Render 202 as pending, 501 as unimplemented, UNKNOWN as insufficient evidence. The development-only dashboard credential maps to one organization. Frontend deployment remains pending.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.
