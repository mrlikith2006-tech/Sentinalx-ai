"use client";

import { memo, useCallback, useDeferredValue, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Download,
  RefreshCw,
  Shield,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { useAgents, useEvents } from "@/hooks/use-gateway-queries";
import { useLiveEvents } from "@/hooks/use-live-events";
import {
  Button,
  DataTable,
  DateRangeSelector,
  EmptyState,
  ErrorState,
  Pagination,
  SearchField,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { EventDetailDrawer } from "@/components/threat-monitoring/event-detail-drawer";
import { EventVisualizations } from "@/components/threat-monitoring/event-visualizations";
import {
  asMonitoredEvent,
  CATEGORY_LABELS,
  eventKey,
  eventTimeBounds,
  fromLiveFrame,
  matchesEventSearch,
  toSafeCsv,
  type MonitoredEvent,
} from "@/components/threat-monitoring/event-model";
import { gatewayQueryKeys } from "@/lib/api/query-keys";

const PAGE_LIMIT = 100;
const TABLE_LIMIT = 50;
const severityOptions = [
  { value: "all", label: "All severity" },
  { value: "error", label: "Error" },
  { value: "warning", label: "Warning" },
  { value: "info", label: "Informational" },
];
const categoryOptions = [
  { value: "all", label: "All event categories" },
  ...Object.entries(CATEGORY_LABELS).map(([value, label]) => ({
    value,
    label,
  })),
];
const rangeOptions = [
  { value: "1h", label: "Last hour" },
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "custom", label: "Custom dates" },
];
const requestedCategoryCoverage = [
  {
    label: "Suspicious input assessment",
    mapping: "No dedicated v1 event kind",
    state: "Not present in v1",
  },
  {
    label: "Behavioral anomaly assessment",
    mapping: "No dedicated v1 event kind",
    state: "Not present in v1",
  },
  {
    label: "Policy violation assessment",
    mapping: "No dedicated v1 event kind",
    state: "Not present in v1",
  },
  {
    label: "Privacy risk assessment",
    mapping: "privacy.assessed / privacy.blocked; no score details",
    state: "Partially represented",
  },
  {
    label: "Document integrity assessment",
    mapping: "No dedicated v1 event kind",
    state: "Not present in v1",
  },
  {
    label: "Service failure",
    mapping: "service.failed",
    state: "Published event kind",
  },
  {
    label: "Model uncertainty",
    mapping: "No dedicated v1 event kind",
    state: "Not present in v1",
  },
  {
    label: "Authorization denial",
    mapping: "authorization.denied",
    state: "Published event kind",
  },
] as const;

function formatTimestamp(timestamp?: string) {
  if (!timestamp) return "Timestamp not provided";
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime())
    ? "Invalid timestamp"
    : date.toISOString().replace("T", " ").replace(".000Z", " UTC");
}

function downloadCsv(rows: readonly MonitoredEvent[]) {
  if (!rows.length) return;
  const csv = toSafeCsv(rows);
  const url = URL.createObjectURL(
    new Blob([csv], { type: "text/csv;charset=utf-8" }),
  );
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `sentinelai-events-${new Date().toISOString().slice(0, 10)}.csv`;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const SecurityEventTable = memo(function SecurityEventTable({
  rows,
  onOpen,
}: {
  rows: readonly MonitoredEvent[];
  onOpen(item: MonitoredEvent): void;
}) {
  const columns: readonly DataColumn<MonitoredEvent>[] = [
    {
      key: "occurred_at",
      header: "Occurred (UTC)",
      render: (item) => (
        <time dateTime={item.event.occurred_at}>
          {formatTimestamp(item.event.occurred_at)}
        </time>
      ),
    },
    {
      key: "kind",
      header: "Event",
      render: (item) => (
        <span className="tm-event-kind">{item.event.kind}</span>
      ),
    },
    {
      key: "severity",
      header: "Severity",
      render: (item) => (
        <StatusIndicator
          label={item.severity}
          tone={
            item.severity === "error"
              ? "critical"
              : item.severity === "warning"
                ? "warning"
                : "info"
          }
        />
      ),
    },
    {
      key: "producer",
      header: "Producer",
      render: (item) => item.event.producer,
    },
    {
      key: "correlation_id",
      header: "Correlation ID",
      render: (item) => (
        <code className="tm-id">{item.event.correlation_id}</code>
      ),
    },
    {
      key: "details",
      header: "Details",
      render: (item) => (
        <Button variant="ghost" size="sm" onClick={() => onOpen(item)}>
          Inspect
        </Button>
      ),
    },
  ];
  return (
    <DataTable
      caption="Security events with severity, producer and correlation identifiers"
      columns={columns}
      rows={rows}
      getRowId={eventKey}
      empty={
        <EmptyState
          title="No matching security events"
          description="No loaded events match these filters. Check other pages for historical records."
        />
      }
      className="tm-event-table"
    />
  );
});

export function ThreatMonitoringDashboard({
  linkedEventId,
}: {
  linkedEventId?: string;
}) {
  const { state } = useSession();
  const session = state.session;
  return (
    <ThreatMonitoringContent
      key={`${session?.sessionId}:${session?.activeOrganizationId}:${linkedEventId ?? ""}`}
      linkedEventId={linkedEventId}
    />
  );
}

function ThreatMonitoringContent({
  linkedEventId,
}: {
  linkedEventId?: string;
}) {
  const { state, selectOrganization } = useSession();
  const queryClient = useQueryClient();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const organizationId = state.session?.activeOrganizationId ?? "";
  const [range, setRange] = useState("24h");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const [severity, setSeverity] = useState("all");
  const [category, setCategory] = useState("all");
  const [agentRef, setAgentRef] = useState("all");
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [offset, setHistoryOffset] = useState(0);
  const [tableOffset, setTableOffset] = useState(0);
  const setOffset = (next: number) => {
    setHistoryOffset(next);
    setTableOffset(0);
  };
  const [selectedEvent, setSelectedEvent] = useState<MonitoredEvent | null>(
    null,
  );
  const [linkedDismissed, dismissLinked] = useState(false);
  const [organizationError, setOrganizationError] = useState("");
  const live = useLiveEvents();
  const bounds = useMemo(
    () => eventTimeBounds(range, customFrom, customTo),
    [range, customFrom, customTo],
  );
  const validCustomRange =
    range !== "custom" || !customFrom || !customTo || customFrom <= customTo;
  const eventQuery = useEvents({
    limit: PAGE_LIMIT,
    offset,
    sort: "-created_at",
    ...(bounds.since ? { since: bounds.since } : {}),
  });
  const linkedQuery = useEvents(
    { limit: 1, id: linkedEventId },
    Boolean(linkedEventId),
  );
  const linkedEvent =
    linkedEventId && !linkedQuery.isError && linkedQuery.data?.source === "live"
      ? linkedQuery.data.data.items.find(
          (row) =>
            row.event_id?.toLowerCase() === linkedEventId.toLowerCase() &&
            row.organization_id.toLowerCase() === organizationId.toLowerCase(),
        )
      : undefined;
  const agentQuery = useAgents({ limit: PAGE_LIMIT, sort: "-created_at" });
  const page = eventQuery.data?.data;
  const agents = agentQuery.data?.data.items ?? [];

  const allEvents = useMemo(() => {
    const merged = new Map<string, MonitoredEvent>();
    for (const event of page?.items ?? []) {
      if (event.organization_id.toLowerCase() !== organizationId.toLowerCase())
        continue;
      const normalized = asMonitoredEvent(event);
      merged.set(eventKey(normalized), normalized);
    }
    for (const frame of live.events) {
      if (
        frame.event.organization_id.toLowerCase() !==
        organizationId.toLowerCase()
      )
        continue;
      const normalized = fromLiveFrame(frame);
      merged.set(eventKey(normalized), normalized);
    }
    return [...merged.values()].sort(
      (left, right) =>
        (right.event.occurred_at ? Date.parse(right.event.occurred_at) : 0) -
        (left.event.occurred_at ? Date.parse(left.event.occurred_at) : 0),
    );
  }, [live.events, organizationId, page]);

  const filteredEvents = useMemo(
    () =>
      allEvents.filter((item) => {
        if (!validCustomRange) return false;
        const timestampMs = item.event.occurred_at
          ? Date.parse(item.event.occurred_at)
          : Number.NaN;
        const sinceMs = bounds.since ? Date.parse(bounds.since) : undefined;
        if (
          sinceMs !== undefined &&
          (!Number.isFinite(timestampMs) || timestampMs < sinceMs)
        )
          return false;
        const occurredDay = Number.isFinite(timestampMs)
          ? new Date(timestampMs).toISOString().slice(0, 10)
          : undefined;
        if (bounds.fromDay && occurredDay && occurredDay < bounds.fromDay)
          return false;
        if (bounds.toDay && occurredDay && occurredDay > bounds.toDay)
          return false;
        if (bounds.toDay && !occurredDay) return false;
        if (severity !== "all" && item.severity !== severity) return false;
        if (category !== "all" && item.category !== category) return false;
        if (agentRef !== "all" && item.event.subject_ref !== agentRef)
          return false;
        return matchesEventSearch(item, deferredSearch);
      }),
    [
      agentRef,
      allEvents,
      bounds.fromDay,
      bounds.since,
      bounds.toDay,
      category,
      deferredSearch,
      severity,
      validCustomRange,
    ],
  );

  const visibleOffset = Math.min(
    tableOffset,
    Math.max(
      0,
      Math.floor((filteredEvents.length - 1) / TABLE_LIMIT) * TABLE_LIMIT,
    ),
  );
  const visibleRows = useMemo(
    () => filteredEvents.slice(visibleOffset, visibleOffset + TABLE_LIMIT),
    [filteredEvents, visibleOffset],
  );
  const counts = useMemo(() => {
    let live = 0;
    let errors = 0;
    let warnings = 0;
    for (const item of filteredEvents) {
      if (item.transport === "live") live++;
      if (item.severity === "error") errors++;
      if (item.severity === "warning") warnings++;
    }
    return { live, errors, warnings };
  }, [filteredEvents]);

  const {
    live: liveCount,
    errors: errorCount,
    warnings: warningCount,
  } = counts;
  const refreshing = eventQuery.isFetching || agentQuery.isFetching;
  const lastUpdated = eventQuery.dataUpdatedAt
    ? new Date(eventQuery.dataUpdatedAt)
    : undefined;
  const organizations = (state.session?.organizations ?? []).map((org) => ({
    value: org.organizationId,
    label: org.displayName,
  }));

  const refresh = useCallback(async () => {
    await Promise.all(
      ["agents", "events"].map((service) =>
        queryClient.invalidateQueries({
          queryKey: gatewayQueryKeys.service(service),
        }),
      ),
    );
  }, [queryClient]);

  const setPreset = (value: string) => {
    setRange(value);
    setOffset(0);
  };
  const changeOrganization = (value: string) => {
    setOrganizationError("");
    setOffset(0);
    setAgentRef("all");
    setSelectedEvent(null);
    void selectOrganization(value).catch(() =>
      setOrganizationError(
        "Organization change was not confirmed. Verify your session before continuing.",
      ),
    );
  };

  return (
    <div className="threat-monitoring" id="threat-monitoring-main">
      <header className="tm-header">
        <div>
          <p className="tm-eyebrow">
            <Shield size={14} aria-hidden="true" /> SENTINELAI X / DEFENSIVE
            EVENT MONITOR
          </p>
          <h1>Threat monitoring</h1>
          <p>
            Live, organization-scoped security event telemetry. Events describe
            recorded assessments and decisions; they are not independently
            verified incidents.
          </p>
        </div>
        <div className="tm-connection" aria-live="polite">
          {live.connection === "connected" ? (
            <StatusIndicator
              label="Live feed connected"
              tone="success"
              icon={<Wifi size={13} />}
            />
          ) : live.connection === "connecting" ||
            live.connection === "reconnecting" ? (
            <StatusIndicator
              label={
                live.connection === "connecting" ? "Connecting" : "Reconnecting"
              }
              tone="warning"
            />
          ) : live.connection === "denied" ? (
            <StatusIndicator
              label="Live feed access denied"
              tone="critical"
              icon={<WifiOff size={13} />}
            />
          ) : (
            <StatusIndicator
              label={
                live.connection === "unavailable"
                  ? "Live feed unavailable"
                  : "Disconnected · historical view"
              }
              tone="unknown"
              icon={<WifiOff size={13} />}
            />
          )}
          <span>
            {lastUpdated
              ? `${eventQuery.isError ? "Refresh failed · cached REST snapshot" : eventQuery.isStale ? "Stale REST snapshot" : "REST snapshot"} ${lastUpdated.toISOString().replace("T", " ").slice(0, 19)} UTC`
              : "No successful REST snapshot"}
          </span>
        </div>
      </header>

      {!serverSession && (
        <div className="tm-notice" role="status">
          <AlertTriangle size={16} aria-hidden="true" />
          {state.session?.source === "development-mock"
            ? "Development mock identity · protected event APIs and the live feed are not queried."
            : "A server-verified session is required to load protected event data."}
        </div>
      )}
      {serverSession && live.connection !== "connected" && (
        <div className="tm-stale-notice" role="status">
          <WifiOff size={15} aria-hidden="true" />
          {live.connection === "reconnecting" ||
          live.connection === "connecting"
            ? "Live event delivery is reconnecting. REST history remains available; the live feed does not replay missed events."
            : live.connection === "denied"
              ? "The live feed was denied. Historical REST events remain available if authorized."
              : "Live event delivery is disconnected or unavailable. Displayed events may be stale; reconnecting does not replay missed events."}
        </div>
      )}
      {eventQuery.isError && page && (
        <div className="tm-stale-notice" role="status">
          <AlertTriangle size={15} aria-hidden="true" />
          History refresh failed. Cached REST records remain displayed with
          their last successful timestamp.
        </div>
      )}
      {organizationError && (
        <div className="tm-notice tm-error" role="alert">
          {organizationError}
        </div>
      )}

      <section className="tm-overview" aria-label="Security event overview">
        <article>
          <span>Loaded matching events</span>
          <strong>
            {eventQuery.isLoading && !page
              ? "Loading"
              : page || live.events.length
                ? validCustomRange
                  ? filteredEvents.length
                  : "Unavailable"
                : "Unavailable"}
          </strong>
          <small>
            {page?.has_more
              ? "Loaded page plus bounded live buffer; more history exists."
              : "Current REST page merged with at most 200 live events."}
          </small>
        </article>
        <article>
          <span>Error severity</span>
          <strong>
            {validCustomRange && (page || live.events.length)
              ? errorCount
              : "Unavailable"}
          </strong>
          <small>Service failure events per v1 severity rules.</small>
        </article>
        <article>
          <span>Warning severity</span>
          <strong>
            {validCustomRange && (page || live.events.length)
              ? warningCount
              : "Unavailable"}
          </strong>
          <small>
            Blocked, denied and approval-requested kinds per v1 event rules.
          </small>
        </article>
        <article>
          <span>Live buffered</span>
          <strong>{serverSession ? liveCount : "Unavailable"}</strong>
          <small>Recent notifications retained in memory, maximum 200.</small>
        </article>
      </section>

      <section className="tm-filters" aria-label="Event filters">
        <div className="tm-filter-grid">
          <div className="tm-filter-wide">
            <SearchField
              value={search}
              onChange={(value) => {
                setSearch(value);
                setOffset(0);
              }}
              label="Search event metadata"
              placeholder="Search kind, producer or reference IDs"
            />
          </div>
          <SelectField
            label="Organization"
            value={organizationId}
            onChange={(event) => changeOrganization(event.target.value)}
            options={organizations}
            disabled={!serverSession || organizations.length < 2}
          />
          <SelectField
            label="Time range"
            value={range}
            onChange={(event) => setPreset(event.target.value)}
            options={rangeOptions}
          />
          <SelectField
            label="Severity"
            value={severity}
            onChange={(event) => {
              setSeverity(event.target.value);
              setOffset(0);
            }}
            options={severityOptions}
          />
          <SelectField
            label="Event category"
            value={category}
            onChange={(event) => {
              setCategory(event.target.value);
              setOffset(0);
            }}
            options={categoryOptions}
          />
          <SelectField
            label="Agent subject reference"
            description={
              agentQuery.isLoading && !agentQuery.data
                ? "Loading registered agent references."
                : agentQuery.isError && !agentQuery.data
                  ? "Agent references are unavailable; this filter cannot be applied."
                  : !agents.length
                    ? "No registered agent references were returned."
                    : agentQuery.data?.data.has_more
                      ? "Matches subject_ref to one of the first 100 registered agent references; more agents exist."
                      : "Matches event subject_ref to a registered agent_ref."
            }
            value={agentRef}
            onChange={(event) => {
              setAgentRef(event.target.value);
              setOffset(0);
            }}
            options={[
              { value: "all", label: "All agent subjects" },
              ...agents.map((agent) => ({
                value: agent.agent_ref,
                label: `${agent.agent_ref.slice(0, 8)}…`,
              })),
            ]}
            disabled={!agents.length}
          />
          <div className="tm-filter-actions">
            <Button
              variant="secondary"
              leadingIcon={
                <RefreshCw size={15} className={refreshing ? "tm-spin" : ""} />
              }
              onClick={() => void refresh()}
              disabled={!serverSession || refreshing}
            >
              Refresh history
            </Button>
            <Button
              variant="secondary"
              leadingIcon={<Download size={15} />}
              onClick={() => {
                if (serverSession && search === deferredSearch)
                  downloadCsv(filteredEvents);
              }}
              disabled={
                !serverSession ||
                search !== deferredSearch ||
                !filteredEvents.length
              }
            >
              Export loaded CSV
            </Button>
          </div>
        </div>
        {range === "custom" && (
          <DateRangeSelector
            label="Custom event range (UTC)"
            from={customFrom}
            to={customTo}
            onChange={(value) => {
              setCustomFrom(value.from);
              setCustomTo(value.to);
              setOffset(0);
            }}
            error={
              !validCustomRange
                ? "Start date must be on or before end date."
                : undefined
            }
          />
        )}
        <p className="tm-filter-note">
          Search covers contract metadata and opaque references only. The agent
          filter matches event subject references to registered agent
          references; other event kinds may use their subject for a decision,
          assessment or service. Historical severity is mapped from event kind
          using the published v1 rules.
        </p>
        <p className="tm-contract-note">
          The v1 event schema does not separately classify suspicious input,
          behavioral anomalies, policy violations, document integrity failures
          or model uncertainty. Such classifications are not inferred here.
          Assessment confidence and detection-model references are unavailable
          in the event contract.
        </p>
      </section>

      <EventVisualizations
        items={filteredEvents}
        loading={eventQuery.isLoading && !page}
        unavailableDetail={
          !serverSession
            ? "No server-verified session; protected events are not queried."
            : eventQuery.isError && !page
              ? "Historical event service did not return data."
              : validCustomRange
                ? undefined
                : "Correct the custom date range."
        }
      />

      <section
        className="tm-panel tm-events-panel"
        aria-labelledby="tm-events-title"
      >
        <header>
          <div>
            <h2 id="tm-events-title">Security event stream</h2>
            <p>
              {filteredEvents.length} matching records shown · REST history and
              live notifications are deduplicated by event identifier
            </p>
          </div>
          <div className="tm-stream-state">
            <Activity size={15} aria-hidden="true" />
            <span>
              {live.connection === "connected"
                ? "Receiving best-effort notifications"
                : "History snapshot"}
            </span>
          </div>
        </header>
        {eventQuery.isLoading && !page ? (
          <div
            className="tm-table-skeleton"
            role="status"
            aria-label="Loading security events"
          />
        ) : eventQuery.isError && !page ? (
          <ErrorState
            title="Event history unavailable"
            description="The Gateway event collection could not be loaded for this organization."
            retry={() => void refresh()}
          />
        ) : !serverSession && !page ? (
          <EmptyState
            title="Protected events unavailable"
            description="Sign in with a server-verified session to view organization events."
          />
        ) : !page && !live.events.length ? (
          <EmptyState
            title="No event data available"
            description="The Gateway has not returned an event page or live notification."
          />
        ) : !validCustomRange ? (
          <EmptyState
            title="Invalid date range"
            description="Choose a start date on or before the end date."
          />
        ) : (
          <>
            <SecurityEventTable rows={visibleRows} onOpen={setSelectedEvent} />
            {filteredEvents.length > TABLE_LIMIT && (
              <Pagination
                offset={visibleOffset}
                limit={TABLE_LIMIT}
                hasMore={visibleOffset + TABLE_LIMIT < filteredEvents.length}
                onOffsetChange={setTableOffset}
                label="Loaded security events"
              />
            )}
            {page && (
              <Pagination
                offset={page.offset}
                limit={page.limit}
                hasMore={page.has_more}
                onOffsetChange={setOffset}
                label="Historical security events"
              />
            )}
          </>
        )}
        <p className="tm-provenance">
          REST source: GET /api/v1/events ·{" "}
          {page?.has_more
            ? "page is partial"
            : page
              ? "current result window returned"
              : "no REST page"}
          . Live source: authenticated read-only WebSocket; best effort, no
          replay. CSV export includes filtered metadata across the current
          loaded window.
        </p>
      </section>

      <section
        className="tm-supported-kinds"
        aria-labelledby="tm-category-coverage-title"
      >
        <h2 id="tm-category-coverage-title">Detection category coverage</h2>
        <p>
          Requested detection labels are shown against the frozen v1 event
          vocabulary. A missing kind is unavailable, not an implicit negative
          finding.
        </p>
        <ul className="tm-coverage-grid">
          {requestedCategoryCoverage.map((item) => (
            <li className="tm-coverage-item" key={item.label}>
              <div>
                <strong>{item.label}</strong>
                <code>{item.mapping}</code>
              </div>
              <StatusIndicator
                label={item.state}
                tone={
                  item.state === "Published event kind"
                    ? "success"
                    : item.state === "Partially represented"
                      ? "warning"
                      : "unknown"
                }
              />
            </li>
          ))}
        </ul>
        <p className="tm-supported-kind-note">
          Other published v1 kinds include security.assessed, security.blocked,
          authorization.allowed, approval.requested, privacy.assessed,
          privacy.blocked, risk.updated, agent.started, agent.stopped,
          service.healthy, research.started and research.finished. This feed
          describes emitted records; an assessment alone does not confirm an
          incident.
        </p>
      </section>
      {linkedEventId && serverSession && (
        <section
          className="tm-supported-kinds"
          aria-label="Linked security event"
        >
          <h2>Linked event</h2>
          {linkedQuery.isPending && (
            <p role="status">Loading authorized event metadata…</p>
          )}
          {linkedQuery.isError && (
            <ErrorState
              title="Linked event unavailable"
              description="The event could not be loaded from the authorized collection."
            />
          )}
          {!linkedQuery.isPending && !linkedQuery.isError && !linkedEvent && (
            <p>No matching event was returned for this organization.</p>
          )}
          {linkedEvent && (
            <Button
              variant="secondary"
              onClick={() => setSelectedEvent(asMonitoredEvent(linkedEvent))}
            >
              View linked event details
            </Button>
          )}
        </section>
      )}
      <EventDetailDrawer
        item={
          selectedEvent ??
          (!linkedDismissed && linkedEvent
            ? asMonitoredEvent(linkedEvent)
            : null)
        }
        onClose={() => {
          setSelectedEvent(null);
          dismissLinked(true);
        }}
      />
    </div>
  );
}
