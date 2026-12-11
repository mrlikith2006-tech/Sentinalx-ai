# Defensive threat monitoring

The `/threat-monitoring` route consumes only the verified session's organization-scoped `GET /api/v1/events`, `GET /api/v1/agents`, and read-only `/api/v1/events/ws` interfaces. Organization changes go through the server session provider; the browser never sends an organization override.

## Event semantics and unavailable fields

- REST v1 Event records have kind, producer, organization, correlation and subject references. The REST schema does not carry severity. Historical severity follows `backend/contracts/event_protocol.md`: `service.failed` is error; blocked, denied and approval-requested kinds are warning; the remaining canonical kinds are informational.
- WebSocket `dashboard.event` frames include server-provided category and severity. The display retains these values; it does not treat model uncertainty or risk as a confirmed incident.
- The event contract has no confidence, detector/model reference, prompt, completion, arbitrary metadata, or separate risk/auth/privacy identifier fields. The drawer shows explicit unavailable states and uses a subject reference only when the event kind attributes that reference. `risk.updated` does not distinguish assessment from decision.
- The fixed v1 kind set does not separately identify suspicious input, behavioral anomaly, policy violation, document integrity, or model uncertainty categories. The interface does not infer these labels from producers or other kinds.
- The dashboard's category coverage panel maps each requested label to its exact published v1 kind when possible. Service failure and authorization denial are directly represented; privacy events are represented without score details; the other granular detection labels are explicitly marked unavailable.
- Agent filtering matches `subject_ref` to the loaded registered `agent_ref` page (at most 100 references); event subjects can also represent decisions, assessments, approvals, services or experiments, so the filter does not claim every match is an agent. The control explains when that page is partial or unavailable.

## Buffering, pagination and export

- The live hook deduplicates by `event_id` and retains at most 200 in-memory notifications. It is a best-effort feed and reconnect does not replay missed events.
- Historical REST loading requests 100 events per page using the contract's `since`, `offset`, `limit` and sort parameters. Live and historical records are merged and deduplicated, then filtered and rendered without retaining raw event payloads.
- Changing organization, severity, category, agent or search resets the history offset to the first page. Organization changes also close the detail drawer and clear the prior organization’s agent filter.
- Event filters operate on loaded metadata. Search excludes raw user input because it is not in the event envelope. The custom date upper bound is applied locally because the REST contract has no `until` parameter.
- CSV exports the currently loaded filtered event metadata only. No server-side event export endpoint is published. The export omits any payload fields and contains references and event envelope columns.

## Transport states

Connection state distinguishes connecting, connected, reconnecting, denied, unavailable and disconnected. REST snapshot time and stale or failed refresh states remain visible while the WebSocket is down. A successful live connection does not attest that the last REST page is fresh.
