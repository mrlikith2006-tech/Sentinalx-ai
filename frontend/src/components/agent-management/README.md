# Agent management frontend

`/agent-management` and `/agent-management/[agentId]` consume the verified
session-scoped `GET /api/v1/agents` contract. Search filters the current page;
pagination is server-side and date start uses `since`, while the upper date
bound is applied to the loaded page. The individual record route uses the
published exact `id` collection filter.

## Data available in v1

The REST `Agent` projection contains only `id`, `agent_ref` and `created_at`.
The inventory shows those fields, and explicitly marks lifecycle, owner,
capability, permission and trust data unavailable. The comparison view compares
only creation timestamps. It is not a trust or security posture comparison.

Devin's internal identity contract defines lifecycle states
REGISTERED/ACTIVE/SUSPENDED/REVOKED/EXPIRED, ownership and capability fields,
`agents.register` and `agents.lifecycle` scopes, and human-only suspension. The
current Gateway v1 contract does not expose those fields or operations to the
browser. The five lifecycle values are shown as contract vocabulary only; the
frontend never infers a current state from registration or event history.

## Deliberately unavailable views/actions

- Registration: `GET /agents` is the only agent route. No browser-facing
  registration submission is published.
- Suspension and revocation: no lifecycle mutation or human approval route is
  published. No UI-only state change is offered.
- Agent sessions: `GET /sessions` has no `agent_id` collection filter.
- Behavior, tool activity and audit history: no agent-scoped history/list
  operation is published. `/behavior` and `/mcp` are submission routes, not
  history reads.
- Risk history: risk list/detail reads do not support an `agent_ref` lookup.
  The UI avoids scanning organization-wide reports to infer an agent summary.
- Resource associations, trust summary and agent permission grants: not in the
  v1 Agent response and no agent-scoped read route is available.

Roles and permissions in the browser `AuthSession` are claims for the signed-in
human operator. They are never presented as agent permissions and never grant
access in the frontend. All authorization and state transitions remain
server-side.
