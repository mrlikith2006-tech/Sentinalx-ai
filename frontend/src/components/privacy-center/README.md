# Privacy Center frontend

## Gateway data and authorization

`POST /api/v1/privacy` accepts UUIDs for the policy and evidence references.
The Gateway requires `privacy.submit` and returns an accepted operation
receipt. It can return 501 until the privacy service is connected. The receipt
carries no findings, review decision, or result status.

`GET /api/v1/events` supplies event-level privacy activity. The dashboard
counts `privacy.assessed` and `privacy.blocked` records on the loaded page.
These are event counts. They do not provide a count of distinct assessments,
and a privacy block does not establish an incident.

`GET /api/v1/risk/assessments` supplies stored privacy observations separately.
The trend averages available privacy signals marked used by risk aggregation,
using observation date in UTC and the declared unit or percent scale. It covers
up to 50 returned risk records. Days without usable signals are omitted.
The privacy component is advisory and may appear in multiple risk records.

## Integration handoff

The public Gateway has no privacy result/history, classification or
transformation report, multilingual or multimodal organization report,
human review, policy version, retention record, incident inventory, or
deletion request route. Qwen's internal producer contracts exist in
`knowledge_security/privacy`, `knowledge_security/multimodal`, and
`knowledge_security/SERVICE_INTERFACES.md`. The frontend does not call the
internal governance operation or substitute a generic request for deletion.
Any future deletion flow requires backend authorization and explicit
confirmation.

## Synthetic data and export

The optional development preview exposes only fictional references and
masked placeholders. Retention defaults are reference values from Qwen's
code. They do not represent any active organization's policy.

`python frontend/scripts/project-privacy-research.py` projects allowlisted
aggregates from the committed synthetic studies. The JSON export contains
that projection, including its provenance and limitations. It contains
no operational records, entity values, raw text, or image data.
