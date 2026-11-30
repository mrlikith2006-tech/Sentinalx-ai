# Human approval API contract (Phase 2, step S5)

For backend (Codex) and frontend (OpenCode) integration. All endpoints are
tenant-scoped; identity comes from verified credentials only.

## Concepts

An **approval** authorizes exactly one protected action, bound to:
verified requester identity, `action`, `resource (type,id)`, canonical
`request_hash`, `policy_version`, `context_version`. Single-use, expiring.

States: `pending → approved | rejected | expired | cancelled`;
`approved → consumed | revoked | expired`. Terminals: rejected, expired,
cancelled, consumed, revoked.

## Endpoints (suggested REST mapping)

| Method | Path | Actor | Scope | Effect |
|---|---|---|---|---|
| POST | `/api/v1/approvals` | agent/service/human | `approvals.request` | create PENDING |
| GET | `/api/v1/approvals?status=pending` | reviewer | `approvals.review`/`admin` | list pending (own org) |
| GET | `/api/v1/approvals/{id}` | requester/reviewer | — | detail via `approval_view()` |
| POST | `/api/v1/approvals/{id}/decision` | human reviewer | `approvals.review` | `{approve: bool, reason}` |
| POST | `/api/v1/approvals/{id}/cancel` | requester/admin | — | cancel pending |
| POST | `/api/v1/approvals/{id}/revoke` | human admin | `approvals.admin` | revoke approved |
| POST | `/api/v1/approvals/{id}/consume` | internal only | — | execution-time single-use |

`consume` is **not** a public endpoint — it is invoked by protected services
(gateway/MCP executor) at execution time with the full binding. Any binding,
context-version or policy-version mismatch → denied, approval stays usable
only if nothing changed.

## Rules enforced server-side

- Only **humans** with `approvals.review` (or `approvals.admin`) can decide.
- Assigned reviewer enforced when set; admin can override.
- **Requester can never approve own request** (`self_approval_forbidden`).
- Agents can never decide.
- Pending approvals block the protected action (gateway returns 202-style
  pending; nothing executes).
- Expiry: `expires_at` (default 4h, max 7d); sweep via `expire_due()`.
- Optimistic versioning → concurrent decisions conflict safely.
- Events emitted for every transition (`ApprovalEvent` via sink).

## Python API (composition)

```python
engine = ApprovalEngine(store=..., sink=...)
workflow = ApprovalWorkflow(engine, notifier=...)

# Request (agent path via MCP adapter):
adapter = ApprovalRequestAdapter(workflow)
approval_id = await adapter.request(
    organization_id=..., agent_ref=..., tool_ref=...,
    arguments_sha256="sha256:...", reason="high risk tool")

# Reviewer decision:
await workflow.decide(reviewer_actor, org, approval_id,
                      approve=True, reason="verified")

# Execution-time consume (protected service):
await engine.consume(org, approval_id, action=..., resource_type=...,
                     resource_id=..., request_hash=...,
                     context_version=..., expected_policy_version=...)
```

## Persistence

`ApprovalStore` port + `InMemoryApprovalStore` dev adapter. Durable tables
are Codex-owned (CR-1); production wiring fails closed until provided.
