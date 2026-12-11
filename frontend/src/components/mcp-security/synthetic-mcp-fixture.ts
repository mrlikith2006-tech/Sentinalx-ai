import type { McpPreview, PreviewInvocation, PreviewTool } from "./mcp-types";

// Presentation fixture only. Nothing in this module executes a tool.
const registered_at = "2026-01-08T09:00:00Z";
const ids = {
  add: "00000000-0000-4000-8000-000000000101",
  review: "00000000-0000-4000-8000-000000000102",
  clock: "00000000-0000-4000-8000-000000000103",
  echo: "00000000-0000-4000-8000-000000000104",
};
const analyst = "fixture-agent-analyst";
const reader = "fixture-agent-reader";
const settings = {
  version: "1.0.0",
  has_output_schema: true,
  rate_limit_per_minute: 60,
  timeout_seconds: 5,
  max_output_bytes: 1024,
  registered_at,
};
const tools: PreviewTool[] = [
  {
    ...settings,
    tool_ref: ids.add,
    name: "add",
    description: "Add two synthetic numbers.",
    status: "active",
    risk_class: "low",
    requires_approval: false,
    record_version: 2,
  },
  {
    ...settings,
    tool_ref: ids.review,
    name: "synthetic.review",
    description: "Return a fixed demonstration review result.",
    status: "active",
    risk_class: "high",
    requires_approval: true,
    record_version: 2,
  },
  {
    ...settings,
    tool_ref: ids.clock,
    name: "current_time_utc",
    description: "Return a UTC timestamp in the development executor.",
    status: "suspended",
    risk_class: "low",
    requires_approval: false,
    record_version: 3,
  },
  {
    ...settings,
    tool_ref: ids.echo,
    name: "echo",
    description: "Echo synthetic fixture text in the development executor.",
    status: "revoked",
    risk_class: "low",
    requires_approval: false,
    record_version: 3,
  },
];
const invocations: PreviewInvocation[] = [
  {
    invocation_id: "fixture-invocation-4",
    tool_ref: ids.add,
    agent_ref: analyst,
    outcome: "completed",
    reason_codes: ["completed"],
    latency_ms: 8.2,
    occurred_at: "2026-01-08T11:14:00Z",
    approval_ref: null,
  },
  {
    invocation_id: "fixture-invocation-3",
    tool_ref: ids.review,
    agent_ref: analyst,
    outcome: "approval_required",
    reason_codes: ["approval_required"],
    latency_ms: 6.5,
    occurred_at: "2026-01-08T11:12:00Z",
    approval_ref: "fixture-approval-1",
  },
  {
    invocation_id: "fixture-invocation-2",
    tool_ref: ids.add,
    agent_ref: analyst,
    outcome: "denied",
    reason_codes: ["invalid_result"],
    latency_ms: 9.1,
    occurred_at: "2026-01-08T11:10:00Z",
    approval_ref: null,
  },
  {
    invocation_id: "fixture-invocation-1",
    tool_ref: ids.clock,
    agent_ref: reader,
    outcome: "denied",
    reason_codes: ["tool_suspended"],
    latency_ms: 1.4,
    occurred_at: "2026-01-08T11:07:00Z",
    approval_ref: null,
  },
];

export const syntheticMcpFixture: McpPreview = {
  server: {
    name: "Local demonstration executor",
    transport: "In-process fixture",
    spec: "2025-06-18",
  },
  tools,
  invocations,
  registryEvents: [
    {
      event_id: "fixture-registry-1",
      tool_ref: ids.clock,
      kind: "mcp.tool.suspended",
      occurred_at: "2026-01-08T10:55:00Z",
    },
    {
      event_id: "fixture-registry-2",
      tool_ref: ids.echo,
      kind: "mcp.tool.revoked",
      occurred_at: "2026-01-08T10:57:00Z",
    },
  ],
  decisions: [
    { agent_ref: analyst, tool_ref: ids.add, decision: "allow" },
    { agent_ref: analyst, tool_ref: ids.review, decision: "require_approval" },
    { agent_ref: analyst, tool_ref: ids.clock, decision: "deny" },
    { agent_ref: reader, tool_ref: ids.add, decision: "deny" },
    { agent_ref: reader, tool_ref: ids.echo, decision: "deny" },
  ],
};
