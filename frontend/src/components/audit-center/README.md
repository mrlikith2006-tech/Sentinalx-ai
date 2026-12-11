# Audit Center

The main inventory uses `GET /api/v1/audit` with `audit.read`. This
collection returns the audit reference, linked event ID, row ID, and
creation timestamp. Organization scope follows the verified Gateway
session and is never sent as a caller-selected query parameter.

The related metadata uses separate Gateway-authorized reads.

- `GET /api/v1/events` requires `events.read`. For inventory filters
  the frontend joins one recent event page to the audit page by exact
  event ID. Category and decision filters describe Gateway event
  kinds, and correlation search applies to those joined records.
  Detail lookup requests the exact linked event by ID and checks its
  organization. Timeline rows share the exact correlation ID with
  that event and come from the loaded feed.
- `GET /api/v1/approvals` requires `approvals.read`. When requested
  from a detail panel, it searches one bounded approval page for
  exact event ID matches. An approval reference gives no decision.
- The exact Gateway-produced authorization event may supply a decision
  subject reference. Other event subjects remain opaque references.
  There is no verified mapping from an audit reference to a policy
  version or an agent's identity record.

The start date is sent to the audit collection as a UTC lower bound.
The upper date bound and search terms filter only the current audit
page. No search or filter implies exhaustive history. A denial of
one audit read is handled in that panel. Session expiration still
uses the shared authentication handler. The frontend stores no audit
record outside its organization-scoped server-state cache.

## Gaps for integration

Devin's internal `AuditEvent`, `EventHistory`, `IntegrityReport`,
and retention types exist in `security/audit`. There is no published
Gateway read for actor, action, resource, sequence, decision reason
codes, full category vocabulary, policy linkage, or deployed retention
metadata. The 365-day value is an implementation default, and the
active organization policy is unknown. No authorized export or
verification operation is published. The frontend does not derive
integrity from a reference, event timestamps, or sequence guesses.
When a verification transport is added, preserve the producer's
`valid`, `tampered`, `gap`, and `empty` states and exact report
fields, including the first bad sequence and verification timestamp.
Tamper evidence depends on the verification and storage controls.

This interface is read-only and uses metadata. It does not request
audit payloads, raw detail strings, hashes, credentials, or keys.
