import type { ReactNode } from "react";
import Link from "next/link";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import {
  Card,
  DataTable,
  ErrorState,
  LoadingSkeleton,
  StatusIndicator,
} from "@/components/ui";
import { ApiError } from "@/lib/api/api-error";
import { useSession } from "@/hooks/use-session";
import { settingsMetadataApi } from "@/services/settings-metadata-api";
import type { ApiResult } from "@/types/api";
import type { MonitoringReferences } from "@/components/observability/infrastructure-health";

function MetadataBody<T>({
  enabled,
  query,
  render,
}: {
  enabled: boolean;
  query: UseQueryResult<ApiResult<T>>;
  render: (data: T) => ReactNode;
}) {
  if (!enabled)
    return <p>A verified server session is required for this metadata.</p>;
  if (query.isPending) return <LoadingSkeleton />;
  if (query.isError)
    return (
      <ErrorState
        title="Service metadata unavailable"
        description={
          query.error instanceof ApiError
            ? query.error.userMessage
            : "The Gateway could not load this metadata."
        }
        retry={() => void query.refetch()}
      />
    );
  if (query.data?.source !== "live")
    return <p>No verified Gateway metadata is available.</p>;
  return <>{render(query.data.data)}</>;
}

export function SettingsStatus({
  version,
  environment,
  references,
  twinConfigured,
}: {
  version: string;
  environment: string;
  references: MonitoringReferences;
  twinConfigured: boolean;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : undefined;
  const enabled = Boolean(session);
  const scope = [
    "gateway",
    "settings-status",
    session?.activeOrganizationId,
    session?.sessionId,
  ];
  const gateway = useQuery({
    queryKey: [...scope, "gateway"],
    queryFn: ({ signal }) => settingsMetadataApi.settings(signal),
    enabled,
  });
  const models = useQuery({
    queryKey: [...scope, "models"],
    queryFn: ({ signal }) =>
      settingsMetadataApi.models({ limit: 20, sort: "-created_at" }, signal),
    enabled,
  });
  const policies = useQuery({
    queryKey: [...scope, "policies"],
    queryFn: ({ signal }) =>
      settingsMetadataApi.policies({ limit: 20, sort: "-created_at" }, signal),
    enabled,
  });
  return (
    <section
      className="settings-stack"
      id="service-settings"
      aria-labelledby="service-heading"
    >
      <header>
        <h2 id="service-heading">Service and application information</h2>
        <p>Read-only metadata and feature availability.</p>
      </header>
      <div className="settings-grid">
        <Card
          title="Gateway service configuration"
          description="Public settings metadata from the authorized Gateway operation."
        >
          <MetadataBody
            enabled={enabled}
            query={gateway}
            render={(data) => (
              <dl className="settings-facts">
                <div>
                  <dt>API version</dt>
                  <dd>{data.api_version ?? "Unavailable"}</dd>
                </div>
                <div>
                  <dt>Maximum page size</dt>
                  <dd>{data.max_page_size ?? "Unavailable"}</dd>
                </div>
                <div>
                  <dt>Requests per minute</dt>
                  <dd>{data.requests_per_minute}</dd>
                </div>
              </dl>
            )}
          />
          <p>
            <a href="#infrastructure-health">
              View service health and monitoring coverage
            </a>
          </p>
        </Card>
        <Card title="Application information">
          <dl className="settings-facts">
            <div>
              <dt>Frontend version</dt>
              <dd>{version}</dd>
            </div>
            <div>
              <dt>Deployment environment label</dt>
              <dd>{environment}</dd>
            </div>
          </dl>
          <ul className="settings-features">
            <li>
              <span>Digital Twin connection</span>
              <StatusIndicator
                label={twinConfigured ? "Configured" : "Disabled"}
                tone={twinConfigured ? "info" : "unknown"}
              />
            </li>
            <li>
              <span>Grafana reference links</span>
              <StatusIndicator
                label={references.grafana ? "Configured" : "Unavailable"}
                tone="info"
              />
            </li>
            <li>
              <span>MLflow reference links</span>
              <StatusIndicator
                label={references.mlflow ? "Configured" : "Unavailable"}
                tone="info"
              />
            </li>
          </ul>
          <p>
            Configured features may still require separate service
            authorization.
          </p>
        </Card>
      </div>
      <div className="settings-grid">
        <Card
          title="Model configuration status"
          description="Registered references and model versions from the Gateway."
        >
          <MetadataBody
            enabled={enabled}
            query={models}
            render={(data) => (
              <>
                <DataTable
                  caption="Registered model references"
                  rows={data.items}
                  getRowId={(row) => row.id}
                  columns={[
                    {
                      key: "model_ref",
                      header: "Model reference",
                      render: (row) => <code>{row.model_ref}</code>,
                    },
                    { key: "version", header: "Version" },
                  ]}
                />
                {data.has_more && (
                  <p>
                    Showing the latest {data.items.length} references. More
                    records exist.
                  </p>
                )}
              </>
            )}
          />
          <p>
            Runtime serving status and model promotion operations are
            unavailable on this settings interface.
          </p>
        </Card>
        <Card
          title="Security policy references"
          description="Published policy references and versions."
        >
          <MetadataBody
            enabled={enabled}
            query={policies}
            render={(data) => (
              <>
                <DataTable
                  caption="Published policy references"
                  rows={data.items}
                  getRowId={(row) => row.id}
                  columns={[
                    {
                      key: "policy_ref",
                      header: "Policy reference",
                      render: (row) => <code>{row.policy_ref}</code>,
                    },
                    { key: "version", header: "Version" },
                  ]}
                />
                {data.has_more && (
                  <p>
                    Showing the latest {data.items.length} references. More
                    records exist.
                  </p>
                )}
              </>
            )}
          />
          <p>
            <Link href="/zero-trust">Open Zero Trust</Link> for policy,
            permission, and approval coverage.
          </p>
        </Card>
      </div>
    </section>
  );
}
