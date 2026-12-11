"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowUpRight,
  Database,
  RefreshCw,
  Shield,
  Users,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import {
  useAgents,
  useApprovals,
  useDashboard,
  useEvents,
  useExperiments,
  useGatewayReadiness,
  useModels,
  useRiskAssessments,
  useSecurityAssessments,
} from "@/hooks/use-gateway-queries";
import { useLiveConnection } from "@/hooks/use-live-events";
import { useAppStore } from "@/store/app-store";
import {
  DateRangeSelector,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  SelectField,
  Button,
  type DataColumn,
} from "@/components/ui";
import {
  DashboardFreshness,
  DashboardMetric,
  DashboardSection,
  DataUnavailable,
  DistributionChart,
  TrendChart,
} from "@/components/dashboard/dashboard-visuals";
import {
  assessmentsByRiskCategory,
  countByDay,
  countedKinds,
  isValidDateRange,
  isWithinDateRange,
  pageCount,
  startDateToSince,
  type DashboardEvent,
  type ExperimentRecord,
} from "@/components/dashboard/metrics";
import { gatewayQueryKeys } from "@/lib/api/query-keys";
import { InfrastructureHealth } from "@/components/observability/infrastructure-health";

const PAGE_LIMIT = 100;
const eventColumns: readonly DataColumn<DashboardEvent>[] = [
  { key: "occurred_at", header: "Occurred" },
  { key: "kind", header: "Event" },
  { key: "producer", header: "Source" },
  {
    key: "subject_ref",
    header: "Subject",
    render: (item) =>
      item.subject_ref ? `${item.subject_ref.slice(0, 8)}…` : "Not provided",
  },
];
const experimentColumns: readonly DataColumn<ExperimentRecord>[] = [
  { key: "created_at", header: "Created" },
  {
    key: "experiment_ref",
    header: "Experiment",
    render: (item) => `${item.experiment_ref.slice(0, 8)}…`,
  },
  {
    key: "dataset_ref",
    header: "Dataset",
    render: (item) => `${item.dataset_ref.slice(0, 8)}…`,
  },
  { key: "status", header: "Status", render: () => "Not provided by contract" },
];

function countLabel(
  page: { items: unknown[]; has_more: boolean } | undefined,
  matchingCount?: number,
) {
  if (!page) return undefined;
  return pageCount({ ...page, offset: 0, limit: PAGE_LIMIT }, matchingCount);
}

export function SecurityDashboard() {
  const preferencesReady = useAppStore((store) => store.preferencesReady);
  return preferencesReady ? (
    <SecurityDashboardContent />
  ) : (
    <div role="status">
      <span className="sr-only">Loading dashboard preferences</span>
      <LoadingSkeleton />
    </div>
  );
}

function SecurityDashboardContent() {
  const { state, selectOrganization } = useSession();
  const queryClient = useQueryClient();
  const updateFilters = useAppStore((store) => store.updateDashboardFilters);
  const filters = useAppStore((store) => store.dashboardFilters);
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const activeOrganizationId = state.session?.activeOrganizationId ?? "";
  const since = startDateToSince(filters.startDate);
  const rangeValid = isValidDateRange({
    startDate: filters.startDate,
    endDate: filters.endDate,
  });
  const listParams = useMemo(
    () => ({ limit: PAGE_LIMIT, ...(since ? { since } : {}) }),
    [since],
  );

  const dashboardQuery = useDashboard();
  const agentsQuery = useAgents({ limit: PAGE_LIMIT });
  const assessmentsQuery = useSecurityAssessments(listParams);
  const risksQuery = useRiskAssessments(listParams);
  const eventsQuery = useEvents(listParams);
  const approvalsQuery = useApprovals(listParams);
  const modelsQuery = useModels({ limit: PAGE_LIMIT });
  const experimentsQuery = useExperiments(listParams);
  const readinessQuery = useGatewayReadiness();
  const liveEvents = useLiveConnection();
  const [organizationError, setOrganizationError] = useState("");
  const [lastManualRefresh, setLastManualRefresh] = useState<number | null>(
    null,
  );

  useEffect(() => {
    if (!serverSession || filters.refreshIntervalMs === 0) return;
    const timer = window.setInterval(() => {
      void queryClient.invalidateQueries({ queryKey: gatewayQueryKeys.all });
    }, filters.refreshIntervalMs);
    return () => window.clearInterval(timer);
  }, [filters.refreshIntervalMs, queryClient, serverSession]);

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: gatewayQueryKeys.all });
    setLastManualRefresh(Date.now());
  }, [queryClient]);

  const changeOrganization = (organizationId: string) => {
    setOrganizationError("");
    void selectOrganization(organizationId).catch(() =>
      setOrganizationError(
        "The server did not confirm this organization change. Data scope was not changed.",
      ),
    );
  };

  const agentsPage = agentsQuery.data?.data;
  const assessmentPage = assessmentsQuery.data?.data;
  const riskPage = risksQuery.data?.data;
  const eventPage = eventsQuery.data?.data;
  const approvalPage = approvalsQuery.data?.data;
  const modelPage = modelsQuery.data?.data;
  const experimentPage = experimentsQuery.data?.data;
  const visibleAssessments = useMemo(
    () =>
      (assessmentPage?.items ?? []).filter((item) =>
        isWithinDateRange(item.created_at, filters),
      ),
    [assessmentPage, filters],
  );
  const dateFilteredRisks = useMemo(
    () =>
      (riskPage?.items ?? []).filter((item) =>
        isWithinDateRange(item.assessed_at, filters),
      ),
    [filters, riskPage],
  );
  const visibleRisks = useMemo(
    () =>
      filters.riskSeverity === "all"
        ? dateFilteredRisks
        : dateFilteredRisks.filter(
            (item) => item.explanation.category === filters.riskSeverity,
          ),
    [dateFilteredRisks, filters.riskSeverity],
  );
  const visibleEvents = useMemo(
    () =>
      (eventPage?.items ?? []).filter((item) =>
        isWithinDateRange(item.occurred_at, filters),
      ),
    [eventPage, filters],
  );
  const visibleExperiments = useMemo(
    () =>
      (experimentPage?.items ?? []).filter((item) =>
        isWithinDateRange(item.created_at, filters),
      ),
    [experimentPage, filters],
  );
  const visibleApprovals = useMemo(
    () =>
      (approvalPage?.items ?? []).filter((item) =>
        isWithinDateRange(item.created_at, filters),
      ),
    [approvalPage, filters],
  );
  const authorizedEvents = useMemo(
    () =>
      visibleEvents.filter(
        (item) =>
          item.kind === "authorization.allowed" ||
          item.kind === "authorization.denied",
      ),
    [visibleEvents],
  );
  const privacyEvents = useMemo(
    () =>
      visibleEvents.filter(
        (item) =>
          item.kind === "privacy.assessed" || item.kind === "privacy.blocked",
      ),
    [visibleEvents],
  );
  const ragEvents = useMemo(
    () => visibleEvents.filter((item) => item.producer === "rag"),
    [visibleEvents],
  );
  const recentEvents = visibleEvents.slice(0, 8);
  const recentExperiments = visibleExperiments.slice(0, 5);
  const riskDistributions = useMemo(
    () => assessmentsByRiskCategory(visibleRisks),
    [visibleRisks],
  );
  const assessmentTrend = useMemo(
    () => countByDay(visibleAssessments, (item) => item.created_at, filters),
    [filters, visibleAssessments],
  );
  const agentEvents = useMemo(
    () =>
      visibleEvents.filter(
        (item) =>
          item.kind === "agent.started" || item.kind === "agent.stopped",
      ),
    [visibleEvents],
  );
  const agentTrend = useMemo(
    () => countByDay(agentEvents, (item) => item.occurred_at, filters),
    [agentEvents, filters],
  );
  const privacyTrend = useMemo(
    () => countByDay(privacyEvents, (item) => item.occurred_at, filters),
    [filters, privacyEvents],
  );
  const authDistribution = [
    {
      label: "Allowed",
      value: countedKinds(authorizedEvents, ["authorization.allowed"]),
      tone: "success" as const,
    },
    {
      label: "Denied",
      value: countedKinds(authorizedEvents, ["authorization.denied"]),
      tone: "critical" as const,
    },
  ];

  const queries = [
    dashboardQuery,
    agentsQuery,
    assessmentsQuery,
    risksQuery,
    eventsQuery,
    approvalsQuery,
    modelsQuery,
    experimentsQuery,
    readinessQuery,
  ];
  const anyRefreshing = queries.some((query) => query.isFetching);
  const anyStale = queries.some((query) => query.data && query.isStale);
  const latestUpdatedAt = Math.max(
    0,
    ...queries.map((query) => query.dataUpdatedAt),
  );
  const source =
    queries.find((query) => query.data?.source)?.data?.source ?? "unknown";
  const totalAgents = countLabel(agentsPage);
  const assessmentCount = countLabel(assessmentPage, visibleAssessments.length);
  const highRiskCount = countLabel(
    riskPage,
    dateFilteredRisks.filter((risk) =>
      ["HIGH", "CRITICAL"].includes(risk.explanation.category),
    ).length,
  );
  const hasMockSession = state.session?.source === "development-mock";
  const orgOptions = (state.session?.organizations ?? []).map(
    (organization) => ({
      value: organization.organizationId,
      label: organization.displayName,
    }),
  );

  const serverScopeDetail = serverSession
    ? "Organization scope is confirmed by the server session."
    : hasMockSession
      ? "Mock identity cannot request protected dashboard data."
      : "Waiting for a verified server session.";
  const partial = (page: { has_more: boolean } | undefined) =>
    Boolean(page?.has_more);
  const selectedSeverity =
    filters.riskSeverity === "all" ? "All categories" : filters.riskSeverity;
  const queryErrorText =
    "The API request failed or this identity lacks access to this endpoint.";
  const scopeMismatch = Boolean(
    dashboardQuery.data?.data.organization_id &&
    dashboardQuery.data.data.organization_id !== activeOrganizationId,
  );

  if (scopeMismatch) {
    return (
      <div className="security-dashboard" id="dashboard-main">
        <header className="dash-header">
          <div className="dash-heading">
            <p className="dash-eyebrow">
              <Shield size={14} aria-hidden="true" /> SECURITY OPERATIONS /
              OVERVIEW
            </p>
            <h1>Security dashboard</h1>
          </div>
        </header>
        <div className="dash-preview-notice dash-notice-error" role="alert">
          The dashboard response organization does not match the active server
          session. No organization-derived metrics are displayed. Refresh after
          confirming the organization context.
        </div>
        <Button variant="secondary" onClick={() => void refresh()}>
          Refresh dashboard scope
        </Button>
      </div>
    );
  }

  return (
    <div className="security-dashboard" id="dashboard-main">
      <header className="dash-header">
        <div className="dash-heading">
          <p className="dash-eyebrow">
            <Shield size={14} aria-hidden="true" /> SECURITY OPERATIONS /
            OVERVIEW
          </p>
          <h1>Security dashboard</h1>
          <p className="dash-lead">
            Evidence-led visibility across registered agents, security signals
            and service readiness.
          </p>
        </div>
        <DashboardFreshness
          updatedAt={latestUpdatedAt}
          refreshing={anyRefreshing}
          stale={anyStale}
          source={source}
        />
      </header>

      {!serverSession && (
        <div className="dash-preview-notice" role="status">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>
            {hasMockSession
              ? "Development mock identity · protected dashboard APIs are not queried."
              : "Dashboard metrics are available only with a server-verified session."}
          </span>
        </div>
      )}
      {organizationError && (
        <div className="dash-preview-notice dash-notice-error" role="alert">
          {organizationError}
        </div>
      )}

      <section className="dash-filter-bar" aria-label="Dashboard filters">
        <div className="dash-filter-intro">
          <strong>Scope</strong>
          <span>{serverScopeDetail}</span>
        </div>
        <div className="dash-filter-controls">
          <div className="dash-filter-org">
            <SelectField
              label="Organization"
              value={activeOrganizationId}
              onChange={(event) => changeOrganization(event.target.value)}
              options={orgOptions}
              disabled={!serverSession || orgOptions.length < 2}
            />
          </div>
          <DateRangeSelector
            label="Date range (UTC)"
            error={
              !rangeValid
                ? "Choose a valid date range. The start date must be on or before the end date."
                : undefined
            }
            from={filters.startDate}
            to={filters.endDate}
            onChange={(range) =>
              updateFilters({ startDate: range.from, endDate: range.to })
            }
          />
          <div className="dash-filter-small">
            <SelectField
              label="Severity"
              value={filters.riskSeverity}
              onChange={(event) =>
                updateFilters({
                  riskSeverity: event.target
                    .value as typeof filters.riskSeverity,
                })
              }
              options={[
                { value: "all", label: "All risk categories" },
                { value: "CRITICAL", label: "Critical" },
                { value: "HIGH", label: "High" },
                { value: "MEDIUM", label: "Medium" },
                { value: "LOW", label: "Low" },
                { value: "UNKNOWN", label: "Unknown" },
              ]}
              disabled={!serverSession}
            />
          </div>
          <div className="dash-filter-small">
            <SelectField
              label="Auto refresh"
              value={String(filters.refreshIntervalMs)}
              onChange={(event) =>
                updateFilters({
                  refreshIntervalMs: Number(
                    event.target.value,
                  ) as typeof filters.refreshIntervalMs,
                })
              }
              options={[
                { value: "0", label: "Off" },
                { value: "30000", label: "30 seconds" },
                { value: "60000", label: "1 minute" },
                { value: "300000", label: "5 minutes" },
              ]}
              disabled={!serverSession}
            />
          </div>
          <Button
            variant="secondary"
            leadingIcon={
              <RefreshCw
                size={15}
                className={anyRefreshing ? "dash-refreshing" : ""}
              />
            }
            onClick={() => void refresh()}
            disabled={!serverSession || anyRefreshing}
          >
            Refresh
          </Button>
        </div>
        <p className="dash-filter-note">
          Date start uses the API’s `since` filter; end date is applied to
          records on the loaded page. Severity filters risk category only
          because REST event records do not expose severity.
        </p>
      </section>

      {lastManualRefresh && (
        <p className="dash-inline-status" role="status">
          Refresh requested at{" "}
          {new Date(lastManualRefresh).toLocaleTimeString()}.
        </p>
      )}
      {serverSession && liveEvents.staleDataMayRemain && (
        <p className="dash-inline-status" role="status">
          Live event feed {liveEvents.connection}. The dashboard is showing REST
          data, which may be stale.
        </p>
      )}

      <section
        className="dash-kpi-grid"
        aria-label="Security operations metrics"
      >
        <DashboardMetric
          title="Registered AI agents"
          value={totalAgents?.value}
          detail={
            totalAgents?.detail ??
            (agentsQuery.isError
              ? queryErrorText
              : serverSession
                ? "No successful agent response yet."
                : serverScopeDetail)
          }
          loading={agentsQuery.isLoading}
          error={agentsQuery.isError}
          tone="info"
          source={
            agentsQuery.data?.source === "development-mock"
              ? "Development mock"
              : undefined
          }
        />
        <DashboardMetric
          title="Active AI agents"
          detail="Unavailable: the Agent metadata schema does not include lifecycle status."
          tone="unknown"
        />
        <DashboardMetric
          title="Suspended AI agents"
          detail="Unavailable: the Agent metadata schema does not include lifecycle status."
          tone="unknown"
        />
        <DashboardMetric
          title="Security assessment records"
          value={rangeValid ? assessmentCount?.value : undefined}
          detail={
            !rangeValid
              ? "Correct the date range to view filtered records."
              : (assessmentCount?.detail ??
                (assessmentsQuery.isError
                  ? queryErrorText
                  : "No successful assessment response yet."))
          }
          loading={assessmentsQuery.isLoading}
          error={assessmentsQuery.isError || !rangeValid}
          tone="info"
        />
        <DashboardMetric
          title="High-risk assessments"
          value={rangeValid ? highRiskCount?.value : undefined}
          detail={
            !rangeValid
              ? "Correct the date range to view filtered assessments."
              : riskPage
                ? `HIGH and CRITICAL categories; independent of the ${selectedSeverity} chart filter. ${partial(riskPage) ? "Loaded page only, count is a lower bound" : "Complete within selected result window"}.`
                : risksQuery.isError
                  ? queryErrorText
                  : "No successful risk assessment response yet."
          }
          loading={risksQuery.isLoading}
          error={(risksQuery.isError && !riskPage) || !rangeValid}
          tone="critical"
        />
        <DashboardMetric
          title="Authorization decisions"
          value={
            !rangeValid
              ? undefined
              : eventPage
                ? `Allowed ${partial(eventPage) ? "≥" : ""}${countedKinds(authorizedEvents, ["authorization.allowed"])} · Denied ${partial(eventPage) ? "≥" : ""}${countedKinds(authorizedEvents, ["authorization.denied"])}`
                : undefined
          }
          detail={
            !rangeValid
              ? "Correct the date range to view filtered decisions."
              : eventPage
                ? `Observed from event records${partial(eventPage) ? "; both counts are lower bounds because more records remain" : ""}. Approval-required outcomes are not represented in the event enum.`
                : eventsQuery.isError
                  ? queryErrorText
                  : "No successful event response yet."
          }
          loading={eventsQuery.isLoading}
          error={eventsQuery.isError || !rangeValid}
          tone="warning"
        />
        <DashboardMetric
          title="Pending human approvals"
          detail="Unavailable: approval records expose no decision or pending-state field."
          tone="unknown"
        />
        <DashboardMetric
          title="Privacy assessment events"
          value={
            !rangeValid
              ? undefined
              : eventPage
                ? `Assessed ${partial(eventPage) ? "≥" : ""}${countedKinds(privacyEvents, ["privacy.assessed"])} · Blocked ${partial(eventPage) ? "≥" : ""}${countedKinds(privacyEvents, ["privacy.blocked"])}`
                : undefined
          }
          detail={
            !rangeValid
              ? "Correct the date range to view filtered privacy events."
              : eventPage
                ? `Counts in loaded event records${partial(eventPage) ? "; both are lower bounds because more records remain" : ""}.`
                : eventsQuery.isError
                  ? queryErrorText
                  : "No successful event response yet."
          }
          loading={eventsQuery.isLoading}
          error={eventsQuery.isError || !rangeValid}
          tone="info"
        />
        <DashboardMetric
          title="Knowledge security events"
          value={
            !rangeValid
              ? undefined
              : eventPage
                ? partial(eventPage)
                  ? `≥${ragEvents.length}`
                  : String(ragEvents.length)
                : undefined
          }
          detail={
            !rangeValid
              ? "Correct the date range to view filtered RAG events."
              : eventPage
                ? `Events produced by RAG in the loaded event page${partial(eventPage) ? "; partial count" : ""}. No RAG assessment history endpoint is published.`
                : eventsQuery.isError
                  ? queryErrorText
                  : "No successful event response yet."
          }
          loading={eventsQuery.isLoading}
          error={eventsQuery.isError || !rangeValid}
          tone="info"
        />
        <DashboardMetric
          title="Active simulations"
          detail="Unavailable: no simulation list or lifecycle-status endpoint is published."
          tone="unknown"
        />
      </section>

      <div className="dash-lower-grid">
        <DashboardSection
          title="Security assessment trends"
          subtitle="Assessment record creation dates · counts in the loaded page"
        >
          <TrendChart
            title="Security assessment records by day"
            points={assessmentTrend}
            emptyLabel="No assessments in this window"
            scopeNote={`Source: GET /security/assessments · ${partial(assessmentPage) ? "first 100 records only; more pages exist" : "complete within selected server result window"}.`}
            recordCount={visibleAssessments.length}
            loading={assessmentsQuery.isLoading}
            error={assessmentsQuery.isError && !assessmentPage}
            unavailableDetail={
              !rangeValid
                ? "Correct the date range to view the trend."
                : !assessmentPage && !serverSession
                  ? serverScopeDetail
                  : !assessmentPage && !assessmentsQuery.isLoading
                    ? "No successful assessment response is available."
                    : undefined
            }
          />
        </DashboardSection>
        <DashboardSection
          title="Risk severity distribution"
          subtitle="Published risk category from assessment explanation"
        >
          <DistributionChart
            items={
              riskPage && rangeValid
                ? filters.riskSeverity === "all"
                  ? riskDistributions
                  : riskDistributions.filter(
                      (item) =>
                        item.label.toUpperCase() === filters.riskSeverity,
                    )
                : []
            }
            scopeNote={`Source: GET /risk/assessments · ${partial(riskPage) ? "loaded page is partial" : "complete within selected result window"}.`}
            loading={risksQuery.isLoading}
            error={risksQuery.isError && !riskPage}
            unavailableDetail={
              !rangeValid
                ? "Correct the date range to view the distribution."
                : !riskPage && !serverSession
                  ? serverScopeDetail
                  : !riskPage && !risksQuery.isLoading && !risksQuery.isError
                    ? "No successful risk response is available."
                    : undefined
            }
          />
        </DashboardSection>
        <DashboardSection
          title="Authorization decision distribution"
          subtitle="Allowed and denied decision events"
        >
          <DistributionChart
            items={eventPage && rangeValid ? authDistribution : []}
            scopeNote={`Source: GET /events · ${partial(eventPage) ? "counts are for the first 100 returned events" : "complete within selected server result window"}. Approval-required is not included in the published event kinds.`}
            loading={eventsQuery.isLoading}
            error={eventsQuery.isError && !eventPage}
            unavailableDetail={
              !rangeValid
                ? "Correct the date range to view the distribution."
                : !eventPage && !serverSession
                  ? serverScopeDetail
                  : !eventPage && !eventsQuery.isLoading && !eventsQuery.isError
                    ? "No successful event response is available."
                    : undefined
            }
          />
        </DashboardSection>
        <DashboardSection
          title="Agent activity trends"
          subtitle="Agent started/stopped events only"
        >
          <TrendChart
            title="Agent lifecycle event counts by day"
            points={agentTrend}
            emptyLabel="No agent activity events in this window"
            scopeNote={`Source: GET /events · ${partial(eventPage) ? "loaded event page only" : "complete within selected result window"}. This is event activity, not current active-agent status.`}
            recordCount={agentEvents.length}
            loading={eventsQuery.isLoading}
            error={eventsQuery.isError && !eventPage}
            unavailableDetail={
              !rangeValid
                ? "Correct the date range to view the trend."
                : !eventPage && !serverSession
                  ? serverScopeDetail
                  : !eventPage && !eventsQuery.isLoading
                    ? "No successful event response is available."
                    : undefined
            }
          />
        </DashboardSection>
        <DashboardSection
          title="Privacy assessment trends"
          subtitle="Privacy assessed/blocked event counts"
        >
          <TrendChart
            title="Privacy event counts by day"
            points={privacyTrend}
            emptyLabel="No privacy events in this window"
            scopeNote={`Source: GET /events · ${partial(eventPage) ? "loaded event page only" : "complete within selected result window"}. Outcome details are not included in the event schema.`}
            recordCount={privacyEvents.length}
            loading={eventsQuery.isLoading}
            error={eventsQuery.isError && !eventPage}
            unavailableDetail={
              !rangeValid
                ? "Correct the date range to view the trend."
                : !eventPage && !serverSession
                  ? serverScopeDetail
                  : !eventPage && !eventsQuery.isLoading
                    ? "No successful event response is available."
                    : undefined
            }
          />
        </DashboardSection>
        <DashboardSection
          title="Model confidence distribution"
          subtitle="Calibration-aware confidence telemetry"
        >
          <DataUnavailable detail="Unavailable: model registry provides references and versions only; inference history and confidence values have no read endpoint." />
        </DashboardSection>
        <DashboardSection
          title="Security event timeline"
          subtitle={`Latest event records · ${eventPage ? `${recentEvents.length} shown` : "awaiting API response"}`}
          className="dash-panel-wide"
          action={
            <Link className="dash-drilldown" href="/threat-monitoring">
              Open threat monitor <ArrowUpRight size={13} aria-hidden="true" />
            </Link>
          }
        >
          {!rangeValid ? (
            <DataUnavailable detail="Correct the date range to view the event timeline." />
          ) : eventsQuery.isLoading && !eventPage ? (
            <div className="dash-table-state">
              <LoadingSkeleton lines={3} />
            </div>
          ) : eventsQuery.isError && !eventPage ? (
            <ErrorState
              title="Event stream unavailable"
              description={queryErrorText}
              retry={() => void refresh()}
            />
          ) : !eventPage ? (
            <DataUnavailable detail={serverScopeDetail} />
          ) : recentEvents.length ? (
            <DataTable
              caption="Recent security events returned by the Gateway"
              columns={eventColumns}
              rows={recentEvents}
              getRowId={(item) =>
                item.event_id ??
                `${item.correlation_id}-${item.subject_ref}-${item.kind}-${item.occurred_at ?? "timestamp-unknown"}`
              }
              empty={
                <EmptyState
                  title="No events returned"
                  description="The Gateway returned no events in this date range."
                />
              }
            />
          ) : (
            <EmptyState
              title="No security events"
              description="The Gateway returned an empty event page for the selected filters."
            />
          )}
          <p className="dash-chart-note">
            Source: {dashboardQuery.data?.data.events_path ?? "/api/v1/events"}.
            API record provenance is not specified by this contract.{" "}
            {partial(eventPage)
              ? "Additional event pages exist; this view displays only the first 100."
              : ""}
          </p>
        </DashboardSection>
        <DashboardSection
          title="Recent research experiments"
          subtitle="Metadata records; lifecycle and evaluation results are not included"
        >
          {!rangeValid ? (
            <DataUnavailable detail="Correct the date range to view experiment records." />
          ) : experimentsQuery.isLoading && !experimentPage ? (
            <div className="dash-table-state">
              <LoadingSkeleton lines={3} />
            </div>
          ) : experimentsQuery.isError && !experimentPage ? (
            <ErrorState
              title="Experiment records unavailable"
              description={queryErrorText}
              retry={() => void refresh()}
            />
          ) : !experimentPage ? (
            <DataUnavailable detail={serverScopeDetail} />
          ) : recentExperiments.length ? (
            <DataTable
              caption="Recent research experiment metadata"
              columns={experimentColumns}
              rows={recentExperiments}
              getRowId={(item) => item.id}
            />
          ) : (
            <EmptyState
              title="No experiment records"
              description="The API returned no experiment metadata for this range."
            />
          )}
          <p className="dash-chart-note">
            Source: GET /experiments ·{" "}
            {partial(experimentPage)
              ? "first 100 records only"
              : "complete within selected server result window"}
            .
          </p>
        </DashboardSection>
        <DashboardSection
          title="Pending approval summary"
          subtitle="Human review state requires an approval decision field"
        >
          <DataUnavailable detail="Pending count unavailable. GET /approvals returns approval references and event references but no state or decision. Approval-request events are historical signals, not proof of pending status." />
          <div className="dash-approval-secondary">
            <span>Approval records in selected window</span>
            <strong>
              {!rangeValid
                ? "Unavailable"
                : approvalPage
                  ? partial(approvalPage)
                    ? `${visibleApprovals.length}+`
                    : visibleApprovals.length
                  : approvalsQuery.isLoading
                    ? "Loading"
                    : "Unavailable"}
            </strong>
          </div>
        </DashboardSection>
        <DashboardSection
          title="Recent simulation results"
          subtitle="Digital twin execution records and outcomes"
        >
          <DataUnavailable detail="Unavailable: the Gateway contract exposes a simulation submission receipt only; it has no simulation history, status, or result read endpoint." />
        </DashboardSection>
      </div>

      <InfrastructureHealth compact />
      <footer className="dash-footer">
        <div>
          <Database size={14} aria-hidden="true" />
          <span>
            {serverSession
              ? "Organization-scoped gateway metadata"
              : "Protected data is not queried"}
          </span>
        </div>
        <span>
          {liveEvents.connection === "connected"
            ? "Live event transport connected"
            : "REST snapshot view"}
        </span>
        <a href="/components">
          Component library <ArrowUpRight size={13} aria-hidden="true" />
        </a>
        <span className="dash-footer-purpose">
          <Users size={13} aria-hidden="true" />{" "}
          {dashboardQuery.data
            ? "Dashboard contract confirmed"
            : dashboardQuery.isError
              ? "Dashboard endpoint unavailable"
              : "Dashboard endpoint loading"}
        </span>
        <span className="sr-only">
          {modelsQuery.data
            ? `${modelPage?.items.length ?? 0} model metadata records loaded`
            : modelsQuery.isError
              ? "Model metadata request unavailable"
              : "Model metadata loading"}
        </span>
      </footer>
    </div>
  );
}
