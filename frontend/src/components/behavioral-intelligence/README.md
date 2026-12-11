# Behavioral intelligence dashboard

The route `/behavioral-intelligence` is a contract-aware presentation layer for the current Gateway v1 behavioral operation.

## Published interfaces used

- `GET /api/v1/agents` — organization-scoped agent identity references and creation timestamps.
- `POST /api/v1/behavior` — accepts `evidence_ref` and `agent_ref` UUIDs. A successful response is a `ServiceReceipt` (`operation_id`, `status: accepted`). The API contract does not promise a result polling or history endpoint.

Assessment submission is available only to the authenticated server session and is never automatically retried. The Gateway/owner adapter remains responsible for authorization. A receipt means accepted by an adapter; it does not establish completion, model availability, or an assessment result.

## Explicit limitations

Gateway v1 does not publish behavioral profile reads, fingerprints, baselines, observation counts, cold-start status, historical feature series, tool-use/resource metrics, deviation timelines, score/confidence details, feature contributions, profile/model mappings, assessment histories, or behavioral report export. The interface presents these as unavailable rather than generating synthetic values. Generic security events are not relabeled as behavioral assessments.

The ML owner documentation also describes the standalone `ml_engine/behavioral_analysis` implementation as incomplete. The current multi-agent behavior scorer is advisory and cannot grant or deny authorization. The frontend does not interpret statistical deviation as intent, does not profile individuals, and does not infer sensitive traits.
