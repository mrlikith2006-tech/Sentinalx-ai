# MCP security gateway — interface specification (for Claude Code integration)

## MCP specification compatibility

The gateway implements the **defensive authorization boundary** for MCP-style
tool invocation, interoperating with the MCP tool model as specified in
**MCP spec version `2025-06-18`** (JSON-RPC 2.0 message envelope; tools with
name, description, inputSchema, optional outputSchema). `MCP_SPEC_VERSION`
is exported for version negotiation. This service is *not* an MCP transport
server — Claude Code owns transport wiring (stdio/HTTP/SSE) and should adapt
incoming `tools/call` requests into `InvocationRequest`.

## Integration surface

### Ports (all async, all fail closed)

```python
IdentityPort.verify(credential: str) -> VerifiedPrincipal
#   Wraps security.identity.authentication.GatewayIdentityAdapter (S1).
#   Any exception => invocation DENIED ("unauthenticated").

ApprovalPort.request(*, organization_id, agent_ref, tool_ref,
                     arguments_sha256, reason) -> UUID
#   Implemented by security/human_approval (S5, pending). Until wired, pass
#   None: high-risk invocations return APPROVAL_REQUIRED with
#   approval_ref=None (still never executes).

ToolExecutor.execute(tool: ToolRecord, arguments: dict,
                     *, timeout_seconds: float) -> Any
#   Executes ONLY after ALLOW. Must be harmless/bounded/tenant-scoped.
#   MockToolExecutor ships for dev/tests (echo/add/current_time_utc/
#   synthetic.review only — no commands, no network, no FS).
#   Production adapter (e.g. containerized MCP server bridge) is a
#   Claude Code / Cline composition concern.
```

### Gateway API

```python
gw = McpGateway(registry=..., authorizer=..., validator=..., executor=...,
                identity=..., approval=..., invocation_store=..., invocation_sink=...)

result: InvocationResult = await gw.invoke(credential, InvocationRequest(
    tool_ref=UUID, arguments={...}, session_id=UUID|None))
#   outcome: completed | denied | approval_required | failed
#   NEVER raises for policy outcomes; raises only for malformed input.

receipt = await gw.submit_review(credential, tool_ref, evidence_ref)
#   POST /api/v1/mcp path — review submission only, NEVER executes.

history = await gw.history(org, agent_ref, limit=100)
health = await gw.health()   # reports port availability + spec version
```

### Registry lifecycle (REST mapping suggestion)

| Operation | Actor | Scope |
|---|---|---|
| `register` | human/service | `mcp.register` |
| `activate` / `revoke` | human/service | `mcp.admin` |
| `suspend` / `reinstate` | **human only** | `mcp.admin` |
| `invoke` | verified agent | `tools.invoke` grant (scoped to tool name) |

Agents can never register tools or change lifecycle — same rule as identity.

## Hard guarantees

- Workflow order is fixed: identity → lookup/status → schema → permission →
  approval → execution → output validation → audit. No step is skippable.
- Org isolation: tools and invocations are org-scoped; cross-tenant tool_ref
  resolves as not-found.
- Arguments/results are hashed (`sha256:`) for audit — raw payloads are never
  stored in `InvocationRecord` or events.
- Tool descriptions/arguments/results are never treated as instructions.
- Limits: per-tool sliding-window rate limit, per-agent ceiling, argument
  size cap (256 KiB), result cap (min(tool, 8 MiB)), execution timeout
  (min(tool.timeout, 30 s)) via `asyncio.timeout`.
- Suspension/revocation take effect on the next `invoke` (status checked
  live, no caching of tool state).
- Unavailable identity/authorizer/executor/approval ports all fail closed.

## Not yet wired (explicit)

- Durable `ToolStore`/`InvocationStore` (in-memory adapters; Postgres tables
  are Codex-owned, CR-1).
- `ApprovalPort` implementation — `security/human_approval/` (next step S5).
- Production `ToolExecutor` — must be supplied by integration owner; the
  gateway will fail closed (`executor_unavailable`) until then.
