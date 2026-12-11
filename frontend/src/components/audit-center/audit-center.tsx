"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSession } from "@/hooks/use-session";
import {
  Button,
  Card,
  DataTable,
  DateRangeSelector,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  MetricCard,
  Pagination,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { DashboardFreshness } from "@/components/dashboard/dashboard-visuals";
import { startDateToSince } from "@/components/dashboard/metrics";
import { auditMetadataApi } from "@/services/audit-metadata-api";
import type { AuditRecord } from "@/components/zero-trust/types";
import type { AuthSession } from "@/types/auth";
import {
  AuditDetail,
  auditError,
  auditTime,
  type AuditScope,
} from "./audit-detail";
import {
  availableCategories,
  categories,
  eventIndex,
  matchesAudit,
  PAGE_SIZE,
  RELATED_LIMIT,
  sameId,
} from "./audit-model";
import "./audit-center.css";

const defaults = {
  from: "",
  to: "",
  search: "",
  correlation: "",
  category: "all",
  decision: "all",
};

function AuditBoundaries() {
  return (
    <div className="audit-grid">
      <Card
        title="Audit integrity verification"
        action={
          <StatusIndicator
            label="Unverified · report unavailable"
            tone="unknown"
          />
        }
      >
        <p role="status">
          The Gateway does not publish Devin’s chain verification report. Audit
          references do not provide verification status, inspected sequence, or
          a failure reason.
        </p>
        <p>
          Hash-chain verification provides tamper evidence for the records
          checked. Its guarantees depend on the integrity of the chain, keys,
          and storage controls.
        </p>
      </Card>
      <Card
        title="Retention and authorized export"
        action={<StatusIndicator label="Unavailable" tone="unknown" />}
      >
        <p>
          No authorized audit export or deployed retention policy endpoint is
          published. Devin’s reference implementation defaults to 365 days. The
          active retention period for this organization is unknown.
        </p>
      </Card>
    </div>
  );
}

function CategoryCoverage() {
  return (
    <details className="audit-coverage">
      <summary>Audit categories and filter coverage</summary>
      <p>
        Category and decision filters use linked Gateway event kinds. The audit
        collection does not expose actor, action, or resource fields, so those
        filters are unavailable.
      </p>
      <ul className="audit-grid">
        {categories.map((row) => (
          <li key={row.id}>
            <strong>{row.label}</strong>
            <span>{row.detail}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function AuditWorkspace({ session }: { session: AuthSession }) {
  const { selectOrganization } = useSession();
  const [filters, setFilters] = useState(defaults);
  const [offset, setOffset] = useState(0);
  const [switching, setSwitching] = useState(false);
  const [orgError, setOrgError] = useState(false);
  const scope: AuditScope = [
    "gateway",
    "audit-center",
    session.activeOrganizationId,
    session.sessionId,
  ];
  const valid = !filters.from || !filters.to || filters.from <= filters.to;
  const since = startDateToSince(filters.from);
  const auditQuery = useQuery({
    queryKey: [...scope, "references", since, offset],
    queryFn: ({ signal }) =>
      auditMetadataApi.audit.list(
        { offset, limit: PAGE_SIZE, sort: "-created_at", since },
        signal,
      ),
    enabled: valid && !switching,
  });
  const page =
    valid &&
    !switching &&
    !auditQuery.isError &&
    auditQuery.data?.source === "live"
      ? auditQuery.data.data
      : undefined;
  const eventsQuery = useQuery({
    queryKey: [...scope, "recent-events"],
    queryFn: ({ signal }) =>
      auditMetadataApi.events.list(
        { limit: RELATED_LIMIT, sort: "-created_at" },
        signal,
      ),
    enabled: Boolean(page?.items.length),
  });
  const sample =
    !eventsQuery.isError && eventsQuery.data?.source === "live"
      ? eventsQuery.data.data
      : undefined;
  const scopeMatches =
    sample?.items.every((event) => sameId(event.organization_id, scope[2])) ??
    true;
  const events = scopeMatches ? (sample?.items ?? []) : [];
  const byEvent = eventIndex(events);
  const relatedStatus = !scopeMatches
    ? "The event page was excluded due to a scope mismatch."
    : eventsQuery.isError
      ? "The related Gateway event page is unavailable."
      : eventsQuery.isFetching
        ? "Loading the related Gateway event page."
        : sample
          ? `${events.length} recent Gateway events searched.${sample.has_more ? " More events exist." : ""}${eventsQuery.isStale ? " The page is cached." : ""}`
          : "No verified Gateway event page is loaded.";
  const correlation = filters.correlation.trim().toLowerCase();
  const rows =
    page?.items.filter((row) =>
      matchesAudit(row, byEvent.get(row.event_id.toLowerCase()), {
        search: filters.search.trim().toLowerCase(),
        correlation,
        category: filters.category,
        decision: filters.decision,
        until: filters.to,
      }),
    ) ?? [];
  const linkedCount =
    page?.items.filter((row) => byEvent.has(row.event_id.toLowerCase()))
      .length ?? 0;
  const needsEvent = Boolean(
    correlation || filters.category !== "all" || filters.decision !== "all",
  );

  function update(patch: Partial<typeof defaults>) {
    setFilters((current) => ({ ...current, ...patch }));
    setOffset(0);
  }

  async function changeOrganization(id: string) {
    if (switching || sameId(id, session.activeOrganizationId)) return;
    setSwitching(true);
    setOrgError(false);
    try {
      await selectOrganization(id);
    } catch {
      setOrgError(true);
    } finally {
      setSwitching(false);
    }
  }

  const columns: DataColumn<AuditRecord>[] = [
    {
      key: "created_at",
      header: "Recorded (UTC)",
      render: (row) => auditTime(row.created_at),
    },
    {
      key: "audit_ref",
      header: "Audit reference",
      render: (row) => <code>{row.audit_ref}</code>,
    },
    {
      key: "event_id",
      header: "Linked event ID",
      render: (row) => <code>{row.event_id}</code>,
    },
    {
      key: "kind",
      header: "Linked event kind",
      render: (row) =>
        byEvent.get(row.event_id.toLowerCase())?.kind ??
        "Unavailable in loaded feed",
    },
    {
      key: "correlation",
      header: "Correlation ID",
      render: (row) => {
        const id = byEvent.get(row.event_id.toLowerCase())?.correlation_id;
        return id ? <code>{id}</code> : "Unavailable in loaded feed";
      },
    },
    {
      key: "details",
      header: "Details",
      render: (row) => (
        <AuditDetail
          record={row}
          scope={scope}
          sampledEvents={events}
          sampledStatus={relatedStatus}
        />
      ),
    },
  ];

  return (
    <div className="audit-stack">
      <section className="audit-grid" aria-label="Audit overview">
        <MetricCard
          label="Audit references"
          value={page?.items.length ?? "Unavailable"}
          detail="Current page before local filters"
        />
        <MetricCard
          label="Matched event metadata"
          value={page && sample && scopeMatches ? linkedCount : "Unavailable"}
          detail="Exact event ID matches in the loaded feed"
        />
        <MetricCard
          label="Chain verification"
          value="Unavailable"
          detail="No authorized integrity report published"
        />
      </section>
      <Card
        title="Audit event inventory"
        action={
          <Button
            variant="secondary"
            size="sm"
            disabled={
              !valid ||
              switching ||
              auditQuery.isFetching ||
              eventsQuery.isFetching
            }
            onClick={() => {
              void auditQuery.refetch();
              if (page?.items.length) void eventsQuery.refetch();
            }}
          >
            Refresh audit data
          </Button>
        }
      >
        <div className="audit-controls">
          <SelectField
            label="Organization"
            value={session.activeOrganizationId}
            disabled={switching || session.organizations.length < 2}
            onChange={(event) => void changeOrganization(event.target.value)}
            options={session.organizations.map((org) => ({
              value: org.organizationId,
              label: org.displayName,
            }))}
          />
          <Input
            type="search"
            label="Search audit or event references"
            value={filters.search}
            onChange={(event) => update({ search: event.target.value })}
          />
          <Input
            type="search"
            label="Correlation ID"
            value={filters.correlation}
            onChange={(event) => update({ correlation: event.target.value })}
          />
          <SelectField
            label="Linked event category"
            value={filters.category}
            onChange={(event) => update({ category: event.target.value })}
            options={[
              { value: "all", label: "All categories" },
              ...availableCategories.map((row) => ({
                value: row.id,
                label: row.label,
              })),
            ]}
          />
          <SelectField
            label="Linked authorization outcome"
            value={filters.decision}
            onChange={(event) => update({ decision: event.target.value })}
            options={[
              { value: "all", label: "All outcomes" },
              { value: "allowed", label: "Allowed event" },
              { value: "denied", label: "Denied event" },
            ]}
          />
        </div>
        <DateRangeSelector
          label="Audit reference date range (UTC)"
          from={filters.from}
          to={filters.to}
          onChange={update}
        />
        <div className="audit-actions">
          <Button variant="ghost" size="sm" onClick={() => update(defaults)}>
            Clear filters
          </Button>
        </div>
        <p>
          The date start is sent to the Gateway. The date end and reference
          search apply to each loaded audit page. Correlation, category, and
          outcome filters use only linked events from the sampled feed.
        </p>
        <p role="status">{relatedStatus}</p>
        {orgError && (
          <p role="alert">
            The server did not confirm the organization change.
          </p>
        )}
        {switching && (
          <p role="status">
            Waiting for the server to confirm organization scope.
          </p>
        )}
        {valid && !switching && auditQuery.isPending && <LoadingSkeleton />}
        {valid && !switching && auditQuery.isError && (
          <ErrorState
            title="Audit references unavailable"
            description={auditError(auditQuery.error)}
          />
        )}
        {auditQuery.data?.source === "development-mock" && (
          <p>
            Mock audit references are excluded from the organization inventory.
          </p>
        )}
        {page && (
          <>
            <DashboardFreshness
              updatedAt={auditQuery.dataUpdatedAt}
              refreshing={auditQuery.isFetching}
              stale={auditQuery.isStale}
              source="live"
            />
            {needsEvent && (!sample || !scopeMatches) ? (
              <EmptyState
                title="Linked event filter unavailable"
                description="Load current event metadata or clear the event filters to inspect the audit references."
              />
            ) : rows.length ? (
              <DataTable
                caption="Audit reference records on the current page"
                columns={columns}
                rows={rows}
                getRowId={(row) => row.id}
              />
            ) : (
              <EmptyState
                title="No matching references on this page"
                description="Search is limited to the loaded page and event sample. Other pages may contain matches."
              />
            )}
            <Pagination
              offset={page.offset}
              limit={page.limit}
              hasMore={page.has_more && page.offset + page.limit <= 100_000}
              onOffsetChange={setOffset}
              label="Audit references"
            />
          </>
        )}
      </Card>
      <CategoryCoverage />
    </div>
  );
}

export function AuditCenter() {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="audit-stack">
      <header>
        <h1>Audit Center</h1>
        <p>
          Inspect organization audit references, follow related event metadata,
          and review chain verification coverage.
        </p>
      </header>
      {session ? (
        <AuditWorkspace
          key={`${session.sessionId}:${session.activeOrganizationId}`}
          session={session}
        />
      ) : (
        <Card title="Organization audit inventory">
          <p>
            A verified server session is required to read the audit collection.
          </p>
        </Card>
      )}
      <AuditBoundaries />
    </div>
  );
}
