"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  DataTable,
  Dialog,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  Pagination,
  StatusIndicator,
  type DataColumn,
  type StatusTone,
} from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { useEvents, useGatewayReadiness } from "@/hooks/use-gateway-queries";
import { ApiError } from "@/lib/api/api-error";
import { gatewayServices } from "@/services/gateway-api";
import { readTwinHealth } from "@/services/infrastructure-health";
import type { DashboardEvent } from "@/components/dashboard/metrics";
import {
  alertCatalog,
  grafanaDashboards,
  referenceDependencies,
  services,
  type ServiceState,
} from "./service-catalog";
import "./infrastructure-health.css";

const displayState: Record<ServiceState, StatusTone> = {
  HEALTHY: "success",
  DEGRADED: "warning",
  UNAVAILABLE: "critical",
  INITIALIZING: "info",
  UNKNOWN: "unknown",
};
const probeLifetime = 60_000;
const isoTime = (value: string) => (
  <time dateTime={value}>
    {new Date(value).toLocaleString("en", { timeZone: "UTC" })} UTC
  </time>
);
const displayLatency = (value?: number) =>
  value !== undefined && Number.isFinite(value)
    ? `${value.toFixed(1)} ms`
    : "Unavailable";
const gatewayObservation = (
  value: { source: string; data: { status: string } } | undefined,
) => value?.source === "live";

type Probe = {
  state: ServiceState;
  readiness: string;
  detail: string;
  source: string;
  freshness: string;
  lastSuccess?: string;
  roundTrip?: number;
};

function problem(error: unknown) {
  if (!(error instanceof ApiError)) return "The check could not be completed.";
  if (error.status === 404)
    return "The health route is not available in this deployment.";
  if (error.status === 401 || error.status === 403)
    return "The current session could not access the health route.";
  if (error.kind === "response-validation")
    return "The response did not match the published health contract.";
  if (error.kind === "network")
    return "The browser could not reach the health route.";
  return error.userMessage;
}

function useHealthProbes(enabled: boolean) {
  const readiness = useGatewayReadiness(probeLifetime);
  const liveness = useQuery({
    queryKey: ["gateway", "health", "live"],
    enabled,
    staleTime: probeLifetime,
    refetchInterval: probeLifetime,
    retry: false,
    queryFn: async ({ signal }) => {
      const start = performance.now();
      const response = await gatewayServices.health.live(signal);
      return { ...response, roundTripMs: performance.now() - start };
    },
  });
  const twin = useQuery<Awaited<ReturnType<typeof readTwinHealth>>>({
    queryKey: ["observability", "twin-health"],
    enabled,
    staleTime: probeLifetime,
    retry: false,
    refetchInterval: (query) =>
      query.state.error instanceof ApiError &&
      [401, 403, 404].includes(query.state.error.status ?? 0)
        ? false
        : probeLifetime,
    queryFn: ({ signal }) => readTwinHealth(signal),
  });
  const readyData =
    enabled && gatewayObservation(readiness.data) ? readiness.data : undefined;
  const liveData =
    enabled && gatewayObservation(liveness.data) ? liveness.data : undefined;
  const gatewayReady =
    !readiness.isError &&
    !readiness.isStale &&
    readyData?.data.status === "ready";
  const gatewayLive =
    !liveness.isError && !liveness.isStale && liveData?.data.status === "live";
  const readyError =
    enabled && readiness.error instanceof ApiError ? readiness.error : null;
  const liveError =
    enabled && liveness.error instanceof ApiError ? liveness.error : null;
  const explicitReadinessFailure =
    readyError?.status === 503 &&
    ["unavailable", "dependency_unavailable"].includes(readyError.code);
  const proxyFailure =
    liveError?.status !== undefined &&
    [502, 503, 504].includes(liveError.status);
  const initializing =
    !readiness.isError &&
    !readiness.isStale &&
    readyData?.data.status === "initializing";
  const gateway: Probe = {
    state: !enabled
      ? "UNKNOWN"
      : gatewayReady
        ? "HEALTHY"
        : initializing
          ? "INITIALIZING"
          : explicitReadinessFailure
            ? "DEGRADED"
            : proxyFailure
              ? "UNAVAILABLE"
              : "UNKNOWN",
    readiness: gatewayReady
      ? "Ready"
      : initializing
        ? "Initializing"
        : explicitReadinessFailure
          ? "Not ready"
          : gatewayLive
            ? "Process responding · readiness unconfirmed"
            : "Unavailable",
    detail: !enabled
      ? "A verified server session is required to check health."
      : readiness.data?.source === "development-mock" ||
          liveness.data?.source === "development-mock"
        ? "Mock probe responses do not establish health."
        : explicitReadinessFailure
          ? readyError.code === "dependency_unavailable"
            ? "The Gateway reports that its database requirement or migration check failed."
            : "The Gateway is not ready. The response does not distinguish startup from shutdown."
          : readiness.isError
            ? problem(readiness.error)
            : liveness.isError
              ? problem(liveness.error)
              : "Readiness covers the Gateway and its configured foundation checks.",
    source: "Gateway readiness and liveness",
    freshness: !enabled
      ? "Not checked"
      : readiness.isFetching || liveness.isFetching
        ? "Checking"
        : readiness.isError || liveness.isError
          ? "Latest check incomplete"
          : gatewayReady || gatewayLive
            ? "Current probe"
            : readyData || liveData
              ? "Cached · may be stale"
              : "No verified response",
    lastSuccess:
      readyData?.data.status === "ready" ? readyData.receivedAt : undefined,
    roundTrip: gatewayReady
      ? readyData?.roundTripMs
      : gatewayLive
        ? liveData?.roundTripMs
        : undefined,
  };
  const twinData = enabled ? twin.data : undefined;
  const currentTwin = !twin.isError && !twin.isStale ? twinData : undefined;
  const twinProbe: Probe = {
    state:
      currentTwin?.data.status === "degraded"
        ? "DEGRADED"
        : currentTwin?.data.status === "unavailable"
          ? "UNAVAILABLE"
          : "UNKNOWN",
    readiness: currentTwin
      ? "Process responding · readiness unverified"
      : "Unavailable",
    source: "Twin health self-report",
    detail: !enabled
      ? "A verified server session is required to check health."
      : twin.isError
        ? problem(twin.error)
        : currentTwin
          ? `Service reports ${currentTwin.data.status}. Current engine and job-manager flags are static and cannot verify readiness.`
          : "No current Twin health response is available.",
    freshness: !enabled
      ? "Not checked"
      : twin.isFetching
        ? "Checking"
        : twin.isError
          ? "Latest check failed"
          : currentTwin
            ? "Current probe"
            : twinData
              ? "Cached · may be stale"
              : "No verified response",
    lastSuccess: twinData?.receivedAt,
    roundTrip: currentTwin?.roundTripMs,
  };

  return {
    gateway,
    twin: twinProbe,
    checking:
      enabled &&
      (readiness.isFetching || liveness.isFetching || twin.isFetching),
    refresh: () =>
      Promise.all([readiness.refetch(), liveness.refetch(), twin.refetch()]),
  };
}

const noProbe: Probe = {
  state: "UNKNOWN",
  readiness: "Unavailable",
  detail: "No authorized health snapshot is published to this application.",
  source: "No published browser health source",
  freshness: "No health data",
};

function ServiceCard({
  service,
  probe,
}: {
  service: (typeof services)[number];
  probe: Probe;
}) {
  return (
    <Card
      title={service.name}
      description={service.group}
      action={
        <StatusIndicator label={probe.state} tone={displayState[probe.state]} />
      }
    >
      <p>{probe.readiness}</p>
      <dl className="health-facts">
        <div>
          <dt>Freshness</dt>
          <dd>{probe.freshness}</dd>
        </div>
        <div>
          <dt>Browser probe latency</dt>
          <dd>{displayLatency(probe.roundTrip)}</dd>
        </div>
      </dl>
      <Dialog
        title={service.name}
        description={probe.source}
        trigger={
          <Button
            variant="secondary"
            size="sm"
            aria-label={`View details for ${service.name}`}
          >
            View details
          </Button>
        }
      >
        <StatusIndicator label={probe.state} tone={displayState[probe.state]} />
        <p>{service.detail}</p>
        {probe.detail && <p>{probe.detail}</p>}
        <dl className="health-facts">
          <div>
            <dt>Readiness</dt>
            <dd>{probe.readiness}</dd>
          </div>
          <div>
            <dt>Last successful health check</dt>
            <dd>
              {probe.lastSuccess ? isoTime(probe.lastSuccess) : "Unavailable"}
            </dd>
          </div>
          <div>
            <dt>Browser probe round trip</dt>
            <dd>{displayLatency(probe.roundTrip)}</dd>
          </div>
          <div>
            <dt>Request errors and throughput</dt>
            <dd>Unavailable in application</dd>
          </div>
          <div>
            <dt>Service response percentiles</dt>
            <dd>Unavailable in application</dd>
          </div>
          <div>
            <dt>CPU utilization</dt>
            <dd>Unavailable in application</dd>
          </div>
          <div>
            <dt>Memory utilization</dt>
            <dd>Unavailable in application</dd>
          </div>
          <div>
            <dt>Storage utilization</dt>
            <dd>Unavailable in application</dd>
          </div>
        </dl>
        <p>
          Probe latency includes the browser, edge proxy, and response parsing.
          Last successful check is a verified ready response for Gateway or a
          valid process response for Twin.
        </p>
      </Dialog>
    </Card>
  );
}

const eventColumns: DataColumn<DashboardEvent>[] = [
  {
    key: "kind",
    header: "Reported event",
    render: (row) =>
      row.kind === "service.failed" ? "Service failure" : "Service healthy",
  },
  { key: "producer", header: "Event producer", render: (row) => row.producer },
  {
    key: "time",
    header: "Occurred (UTC)",
    render: (row) =>
      row.occurred_at ? isoTime(row.occurred_at) : "Unavailable",
  },
];

function AvailabilityHistory() {
  const [offset, setOffset] = useState(0);
  const query = useEvents({ limit: 25, offset, sort: "-created_at" });
  const page = query.data?.source === "live" ? query.data.data : undefined;
  const items =
    page?.items.filter(
      (row) => row.kind === "service.healthy" || row.kind === "service.failed",
    ) ?? [];
  return (
    <Card
      title="Service availability history"
      description="Gateway event metadata for the selected organization. The producer label does not identify the affected service."
      action={
        <Button
          variant="secondary"
          size="sm"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          Refresh history
        </Button>
      }
    >
      {query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Availability history could not be loaded"
          description={problem(query.error)}
        />
      )}
      {query.data?.source === "development-mock" && (
        <p>Mock events are excluded from service availability history.</p>
      )}
      {page && (
        <>
          <p>
            {query.isError || query.isStale
              ? "Cached event page"
              : "Current event page"}{" "}
            · fetched {isoTime(query.data!.receivedAt)}.
          </p>
          {items.length ? (
            <DataTable
              caption="Recorded service status events on this Gateway page"
              rows={items}
              columns={eventColumns}
              getRowId={(row) =>
                row.event_id ??
                `${row.correlation_id}:${row.kind}:${row.subject_ref}:${row.occurred_at}`
              }
            />
          ) : (
            <EmptyState
              title="No service events on this page"
              description="Other Gateway pages may contain service events."
            />
          )}
          <Pagination
            offset={page.offset}
            limit={page.limit}
            hasMore={page.has_more}
            onOffsetChange={setOffset}
            label="Gateway event page"
          />
        </>
      )}
    </Card>
  );
}

export type MonitoringReferences = { grafana: boolean; mlflow: boolean };

function Monitoring({
  references,
  enabled,
}: {
  references?: MonitoringReferences;
  enabled: boolean;
}) {
  return (
    <div className="health-grid">
      <Card
        title="Monitoring alerts"
        action={
          <StatusIndicator label="Active alerts unavailable" tone="unknown" />
        }
      >
        <p>
          The Gateway publishes no active alert feed. The catalog below lists
          reference rules and does not represent firing alerts.
        </p>
        <details>
          <summary>{alertCatalog.length} documented rules</summary>
          <ul>
            {alertCatalog.map(([name, severity]) => (
              <li key={name}>
                {name} · {severity}
              </li>
            ))}
          </ul>
        </details>
      </Card>
      <Card
        title="Authorized monitoring destinations"
        description="The deployment controls access to these destinations."
      >
        {enabled && references?.grafana ? (
          <ul>
            {grafanaDashboards.map(([uid, title]) => (
              <li key={uid}>
                <a href={`/observability/grafana/d/${uid}`}>
                  {title} in Grafana
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p>Grafana reference links are unavailable.</p>
        )}
        {enabled && references?.mlflow ? (
          <p>
            <a href="/observability/mlflow/">Open MLflow tracking</a>
          </p>
        ) : (
          <p>MLflow reference links are unavailable.</p>
        )}
        <p>
          Use the provisioned Grafana dashboards for service latency, error
          rates, and infrastructure utilization when monitoring data is
          available.
        </p>
      </Card>
    </div>
  );
}

export function InfrastructureHealth({
  compact = false,
  references,
}: {
  compact?: boolean;
  references?: MonitoringReferences;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  const health = useHealthProbes(Boolean(session));
  const rows = services.map((service) => ({
    service,
    probe:
      service.id === "gateway"
        ? health.gateway
        : service.id === "twin"
          ? health.twin
          : noProbe,
  }));
  const count = (state: ServiceState) =>
    rows.filter((row) => row.probe.state === state).length;
  return (
    <section
      className="health-stack"
      id="infrastructure-health"
      aria-labelledby="infra-heading"
    >
      <header className="health-heading">
        <div>
          <h2 id="infra-heading">Infrastructure health</h2>
          <p>
            Verified checks and monitoring coverage across application, data,
            and observability services.
          </p>
        </div>
        <div className="health-actions">
          <Button
            variant="secondary"
            size="sm"
            disabled={!session || health.checking}
            onClick={() => void health.refresh()}
          >
            Refresh health checks
          </Button>
          {compact && (
            <Link href="/settings#infrastructure-health">
              Open observability settings{" "}
              <ArrowRight size={14} aria-hidden="true" />
            </Link>
          )}
        </div>
      </header>
      {!session && (
        <p role="status">
          A verified server session is required to perform health checks. No
          mock response is used as health evidence.
        </p>
      )}
      <ul className="health-overview" aria-label="Service states overview">
        {(Object.keys(displayState) as ServiceState[]).map((state) => (
          <li key={state}>
            <StatusIndicator
              label={`${state} · ${count(state)}`}
              tone={displayState[state]}
            />
          </li>
        ))}
      </ul>
      <div className="health-grid">
        {rows.map(({ service, probe }) => (
          <ServiceCard key={service.id} service={service} probe={probe} />
        ))}
      </div>
      {!compact && (
        <>
          <Card
            title="Reference service dependencies"
            description="Configuration from Cline’s deployment references. These relationships do not indicate the runtime topology or health of a dependency."
          >
            <ul className="health-dependencies">
              {referenceDependencies.map(([from, to, note]) => (
                <li key={`${from}:${to}`}>
                  <strong>{from}</strong>
                  <ArrowRight size={16} aria-label="depends on" role="img" />
                  <strong>{to}</strong>
                  <small>{note}</small>
                </li>
              ))}
            </ul>
          </Card>
          <Monitoring references={references} enabled={Boolean(session)} />
          {session && (
            <AvailabilityHistory
              key={`${session.sessionId}:${session.activeOrganizationId}`}
            />
          )}
        </>
      )}
    </section>
  );
}
