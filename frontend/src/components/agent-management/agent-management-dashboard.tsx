"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Bot, ShieldCheck } from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { useAgents } from "@/hooks/use-gateway-queries";
import { AgentStatusIndicator } from "@/components/security/indicators";
import {
  Card,
  DataTable,
  DateRangeSelector,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  Pagination,
  SearchField,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import type { AgentRecord } from "@/components/dashboard/metrics";
import { DataUnavailable } from "@/components/dashboard/dashboard-visuals";

const PAGE_SIZE = 50;
const statusVocabulary = [
  "registered",
  "active",
  "suspended",
  "revoked",
  "expired",
] as const;

function sinceDate(from: string): string | undefined {
  if (!from) return undefined;
  const timestamp = new Date(`${from}T00:00:00.000Z`);
  return Number.isNaN(timestamp.getTime())
    ? undefined
    : timestamp.toISOString();
}

function AgentComparison({ agents }: { agents: readonly AgentRecord[] }) {
  const [leftId, setLeftId] = useState(agents[0]?.id ?? "");
  const [rightId, setRightId] = useState(agents[1]?.id ?? "");
  const left = agents.find((agent) => agent.id === leftId);
  const right = agents.find((agent) => agent.id === rightId);
  const timestamps = [left, right]
    .filter((agent): agent is AgentRecord => Boolean(agent))
    .map((agent) => Date.parse(agent.created_at));
  const min = Math.min(...timestamps);
  const max = Math.max(...timestamps);
  const position = (record: AgentRecord) =>
    max === min
      ? 50
      : 8 + ((Date.parse(record.created_at) - min) / (max - min)) * 84;
  const options = agents.map((agent) => ({
    value: agent.id,
    label: `${agent.agent_ref.slice(0, 8)}…`,
  }));
  const summary =
    left && right
      ? `Registration time comparison. ${left.agent_ref} registered ${new Date(left.created_at).toISOString()}. ${right.agent_ref} registered ${new Date(right.created_at).toISOString()}. The API exposes no lifecycle, permission, trust or capability comparison fields.`
      : "Choose two agent records from the loaded page to compare their registration timestamps.";

  return (
    <Card
      title="Agent comparison"
      description="Available metadata comparison · registration time only"
    >
      <div className="am-compare-controls">
        <SelectField
          label="First agent"
          value={leftId}
          onChange={(event) => setLeftId(event.target.value)}
          options={options}
          placeholder="Choose an agent"
          disabled={!options.length}
        />
        <SelectField
          label="Second agent"
          value={rightId}
          onChange={(event) => setRightId(event.target.value)}
          options={options}
          placeholder="Choose an agent"
          disabled={!options.length}
        />
      </div>
      {left && right ? (
        <div className="am-compare-viz" role="img" aria-label={summary}>
          <div className="am-compare-track" aria-hidden="true">
            <span
              className="am-compare-point am-point-left"
              style={{ left: `${position(left)}%` }}
            />
            <span
              className="am-compare-point am-point-right"
              style={{ left: `${position(right)}%` }}
            />
          </div>
          <div className="am-compare-legend">
            <span>
              <i className="am-point-left" />
              {left.agent_ref.slice(0, 8)}… ·{" "}
              {new Date(left.created_at).toLocaleDateString()}
            </span>
            <span>
              <i className="am-point-right" />
              {right.agent_ref.slice(0, 8)}… ·{" "}
              {new Date(right.created_at).toLocaleDateString()}
            </span>
          </div>
        </div>
      ) : (
        <p className="am-muted">
          Select two records from this page. Comparison does not imply lifecycle
          or trust equivalence.
        </p>
      )}
    </Card>
  );
}

export function AgentManagementDashboard() {
  const { state } = useSession();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const start = sinceDate(from);
  const query = useAgents({
    limit: PAGE_SIZE,
    offset,
    sort: "-created_at",
    ...(start ? { since: start } : {}),
  });
  const page = query.data?.data;
  const validRange = !from || !to || from <= to;
  const records = useMemo(
    () =>
      (page?.items ?? []).filter((agent) => {
        if (!validRange) return false;
        if (to && agent.created_at.slice(0, 10) > to) return false;
        const normalized = search.trim().toLowerCase();
        return (
          !normalized ||
          [agent.agent_ref, agent.id, agent.created_at].some((value) =>
            value.toLowerCase().includes(normalized),
          )
        );
      }),
    [page, search, to, validRange],
  );
  const columns: readonly DataColumn<AgentRecord>[] = [
    {
      key: "agent_ref",
      header: "Agent identity",
      render: (agent) => (
        <div className="am-agent-cell">
          <Link href={`/agent-management/${agent.id}`}>
            {agent.agent_ref}
            <ArrowUpRight size={13} aria-hidden="true" />
          </Link>
          <small>Record {agent.id}</small>
        </div>
      ),
    },
    {
      key: "lifecycle",
      header: "Lifecycle",
      render: () => <AgentStatusIndicator status="unknown" />,
    },
    {
      key: "owner",
      header: "Owner",
      render: () => <span className="am-unavailable-value">Not exposed</span>,
    },
    {
      key: "capabilities",
      header: "Capabilities / permissions",
      render: () => <span className="am-unavailable-value">Not exposed</span>,
    },
    {
      key: "trust",
      header: "Trust",
      render: () => <span className="am-unavailable-value">Unavailable</span>,
    },
    {
      key: "created_at",
      header: "Registered",
      render: (agent) => (
        <time dateTime={agent.created_at}>
          {new Date(agent.created_at)
            .toISOString()
            .replace("T", " ")
            .replace(".000Z", " UTC")}
        </time>
      ),
    },
  ];
  const totalLabel = !serverSession
    ? "Unavailable"
    : query.isLoading && !page
      ? "Loading"
      : page
        ? `${page.items.length}${page.has_more ? "+" : ""}`
        : "Unavailable";

  return (
    <div className="agent-management" id="agent-management-main">
      <header className="am-header">
        <div>
          <p className="am-eyebrow">
            <Bot size={14} aria-hidden="true" /> IDENTITY INTELLIGENCE / AGENT
            REGISTRY
          </p>
          <h1>Agent management</h1>
          <p>
            Review organization-scoped agent identity references and the
            metadata exposed by Gateway v1.
          </p>
        </div>
        <StatusIndicator
          label="Read-only contract view"
          tone="info"
          icon={<ShieldCheck size={13} />}
        />
      </header>

      {!serverSession && (
        <div className="am-session-note" role="status">
          {state.session?.source === "development-mock"
            ? "Development mock identity · protected agent data is not queried."
            : "A server-verified session is required to query the agent registry."}
        </div>
      )}
      {query.data && (
        <div className="am-source-note" role="status">
          {query.data.source === "development-mock"
            ? "Development API mock · empty collection preview, not agent registry evidence."
            : "Gateway API response · the v1 contract does not attest the source or operational provenance of underlying records."}
        </div>
      )}
      <section className="am-overview" aria-label="Agent registry overview">
        <article>
          <span>Registered records loaded</span>
          <strong>{totalLabel}</strong>
          <small>
            {page?.has_more
              ? "More records remain beyond this page."
              : "Count reflects only a successful current page."}
          </small>
        </article>
        <article>
          <span>Lifecycle status</span>
          <strong>Unavailable</strong>
          <small>Agent metadata has no status field.</small>
        </article>
        <article>
          <span>Trust assessment</span>
          <strong>Unavailable</strong>
          <small>No trust summary read endpoint is published.</small>
        </article>
        <article>
          <span>Organization scope</span>
          <strong>{serverSession ? "Verified" : "Unavailable"}</strong>
          <small>
            Derived from the server-managed session, not a client filter.
          </small>
        </article>
      </section>

      <section className="am-filter-panel" aria-label="Agent inventory filters">
        <div>
          <SearchField
            label="Search loaded agents"
            placeholder="Agent reference, record ID or registration date"
            value={search}
            onChange={(value) => {
              setSearch(value);
              setOffset(0);
            }}
          />
          <p>
            Search applies to the current API page only. Use pagination to
            search additional pages.
          </p>
        </div>
        <DateRangeSelector
          label="Registration date (UTC)"
          from={from}
          to={to}
          onChange={(range) => {
            setFrom(range.from);
            setTo(range.to);
            setOffset(0);
          }}
          error={
            !validRange
              ? "Start date must be on or before end date."
              : undefined
          }
        />
      </section>

      <Card
        title="Agent inventory"
        description={`GET /api/v1/agents · ${page?.has_more ? "current page is partial" : "current page returned"} · status, owner, capability, permission and trust fields are not in the v1 projection`}
      >
        {query.isLoading && !page ? (
          <LoadingSkeleton lines={5} />
        ) : query.isError && !page ? (
          <ErrorState
            title="Agent registry unavailable"
            description="The Gateway agent collection could not be loaded for this verified organization."
          />
        ) : !serverSession && !page ? (
          <DataUnavailable detail="Protected agent records are not queried without a server-verified identity and organization." />
        ) : !page ? (
          <DataUnavailable detail="No successful agent response is available." />
        ) : !validRange ? (
          <EmptyState
            title="Invalid date range"
            description="Choose a start date on or before the end date."
          />
        ) : (
          <>
            <DataTable
              caption="Organization-scoped agent identity metadata"
              columns={columns}
              rows={records}
              getRowId={(agent) => agent.id}
              empty={
                <EmptyState
                  title="No matching agent references"
                  description={
                    page.has_more
                      ? "No records on this page match. Search additional pages or revise the date filter."
                      : "The successful API response returned no records matching the current filters."
                  }
                />
              }
              className="am-agent-table"
            />
            <Pagination
              offset={page.offset}
              limit={page.limit}
              hasMore={page.has_more}
              onOffsetChange={setOffset}
              label="Agent inventory"
            />
          </>
        )}
      </Card>

      <AgentComparison agents={records} />

      <div className="am-action-grid">
        <DataUnavailable
          title="Registration unavailable"
          detail="Devin's identity contract defines AgentDraft and the agents.register authorization scope, but the published Gateway REST API exposes GET /agents only. No browser registration form or submission is available."
        />
        <DataUnavailable
          title="Suspension and revocation unavailable"
          detail="Devin's identity contract requires agents.lifecycle authorization and human-only suspension. The Gateway publishes no lifecycle mutation or approval route. These controls remain unavailable until an authorized backend workflow is integrated."
        />
      </div>
      <section
        className="am-lifecycle-contract"
        aria-label="Lifecycle vocabulary"
      >
        <h2>Identity lifecycle vocabulary</h2>
        <p>
          Supported by Devin's internal identity contract; the current REST
          Agent response does not return an agent lifecycle value.
        </p>
        <div>
          {statusVocabulary.map((status) => (
            <AgentStatusIndicator key={status} status={status} />
          ))}
        </div>
      </section>
    </div>
  );
}
