export type ToolStatus = "registered" | "active" | "suspended" | "revoked";
export type ToolRisk = "low" | "medium" | "high" | "critical";
export type Authorization =
  "allow" | "deny" | "require_approval" | "unavailable";
export type InvocationOutcome =
  "completed" | "denied" | "approval_required" | "failed";

/** UI projection of Devin's ToolRecord. Capabilities are fixture descriptions, not grants. */
export type PreviewTool = {
  tool_ref: string;
  name: string;
  version: string;
  description: string;
  status: ToolStatus;
  risk_class: ToolRisk;
  requires_approval: boolean;
  has_output_schema: boolean;
  rate_limit_per_minute: number;
  timeout_seconds: number;
  max_output_bytes: number;
  registered_at: string;
  record_version: number;
};

/** Safe fields from InvocationRecord. Argument hashes and request/response contents are omitted. */
export type PreviewInvocation = {
  invocation_id: string;
  tool_ref: string;
  agent_ref: string;
  outcome: InvocationOutcome;
  reason_codes: readonly string[];
  latency_ms: number;
  occurred_at: string;
  approval_ref: string | null;
};

export type PreviewRegistryEvent = {
  event_id: string;
  tool_ref: string;
  kind: `mcp.tool.${"registered" | "activated" | "suspended" | "reinstated" | "revoked"}`;
  occurred_at: string;
};

export type McpPreview = {
  server: { name: string; transport: string; spec: string };
  tools: readonly PreviewTool[];
  invocations: readonly PreviewInvocation[];
  registryEvents: readonly PreviewRegistryEvent[];
  decisions: readonly {
    agent_ref: string;
    tool_ref: string;
    decision: Authorization;
  }[];
};
