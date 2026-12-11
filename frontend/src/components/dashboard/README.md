# Security operations dashboard

The dashboard at `/dashboard` uses the Gateway v1 read contracts only. Its data hooks are organization-scoped by the verified session; the client does not send an organization override. Each collection is capped at the API page maximum of 100 records. When `has_more` is true, counts are lower bounds and trend charts are explicitly scoped to the loaded page.

The production fixture workflow verifies chart counts against two synthetic authorized events. The rendered documentation screenshot uses the development identity and shows unavailable protected data. Both are verification artifacts. [Verification evidence](../../../PHASE6_VERIFICATION.md) · [Screenshot provenance](../../../docs/screenshots/README.md)

## Metric definitions and data sources

| Display | Definition | Source / contract limit |
|---|---|---|
| Registered AI agents | Agent metadata records returned for the organization; `100+` when the first 100-page response says more records exist. Date filters do not apply to this all-time metadata count. | `GET /api/v1/agents`; `Agent` contains IDs and creation time only. Exact active or suspended status is not available. |
| Active AI agents | Unavailable, never inferred from agent registration or activity events. | Agent schema has no lifecycle-status field. |
| Suspended AI agents | Unavailable, never inferred from absence of activity. | Agent schema has no lifecycle-status field. |
| Security assessment records | Assessment metadata created within the selected date bounds, limited to the first 100 matching records. The end bound is filtered locally. | `GET /api/v1/security/assessments`; record schema contains `created_at` and `kind`, not an outcome or severity. |
| High-risk assessments | Count of selected-window risk assessment records whose published explanation category is `HIGH` or `CRITICAL`; `≥N` when the risk page is partial. | `GET /api/v1/risk/assessments`; `Assessment.explanation.category`. The severity filter applies to the risk distribution, not this KPI. |
| Authorization decisions | Count of returned `authorization.allowed` and `authorization.denied` event kinds; both values are marked as lower bounds when the event page is partial. Invalid date ranges suppress the value. Approval-required decisions are not represented by the event enum. | `GET /api/v1/events`; lower bound when the event page is partial. |
| Pending human approvals | Unavailable. The count of approval references cannot determine which items remain pending. | `GET /api/v1/approvals` returns approval and event references but no decision/status. `approval.requested` events are historical requests, not proof of pending state. |
| Privacy assessment events | Counts of returned `privacy.assessed` and `privacy.blocked` event kinds; no content or assessment detail is inferred. | `GET /api/v1/events`; capped to 100 rows. |
| Knowledge security events | Count of returned events whose `producer` equals `rag`; not a count of RAG assessments or findings. | `GET /api/v1/events`; no RAG assessment history/list endpoint exists. |
| Model inference health | Unavailable. A registered model does not establish inference health. | `GET /api/v1/models` supplies model references and versions only; no inference-health/read-history operation is published. |
| Gateway readiness | Readiness endpoint status. It checks Gateway initialization and the readiness dependencies configured by the backend; it is not a full infrastructure inventory. | Public `GET /api/v1/health/ready`; returns `Status`, or a service-unavailable API error. |
| Active simulations | Unavailable; no simulation list or status is inferred from a submission receipt. | Gateway `POST /api/v1/digital-twin` has no corresponding result/status read endpoint. |

## Visualization definitions and sources

| Visualization | Definition | Source / caveat |
|---|---|---|
| Security assessment trends | Count of assessment metadata records grouped by `created_at` UTC day. | `GET /security/assessments`; maximum 100 current-page records. |
| Risk severity distribution | Count of risk assessment `explanation.category` values: critical, high, medium, low and unknown. | `GET /risk/assessments`; category is the Gateway risk score result, not a separate classifier. |
| Authorization decision distribution | Returned allow and deny authorization events. | `GET /events`; approval-required is not charted as a decision because the event contract has no such kind. |
| Agent activity trends | Counts of `agent.started` and `agent.stopped` events by UTC day. This is event activity, not current lifecycle status. | `GET /events`, first 100 rows. |
| Privacy assessment trends | Counts of `privacy.assessed` and `privacy.blocked` events by UTC day. | `GET /events`; event schema does not expose privacy outcome details. |
| Model confidence distribution | Unavailable. | No confidence values or inference-history read endpoint is published. |
| Security event timeline | Most recent returned Event metadata: occurrence time when supplied, kind, producer and subject reference. | `GET /events`; event timestamps and IDs are optional in the REST schema. Missing timestamps are shown as missing. |
| Infrastructure health | Current Gateway readiness and Twin process response, with freshness and unknown states for services without a published probe. Settings shows service event history without attributing the events to the producer's health. | Gateway liveness/readiness, Twin health, and organization-scoped `GET /events`. |
| Recent research experiments | Most recent returned experiment references, dataset references and creation times. | `GET /experiments`; lifecycle status and evaluation results are not in the Experiment schema. |
| Recent simulation results | Unavailable. | No simulation history/status/result read endpoint is published. |

## Filters, freshness and provenance

- Organization selection delegates to the session provider; data hooks only query when that provider reports a server-managed authenticated session.
- Start date maps to the documented `since` query parameter. End date is local to the first returned page because the REST contract publishes no upper-bound parameter. Dates are interpreted in UTC. Invalid ranges suppress date-filtered values instead of displaying a zero count.
- The severity control filters risk assessment categories only. REST Event records do not define a severity property, so it does not pretend to filter events.
- Auto-refresh invalidates active Gateway queries at the selected interval; manual refresh performs the same safe read refresh. Mutations are not exposed by this dashboard.
- `source: "live"` means the browser received a Gateway API response; the contract does not attest whether underlying source records are production, research or synthetic. The dashboard says this explicitly. Query freshness marks cached data that may be stale. A `development-mock` result, if an explicitly injected adapter is used later, is labeled as mock.
- Empty successful responses may display zero. Failed, unauthorized, loading, mock-only protected or unsupported data remains unavailable rather than becoming zero.
- The security event timeline includes a navigation action to the available `/threat-monitoring` event monitor. The API does not promise event-detail reads, so navigation opens the event monitor rather than fabricating a detail route.
