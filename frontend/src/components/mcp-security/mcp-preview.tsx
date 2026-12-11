import { useState } from "react";
import { DistributionChart } from "@/components/dashboard/dashboard-visuals";
import {
  Button,
  Card,
  DataTable,
  Dialog,
  EmptyState,
  Input,
  MetricCard,
  SelectField,
  StatusIndicator,
  Timeline,
  type DataColumn,
} from "@/components/ui";
import type {
  Authorization,
  InvocationOutcome,
  McpPreview,
  PreviewInvocation,
  PreviewTool,
} from "./mcp-types";

const statuses = ["registered", "active", "suspended", "revoked"] as const;
const outcomes: Record<InvocationOutcome, string> = {
  completed: "Completed",
  denied: "Denied",
  approval_required: "Approval required",
  failed: "Failed",
};
const decisions: Record<Authorization, string> = {
  allow: "Allow",
  deny: "Deny",
  require_approval: "Approval required",
  unavailable: "Unavailable",
};
const errorCodes = new Set([
  "execution_timeout",
  "execution_failed",
  "service_unavailable",
  "executor_unavailable",
  "invalid_result",
  "result_too_large",
  "result_not_serializable",
]);
const responseErrors = new Set([
  "invalid_result",
  "result_too_large",
  "result_not_serializable",
]);
const meanMs = (rows: readonly PreviewInvocation[]) =>
  rows.length
    ? `${(rows.reduce((sum, row) => sum + row.latency_ms, 0) / rows.length).toFixed(1)} ms`
    : "Unavailable";

function responseValidation(row: PreviewInvocation, tool?: PreviewTool) {
  if (row.reason_codes.some((code) => responseErrors.has(code)))
    return "Failed response validation";
  if (row.outcome === "completed")
    return tool?.has_output_schema
      ? "Passed response validator"
      : "Schema validation unconfirmed";
  return "No response validation outcome recorded";
}

function ToolDetails({ tool }: { tool: PreviewTool }) {
  const needsApproval =
    tool.requires_approval ||
    tool.risk_class === "high" ||
    tool.risk_class === "critical";
  return (
    <Dialog
      title={tool.name}
      description="Synthetic tool metadata"
      trigger={
        <Button
          variant="secondary"
          size="sm"
          aria-label={`View tool ${tool.name}`}
        >
          View tool
        </Button>
      }
    >
      <dl className="mcp-facts">
        <div>
          <dt>Capability</dt>
          <dd>{tool.description}</dd>
        </div>
        <div>
          <dt>Tool reference</dt>
          <dd>
            <code>{tool.tool_ref}</code>
          </dd>
        </div>
        <div>
          <dt>Tool / registry record version</dt>
          <dd>
            {tool.version} / {tool.record_version}
          </dd>
        </div>
        <div>
          <dt>Registered</dt>
          <dd>
            <time dateTime={tool.registered_at}>{tool.registered_at}</time>
          </dd>
        </div>
        <div>
          <dt>Registry status</dt>
          <dd>{tool.status}</dd>
        </div>
        <div>
          <dt>Risk class</dt>
          <dd>{tool.risk_class}</dd>
        </div>
        <div>
          <dt>Human approval</dt>
          <dd>
            {needsApproval
              ? "Required by tool policy"
              : "Tool policy does not require approval"}
          </dd>
        </div>
        <div>
          <dt>Response schema</dt>
          <dd>{tool.has_output_schema ? "Configured" : "Absent"}</dd>
        </div>
        <div>
          <dt>Configured request limit</dt>
          <dd>{tool.rate_limit_per_minute} per minute</dd>
        </div>
        <div>
          <dt>Configured timeout</dt>
          <dd>{tool.timeout_seconds} s</dd>
        </div>
        <div>
          <dt>Configured output cap</dt>
          <dd>{tool.max_output_bytes.toLocaleString("en")} bytes</dd>
        </div>
      </dl>
      <p>
        Invocation requires an active tool and an independent scoped
        authorization decision. Limits describe configuration. CPU, memory, and
        actual traffic usage are unavailable.
      </p>
    </Dialog>
  );
}

const toolColumns: DataColumn<PreviewTool>[] = [
  { key: "name", header: "Tool", render: (row) => <strong>{row.name}</strong> },
  { key: "capability", header: "Capability", render: (row) => row.description },
  {
    key: "status",
    header: "Registry status",
    render: (row) => (
      <StatusIndicator
        label={row.status}
        tone={
          row.status === "active"
            ? "success"
            : row.status === "revoked"
              ? "critical"
              : "warning"
        }
      />
    ),
  },
  { key: "risk", header: "Risk class", render: (row) => row.risk_class },
  {
    key: "detail",
    header: "Metadata",
    render: (row) => <ToolDetails tool={row} />,
  },
];

function Registry({ tools }: { tools: McpPreview["tools"] }) {
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const term = search.trim().toLowerCase();
  const rows = tools.filter(
    (tool) =>
      (status === "all" || tool.status === status) &&
      [tool.name, tool.description, tool.tool_ref].some((value) =>
        value.toLowerCase().includes(term),
      ),
  );
  return (
    <Card
      title="Tool registry"
      description="Active tools are eligible for authorization evaluation. Each invocation still needs a scoped grant."
    >
      <div className="mcp-controls">
        <Input
          label="Search tools"
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <SelectField
          label="Registry status"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          options={[
            { value: "all", label: "All statuses" },
            ...statuses.map((value) => ({ value, label: value })),
          ]}
        />
      </div>
      {rows.length ? (
        <DataTable
          caption="Synthetic tool inventory"
          columns={toolColumns}
          rows={rows}
          getRowId={(row) => row.tool_ref}
        />
      ) : (
        <EmptyState
          title="No matching tools"
          description="Change the search or registry status filter."
        />
      )}
    </Card>
  );
}

function InvocationDetails({
  row,
  tool,
}: {
  row: PreviewInvocation;
  tool?: PreviewTool;
}) {
  return (
    <Dialog
      title="Invocation assessment"
      description="Synthetic invocation metadata"
      trigger={
        <Button
          variant="secondary"
          size="sm"
          aria-label={`View ${row.invocation_id}`}
        >
          View assessment
        </Button>
      }
    >
      <dl className="mcp-facts">
        <div>
          <dt>Invocation</dt>
          <dd>
            <code>{row.invocation_id}</code>
          </dd>
        </div>
        <div>
          <dt>Agent</dt>
          <dd>{row.agent_ref}</dd>
        </div>
        <div>
          <dt>Tool</dt>
          <dd>{tool?.name ?? row.tool_ref}</dd>
        </div>
        <div>
          <dt>Outcome</dt>
          <dd>{outcomes[row.outcome]}</dd>
        </div>
        <div>
          <dt>Reason codes</dt>
          <dd>
            {row.reason_codes.map((code) => (
              <code key={code}>{code} </code>
            ))}
          </dd>
        </div>
        <div>
          <dt>Human approval reference</dt>
          <dd>{row.approval_ref ?? "None recorded"}</dd>
        </div>
        <div>
          <dt>Response validation</dt>
          <dd>{responseValidation(row, tool)}</dd>
        </div>
        <div>
          <dt>Gateway elapsed time</dt>
          <dd>{row.latency_ms} ms</dd>
        </div>
      </dl>
      <p>
        The history record supplies an outcome and reason codes. Per-stage
        timings and underlying request or response contents are unavailable.
      </p>
    </Dialog>
  );
}

export function McpPreviewPanel({ data }: { data: McpPreview }) {
  const findTool = (id: string) =>
    data.tools.find((tool) => tool.tool_ref === id);
  const toolName = (id: string) => findTool(id)?.name ?? id;
  const agents = [...new Set(data.decisions.map((row) => row.agent_ref))];
  const completed = data.invocations.filter(
    (row) => row.outcome === "completed",
  );
  const errors = data.invocations.filter(
    (row) =>
      row.outcome === "failed" ||
      row.reason_codes.some((code) => errorCodes.has(code)),
  );
  const distribution = (Object.keys(outcomes) as InvocationOutcome[]).map(
    (outcome) => ({
      label: outcomes[outcome],
      value: data.invocations.filter((row) => row.outcome === outcome).length,
      tone: "info" as const,
    }),
  );
  const invocationColumns: DataColumn<PreviewInvocation>[] = [
    {
      key: "time",
      header: "Time (UTC)",
      render: (row) => (
        <time dateTime={row.occurred_at}>{row.occurred_at}</time>
      ),
    },
    { key: "tool", header: "Tool", render: (row) => toolName(row.tool_ref) },
    {
      key: "outcome",
      header: "Outcome",
      render: (row) => outcomes[row.outcome],
    },
    {
      key: "validation",
      header: "Response validator",
      render: (row) => responseValidation(row, findTool(row.tool_ref)),
    },
    {
      key: "latency",
      header: "Elapsed",
      render: (row) => `${row.latency_ms} ms`,
    },
    {
      key: "detail",
      header: "Details",
      render: (row) => (
        <InvocationDetails row={row} tool={findTool(row.tool_ref)} />
      ),
    },
  ];
  const events = [
    ...data.registryEvents.map((row) => ({
      id: row.event_id,
      title: row.kind,
      description: toolName(row.tool_ref),
      timestamp: row.occurred_at,
    })),
    ...data.invocations.map((row) => ({
      id: row.invocation_id,
      title: outcomes[row.outcome],
      description: `${toolName(row.tool_ref)} · ${row.reason_codes.join(", ")}`,
      timestamp: row.occurred_at,
    })),
  ].sort((a, b) => b.timestamp.localeCompare(a.timestamp));
  const revocations = data.registryEvents.filter(
    (row) => row.kind === "mcp.tool.revoked",
  );

  return (
    <section className="mcp-stack" aria-labelledby="mcp-preview-heading">
      <header>
        <h2 id="mcp-preview-heading">Synthetic development preview</h2>
        <p>
          Every record and timing below is illustrative. The preview has no
          connection to an organization or an MCP server.
        </p>
      </header>
      <div className="mcp-grid">
        <MetricCard
          label="Active registry records"
          value={data.tools.filter((row) => row.status === "active").length}
          detail="Synthetic inventory"
        />
        <MetricCard
          label="Mean completed invocation latency"
          value={meanMs(completed)}
          detail={`${completed.length} completed fixture records`}
        />
        <MetricCard
          label="Invocation errors"
          value={errors.length}
          detail={`Of ${data.invocations.length} fixture records. Excludes ordinary denials and approval requests.`}
        />
      </div>
      <Card
        title="Server inventory preview"
        description="The tool registry contract has no server reference. This illustrative server entry is independent of the tool inventory."
      >
        <dl className="mcp-facts">
          <div>
            <dt>Label</dt>
            <dd>{data.server.name}</dd>
          </div>
          <div>
            <dt>Source</dt>
            <dd>{data.server.transport}</dd>
          </div>
          <div>
            <dt>Contract compatibility</dt>
            <dd>{data.server.spec}</dd>
          </div>
          <div>
            <dt>Availability</dt>
            <dd>Not probed</dd>
          </div>
        </dl>
      </Card>
      <Registry tools={data.tools} />
      <Card
        title="Agent-to-tool permission matrix"
        description="Synthetic authorization snapshots. Unavailable means the fixture provides no decision for that pair."
      >
        <div className="mcp-table-scroll">
          <table>
            <caption>Illustrative scoped tool decisions by agent</caption>
            <thead>
              <tr>
                <th scope="col">Agent</th>
                {data.tools.map((tool) => (
                  <th scope="col" key={tool.tool_ref}>
                    {tool.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {agents.map((agent) => (
                <tr key={agent}>
                  <th scope="row">{agent}</th>
                  {data.tools.map((tool) => {
                    const status = data.decisions.find(
                      (row) =>
                        row.tool_ref === tool.tool_ref &&
                        row.agent_ref === agent,
                    )?.decision;
                    return (
                      <td key={tool.tool_ref}>
                        {decisions[status ?? "unavailable"]}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card title="Invocation history">
        <DataTable
          caption="Synthetic MCP invocation records"
          columns={invocationColumns}
          rows={data.invocations}
          getRowId={(row) => row.invocation_id}
        />
      </Card>
      <div className="mcp-grid">
        <Card title="Invocation outcomes">
          <DistributionChart
            items={distribution}
            scopeNote="Counts from the synthetic invocation history."
          />
        </Card>
        <Card title="Revocation history">
          <Timeline
            label="Synthetic revocations"
            items={revocations.map((row) => ({
              id: row.event_id,
              title: `${toolName(row.tool_ref)} revoked`,
              timestamp: row.occurred_at,
              tone: "critical",
            }))}
          />
        </Card>
      </div>
      <Card title="MCP security event timeline">
        <Timeline
          label="Synthetic MCP registry and invocation events"
          items={events}
        />
      </Card>
    </section>
  );
}
