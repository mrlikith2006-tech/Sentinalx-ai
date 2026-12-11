# MCP Security frontend

## Integration handoff

The only published MCP operation is `POST /api/v1/mcp`. It accepts
`tool_ref` and `evidence_ref` UUIDs, requires independent `mcp.submit`
authorization, and returns an accepted operation receipt. The Gateway can
return 501 until the service is connected. A receipt provides no decision,
invocation result, or approval state. The Phase 2 handoff documents the
adapter mismatch between the internal review method and the Gateway receipt.

The following data needs an authorized transport before the live dashboard
can render it.

- Server inventory and tool-to-server linkage. Devin's `ToolRecord` identifies
  an organization-scoped tool with no server reference.
- Tool registry reads, lifecycle history, and authorized registration,
  activation, suspension, reinstatement, and revocation.
- Effective scoped agent decisions, invocation history, response validation,
  MCP-specific health, and per-invocation resource usage.
- MCP registry and invocation events. The v1 generic event envelope does not
  publish Devin's MCP event kinds or provenance sufficient to identify them.
- Review-result retrieval and approval processing for a specific tool request.
  The dashboard uses no inferred approval state.

## Presentation

The optional development preview is a static fictional dataset based on
Devin's `ToolRecord`, `ToolEvent`, and `InvocationRecord`. It uses names
from Devin's harmless development executor and includes no tool execution.
The synthetic server row illustrates the future inventory. It has no link to
tool records or network destination. Scope decisions are supplied by the
fixture and do not grant permissions.

Latencies represent total gateway attempt time. The overview averages
completed records only. Errors count failed outcomes and explicit execution
or response error codes. Ordinary denials and human approval requirements
are excluded. A record with an explicit response failure shows that failure.
Other incomplete records show that no response validation outcome was
recorded. Registry limits describe configuration. Actual I/O, CPU, or
memory telemetry is unavailable.

The frontend displays safe references and structured status metadata.
Arguments, results, their hashes, raw schemas, credentials, and arbitrary
event details are omitted.
