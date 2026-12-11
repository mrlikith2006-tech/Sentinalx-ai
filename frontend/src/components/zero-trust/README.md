# Zero Trust management frontend

The `/zero-trust` view consumes organization-scoped read contracts only:
`GET /events`, `GET /policies`, `GET /approvals`, `GET /audit`, and
`GET /sessions`. Requests run only with a server-verified session, and the
Gateway derives tenant scope from that verified identity. Human session roles
and permission claims are display-only; they do not replace backend
authorization.

## Contract-backed sections

- Authorization allow/deny statistics and table: `authorization.allowed` and
  `authorization.denied` event records from `GET /events`. Counts are limited
  to the loaded page and marked as lower bounds when `has_more` is true.
- Policy inventory/version: `Policy` reference, version, ID and creation time
  from `GET /policies`. The metadata dialog contains only those fields.
- Approval reference queue: `Approval` reference, event reference and creation
  time from `GET /approvals`. This is not a pending queue because no status is
  returned.
- Audit/session panels: reference metadata only from `GET /audit` and
  `GET /sessions`.
- Identity verification: the configured server-managed browser session
  snapshot. Roles and permissions in that snapshot belong to the signed-in
  human operator, not an agent or role catalog.

Authorization event outcomes remain separate from ML risk assessments. An
event does not contain policy explanation details, and risk evidence never
substitutes for an authorization decision.

## Operations not exposed to the browser

Devin's internal contracts define `policy.propose|approve|activate`, scoped
permission grants, human-only approval decisions, assigned reviewer checks,
expiry, and requester/approver separation. The frozen Gateway v1 REST API
exposes policy, approval and audit reads only. No browser UI is provided for
policy editing, permission mutation/revocation, approval/rejection, or policy
simulation. No UI-only state changes or role-based authorization gates are
implemented.

Other unavailable contracts include resource access matrices, role catalogs,
ABAC evaluation attributes, agent-to-permission links, permission expiration
and revocation history, full policy detail/rules, approval detail/decision
history/expiration, session verification status, and policy evaluation
explanations. The interface marks each unavailable instead of deriving it from
event references or synthetic data.
