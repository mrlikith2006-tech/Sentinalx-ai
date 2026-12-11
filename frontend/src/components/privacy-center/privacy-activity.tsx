import { useState } from "react";
import {
  DashboardFreshness,
  TrendChart,
} from "@/components/dashboard/dashboard-visuals";
import {
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  MetricCard,
  Pagination,
  type DataColumn,
} from "@/components/ui";
import {
  useEvents,
  useRiskAssessments,
  useQueryFreshness,
} from "@/hooks/use-gateway-queries";
import { ApiError } from "@/lib/api/api-error";
import type { DashboardEvent } from "@/components/dashboard/metrics";

const EVENT_PAGE_SIZE = 25;
const columns: DataColumn<DashboardEvent>[] = [
  {
    key: "kind",
    header: "Event",
    render: (row) =>
      row.kind === "privacy.blocked"
        ? "Privacy block recorded"
        : "Privacy assessment recorded",
  },
  {
    key: "when",
    header: "Occurred (UTC)",
    render: (row) =>
      row.occurred_at ? (
        <time dateTime={row.occurred_at}>{row.occurred_at}</time>
      ) : (
        "Unavailable"
      ),
  },
  { key: "producer", header: "Producer", render: (row) => row.producer },
  {
    key: "correlation",
    header: "Correlation reference",
    render: (row) => <code>{row.correlation_id}</code>,
  },
];

const errorText = (error: unknown) =>
  error instanceof ApiError
    ? error.userMessage
    : "The Gateway data could not be loaded.";

export function PrivacyEvents() {
  const [offset, setOffset] = useState(0);
  const query = useEvents({
    offset,
    limit: EVENT_PAGE_SIZE,
    sort: "-created_at",
  });
  const freshness = useQueryFreshness(query);
  const page = query.data?.data;
  const rows =
    page?.items.filter(
      (row) =>
        row.kind === "privacy.assessed" || row.kind === "privacy.blocked",
    ) ?? [];
  const blocked = rows.filter((row) => row.kind === "privacy.blocked").length;
  return (
    <Card
      title="Privacy event history"
      description="Counts and records on the current page of the generic Gateway event feed."
      action={
        <Button
          variant="secondary"
          size="sm"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          Refresh events
        </Button>
      }
    >
      {query.isPending && (
        <div role="status">
          <span className="sr-only">Loading privacy events</span>
          <LoadingSkeleton />
        </div>
      )}
      {query.isError && (
        <ErrorState
          title={page ? "Event refresh failed" : "Privacy events unavailable"}
          description={errorText(query.error)}
        />
      )}
      {page && (
        <>
          <DashboardFreshness
            updatedAt={query.dataUpdatedAt}
            refreshing={query.isFetching}
            stale={query.isStale || query.isError}
            source={freshness.source}
          />
          {freshness.source === "development-mock" && (
            <p>
              Mock event response. These records represent no organizational
              finding.
            </p>
          )}
          <div className="privacy-grid">
            <MetricCard
              label="Privacy assessment events"
              value={rows.length - blocked}
              detail="Current Gateway page only"
            />
            <MetricCard
              label="Privacy block events"
              value={blocked}
              detail="Current Gateway page only"
            />
          </div>
          {rows.length ? (
            <DataTable
              caption="Privacy events on the current Gateway page"
              columns={columns}
              rows={rows}
              getRowId={(row) =>
                row.event_id ??
                `${row.correlation_id}:${row.subject_ref}:${row.kind}:${row.occurred_at ?? ""}`
              }
            />
          ) : (
            <EmptyState
              title="No privacy events on this page"
              description="Other Gateway event pages may contain privacy records."
            />
          )}
          <Pagination
            label="Gateway event page"
            offset={page.offset}
            limit={page.limit}
            hasMore={page.has_more}
            onOffsetChange={setOffset}
          />
        </>
      )}
    </Card>
  );
}

export function PrivacyRiskTrend() {
  const query = useRiskAssessments({ limit: 50, sort: "-created_at" });
  const freshness = useQueryFreshness(query);
  const page = query.data?.data;
  const days = new Map<string, { total: number; count: number }>();
  for (const row of page?.items ?? []) {
    const signal = row.signals.privacy;
    if (
      !signal?.available ||
      signal.value == null ||
      !signal.observed_at ||
      !row.explanation.factors.some(
        (factor) => factor.factor === "privacy" && factor.status === "used",
      )
    )
      continue;
    const normalized =
      signal.scale === "percent" ? signal.value / 100 : signal.value;
    const observedTime = Date.parse(signal.observed_at);
    if (normalized < 0 || normalized > 1 || !Number.isFinite(observedTime))
      continue;
    const day = new Date(observedTime).toISOString().slice(0, 10);
    const previous = days.get(day) ?? { total: 0, count: 0 };
    days.set(day, {
      total: previous.total + normalized,
      count: previous.count + 1,
    });
  }
  const points = [...days]
    .sort(([first], [second]) => first.localeCompare(second))
    .map(([label, day]) => ({
      label,
      value: Number(((100 * day.total) / day.count).toFixed(2)),
    }));

  return (
    <Card
      title="Reported privacy risk trend"
      description="Mean privacy signal by observation day (UTC), as a percentage of the signal scale."
    >
      {query.isError && (
        <ErrorState
          title={
            page
              ? "Risk signal refresh failed"
              : "Privacy risk observations unavailable"
          }
          description={errorText(query.error)}
        />
      )}
      {page && (
        <DashboardFreshness
          updatedAt={query.dataUpdatedAt}
          refreshing={query.isFetching}
          stale={query.isStale || query.isError}
          source={freshness.source}
        />
      )}
      {page || query.isPending ? (
        <TrendChart
          title="Mean privacy risk observation percent by UTC day"
          points={points}
          recordCount={points.length}
          loading={query.isPending}
          emptyLabel="No usable privacy signals on the loaded page"
          scopeNote={`${freshness.source === "development-mock" ? "Mock response. " : ""}Uses privacy observations included in aggregation on up to 50 recent risk records. The estimate is advisory. Days without usable signals are omitted.`}
        />
      ) : null}
    </Card>
  );
}
