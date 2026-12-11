"use client";

import { maskedEmail } from "@/lib/privacy-presentation";
import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  Fingerprint,
  LockKeyhole,
  RefreshCw,
  Shield,
  UserRoundCheck,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import {
  useApprovals,
  useAudit,
  useEvents,
  usePolicies,
  useStoredSessions,
} from "@/hooks/use-gateway-queries";
import { AuthorizationDecisionIndicator } from "@/components/security/indicators";
import {
  Button,
  Card,
  DataTable,
  Dialog,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  MetadataViewer,
  Pagination,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { DataUnavailable } from "@/components/dashboard/dashboard-visuals";
import type { DashboardEvent } from "@/components/dashboard/metrics";
import type {
  ApprovalRecord,
  AuditRecord,
  PolicyRecord,
  SessionRecord,
} from "@/components/zero-trust/types";
import { gatewayQueryKeys } from "@/lib/api/query-keys";
import type { ApiPage } from "@/types/api";

const PAGE_SIZE = 50;

type DecisionEvent = DashboardEvent & {
  kind: "authorization.allowed" | "authorization.denied";
};

function utcTime(value?: string) {
  if (!value) return "Timestamp not provided";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Invalid timestamp"
    : date.toISOString().replace("T", " ").replace(".000Z", " UTC");
}

function ZeroTrustMetric({
  label,
  value,
  detail,
  tone = "neutral",
}: {
  label: string;
  value: string;
  detail: string;
  tone?: string;
}) {
  return (
    <article className={`zt-metric zt-metric-${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{detail}</small>
    </article>
  );
}

function AuthorizationEvents({
  events,
  page,
  partial,
  loading,
  error,
  onRetry,
  onPageChange,
}: {
  events: readonly DecisionEvent[];
  page?: ApiPage<DashboardEvent>;
  partial: boolean;
  loading: boolean;
  error: boolean;
  onRetry(): void;
  onPageChange(offset: number): void;
}) {
  const columns: readonly DataColumn<DecisionEvent>[] = [
    {
      key: "occurred_at",
      header: "Recorded (UTC)",
      render: (event) => utcTime(event.occurred_at),
    },
    {
      key: "kind",
      header: "Authorization decision",
      render: (event) => (
        <AuthorizationDecisionIndicator
          decision={
            event.kind === "authorization.allowed" ? "allowed" : "denied"
          }
        />
      ),
    },
    { key: "producer", header: "Producer" },
    {
      key: "subject_ref",
      header: "Subject reference",
      render: (event) => (
        <code className="zt-reference">{event.subject_ref}</code>
      ),
    },
    {
      key: "correlation_id",
      header: "Correlation ID",
      render: (event) => (
        <code className="zt-reference">{event.correlation_id}</code>
      ),
    },
  ];
  if (loading) return <LoadingSkeleton lines={4} />;
  if (error && !events.length)
    return (
      <ErrorState
        title="Authorization history unavailable"
        description="The organization-scoped event collection could not be loaded."
        retry={onRetry}
      />
    );
  return (
    <>
      <DataTable
        caption="Recorded authorization allowed and denied event metadata"
        columns={columns}
        rows={events}
        getRowId={(event) =>
          event.event_id ??
          `${event.correlation_id}-${event.subject_ref}-${event.kind}-${event.occurred_at ?? "time-unknown"}`
        }
        empty={
          <EmptyState
            title="No authorization decision events"
            description="No authorization allow or deny events were returned in this event page."
          />
        }
      />
      {page && (
        <Pagination
          offset={page.offset}
          limit={page.limit}
          hasMore={page.has_more}
          onOffsetChange={onPageChange}
          label="Authorization event history"
        />
      )}
      <p className="zt-source-note">
        Source: GET /api/v1/events ·{" "}
        {partial
          ? "current page is partial; counts are lower bounds"
          : "current server result page"}
        . The event schema carries no policy explanation or risk score.
      </p>
    </>
  );
}

function PolicyInventory({
  policies,
  page,
  partial,
  loading,
  error,
  onRetry,
  onPageChange,
}: {
  policies: readonly PolicyRecord[];
  page?: ApiPage<PolicyRecord>;
  partial: boolean;
  loading: boolean;
  error: boolean;
  onRetry(): void;
  onPageChange(offset: number): void;
}) {
  const [selectedPolicy, setSelectedPolicy] = useState<PolicyRecord | null>(
    null,
  );
  const columns: readonly DataColumn<PolicyRecord>[] = [
    {
      key: "policy_ref",
      header: "Policy reference",
      render: (policy) => (
        <code className="zt-reference">{policy.policy_ref}</code>
      ),
    },
    {
      key: "version",
      header: "Version",
      render: (policy) => <span className="zt-version">{policy.version}</span>,
    },
    {
      key: "created_at",
      header: "Created (UTC)",
      render: (policy) => utcTime(policy.created_at),
    },
    {
      key: "metadata",
      header: "Available metadata",
      render: (policy) => (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setSelectedPolicy(policy)}
        >
          View metadata
        </Button>
      ),
    },
  ];
  return (
    <>
      {loading ? (
        <LoadingSkeleton lines={4} />
      ) : error && !policies.length ? (
        <ErrorState
          title="Policy references unavailable"
          description="The Gateway policy collection could not be loaded for this organization."
          retry={onRetry}
        />
      ) : (
        <>
          <DataTable
            caption="Policy reference and version inventory"
            columns={columns}
            rows={policies}
            getRowId={(policy) => policy.id}
            empty={
              <EmptyState
                title="No policy references returned"
                description="The successful API response returned no policy metadata."
              />
            }
          />
          {page && (
            <Pagination
              offset={page.offset}
              limit={page.limit}
              hasMore={page.has_more}
              onOffsetChange={onPageChange}
              label="Policy references"
            />
          )}
          <p className="zt-source-note">
            Source: GET /api/v1/policies ·{" "}
            {partial ? "current page is partial" : "current server result page"}
            . Policy rules and policy detail reads are not published.
          </p>
        </>
      )}
      <Dialog
        open={Boolean(selectedPolicy)}
        onOpenChange={(open) => {
          if (!open) setSelectedPolicy(null);
        }}
        title="Policy metadata"
        description="The v1 contract returns a reference record, not the policy bundle or its evaluation rules."
      >
        {selectedPolicy && (
          <MetadataViewer
            title="Published policy fields"
            values={{
              policy_ref: selectedPolicy.policy_ref,
              version: selectedPolicy.version,
              record_id: selectedPolicy.id,
              created_at_utc: selectedPolicy.created_at,
            }}
          />
        )}
      </Dialog>
    </>
  );
}

function ApprovalReferences({
  approvals,
  page,
  partial,
  loading,
  error,
  onRetry,
  onPageChange,
}: {
  approvals: readonly ApprovalRecord[];
  page?: ApiPage<ApprovalRecord>;
  partial: boolean;
  loading: boolean;
  error: boolean;
  onRetry(): void;
  onPageChange(offset: number): void;
}) {
  const columns: readonly DataColumn<ApprovalRecord>[] = [
    {
      key: "created_at",
      header: "Recorded (UTC)",
      render: (approval) => utcTime(approval.created_at),
    },
    {
      key: "approval_ref",
      header: "Approval reference",
      render: (approval) => (
        <code className="zt-reference">{approval.approval_ref}</code>
      ),
    },
    {
      key: "event_id",
      header: "Event reference",
      render: (approval) => (
        <code className="zt-reference">{approval.event_id}</code>
      ),
    },
  ];
  if (loading) return <LoadingSkeleton lines={3} />;
  if (error && !approvals.length)
    return (
      <ErrorState
        title="Approval references unavailable"
        description="The Gateway approval collection could not be loaded for this organization."
        retry={onRetry}
      />
    );
  return (
    <>
      <DataTable
        caption="Approval and event reference metadata"
        columns={columns}
        rows={approvals}
        getRowId={(approval) => approval.id}
        empty={
          <EmptyState
            title="No approval references returned"
            description="The successful API response returned no approval metadata."
          />
        }
      />
      {page && (
        <Pagination
          offset={page.offset}
          limit={page.limit}
          hasMore={page.has_more}
          onOffsetChange={onPageChange}
          label="Approval references"
        />
      )}
      <p className="zt-source-note">
        {partial
          ? "The loaded approval reference count is a lower bound."
          : "Current result page."}{" "}
        These records contain no pending state, expiration, requester, reviewer
        or decision.
      </p>
    </>
  );
}

export function ZeroTrustDashboard() {
  const { state } = useSession();
  const queryClient = useQueryClient();
  const verifiedSession =
    state.status === "authenticated" ? state.session : null;
  const serverSession = verifiedSession?.source === "server";
  const [eventOffset, setEventOffset] = useState(0);
  const [policyOffset, setPolicyOffset] = useState(0);
  const [approvalOffset, setApprovalOffset] = useState(0);
  const [auditOffset, setAuditOffset] = useState(0);
  const [sessionOffset, setSessionOffset] = useState(0);
  const eventsQuery = useEvents({
    limit: PAGE_SIZE,
    offset: eventOffset,
    sort: "-created_at",
  });
  const policiesQuery = usePolicies({
    limit: PAGE_SIZE,
    offset: policyOffset,
    sort: "-created_at",
  });
  const approvalsQuery = useApprovals({
    limit: PAGE_SIZE,
    offset: approvalOffset,
    sort: "-created_at",
  });
  const auditsQuery = useAudit({
    limit: PAGE_SIZE,
    offset: auditOffset,
    sort: "-created_at",
  });
  const sessionsQuery = useStoredSessions({
    limit: PAGE_SIZE,
    offset: sessionOffset,
    sort: "-created_at",
  });
  const eventsPage = eventsQuery.data?.data;
  const policyPage = policiesQuery.data?.data;
  const approvalPage = approvalsQuery.data?.data;
  const auditPage = auditsQuery.data?.data;
  const sessionPage = sessionsQuery.data?.data;
  const events = useMemo(() => eventsPage?.items ?? [], [eventsPage]);
  const decisionEvents = useMemo(
    () =>
      events.filter(
        (event): event is DecisionEvent =>
          event.kind === "authorization.allowed" ||
          event.kind === "authorization.denied",
      ),
    [events],
  );
  const allowCount = decisionEvents.filter(
    (event) => event.kind === "authorization.allowed",
  ).length;
  const denyCount = decisionEvents.filter(
    (event) => event.kind === "authorization.denied",
  ).length;
  const approvalRequestedEvents = events.filter(
    (event) => event.kind === "approval.requested",
  ).length;
  const policies = policyPage?.items ?? [];
  const approvals = approvalPage?.items ?? [];
  const auditRecords = auditPage?.items ?? [];
  const sessions = sessionPage?.items ?? [];
  const anyRefreshing = [
    eventsQuery,
    policiesQuery,
    approvalsQuery,
    auditsQuery,
    sessionsQuery,
  ].some((query) => query.isFetching);
  const anyStale = [
    eventsQuery,
    policiesQuery,
    approvalsQuery,
    auditsQuery,
    sessionsQuery,
  ].some((query) => Boolean(query.data && query.isStale));
  const lastUpdated = Math.max(
    0,
    ...[
      eventsQuery,
      policiesQuery,
      approvalsQuery,
      auditsQuery,
      sessionsQuery,
    ].map((query) => query.dataUpdatedAt),
  );
  const provenance =
    [
      eventsQuery,
      policiesQuery,
      approvalsQuery,
      auditsQuery,
      sessionsQuery,
    ].find((query) => query.data)?.data?.source ?? "unknown";
  const refresh = useCallback(
    () => queryClient.invalidateQueries({ queryKey: gatewayQueryKeys.all }),
    [queryClient],
  );
  const humanSession = serverSession ? verifiedSession : null;
  const sessionExpiry = humanSession
    ? Date.parse(humanSession.expiresAt)
    : Number.NaN;
  const expiryTone = !Number.isFinite(sessionExpiry)
    ? "unknown"
    : sessionExpiry <= Date.now()
      ? "critical"
      : sessionExpiry - Date.now() < 5 * 60_000
        ? "warning"
        : "success";
  const expiryLabel = !humanSession
    ? "No verified operator session"
    : !Number.isFinite(sessionExpiry)
      ? "Expiry unavailable"
      : sessionExpiry <= Date.now()
        ? "Session expired"
        : `Expires ${new Date(sessionExpiry).toISOString().replace("T", " ").replace(".000Z", " UTC")}`;
  const partial = (page?: { has_more: boolean }) => Boolean(page?.has_more);

  return (
    <div className="zero-trust" id="zero-trust-main">
      <header className="zt-header">
        <div>
          <p className="zt-eyebrow">
            <Shield size={14} aria-hidden="true" /> SECURITY ADMINISTRATION /
            ZERO TRUST
          </p>
          <h1>Zero Trust management</h1>
          <p>
            Verified identity context, organization-scoped authorization events
            and published policy references.
          </p>
        </div>
        <div className="zt-header-actions">
          <div className="zt-freshness">
            <StatusIndicator
              label={
                anyRefreshing
                  ? anyStale
                    ? "Refreshing · cached data may be stale"
                    : "Refreshing"
                  : anyStale
                    ? "Cached · may be stale"
                    : lastUpdated
                      ? provenance === "development-mock"
                        ? "Development mock"
                        : "Current API response"
                      : "No successful response"
              }
              tone={
                anyStale
                  ? "warning"
                  : provenance === "development-mock"
                    ? "synthetic"
                    : lastUpdated
                      ? "success"
                      : "unknown"
              }
            />
            <span>
              {lastUpdated
                ? `Updated ${new Date(lastUpdated).toISOString().replace("T", " ").slice(0, 19)} UTC`
                : "Awaiting data"}
            </span>
          </div>
          <Button
            variant="secondary"
            leadingIcon={
              <RefreshCw size={14} className={anyRefreshing ? "zt-spin" : ""} />
            }
            onClick={() => void refresh()}
            disabled={!serverSession || anyRefreshing}
          >
            Refresh
          </Button>
        </div>
      </header>

      {!serverSession && (
        <div className="zt-notice" role="status">
          {state.session?.source === "development-mock"
            ? "Development mock identity · protected Zero Trust collections are not queried."
            : "A server-verified session is required. This page never grants access based on browser-side role or permission checks."}
        </div>
      )}
      {provenance === "development-mock" && (
        <div className="zt-notice" role="status">
          Development API mock data · empty collection previews are not
          authorization history, policy findings or approval evidence.
        </div>
      )}

      <section
        className="zt-kpis"
        aria-label="Authorization and policy overview"
      >
        <ZeroTrustMetric
          label="Authorization allowed"
          value={
            eventsPage
              ? partial(eventsPage)
                ? `≥${allowCount}`
                : String(allowCount)
              : eventsQuery.isLoading
                ? "Loading"
                : "Unavailable"
          }
          detail={
            eventsPage
              ? "Allowed event records in the loaded page; not an ML risk score."
              : "Source: GET /events."
          }
          tone="success"
        />
        <ZeroTrustMetric
          label="Authorization denied"
          value={
            eventsPage
              ? partial(eventsPage)
                ? `≥${denyCount}`
                : String(denyCount)
              : eventsQuery.isLoading
                ? "Loading"
                : "Unavailable"
          }
          detail={
            eventsPage
              ? "Denial event records in the loaded page."
              : "Source: GET /events."
          }
          tone="critical"
        />
        <ZeroTrustMetric
          label="Approval request events"
          value={
            eventsPage
              ? partial(eventsPage)
                ? `≥${approvalRequestedEvents}`
                : String(approvalRequestedEvents)
              : eventsQuery.isLoading
                ? "Loading"
                : "Unavailable"
          }
          detail="Historical approval.requested events are not a pending queue."
          tone="warning"
        />
        <ZeroTrustMetric
          label="Policy references"
          value={
            policyPage
              ? `${policies.length}${policyPage.has_more ? "+" : ""}`
              : policiesQuery.isLoading
                ? "Loading"
                : "Unavailable"
          }
          detail="Policy reference metadata only; no policy rule details."
          tone="info"
        />
        <ZeroTrustMetric
          label="Pending approvals"
          value="Unavailable"
          detail="Approval metadata has no state, so pending count cannot be determined."
          tone="unknown"
        />
        <ZeroTrustMetric
          label="Operator session"
          value={
            humanSession
              ? state.status === "authenticated"
                ? "Verified"
                : "Unavailable"
              : "Unavailable"
          }
          detail={expiryLabel}
          tone={humanSession ? expiryTone : "unknown"}
        />
      </section>

      <div className="zt-overview-grid">
        <Card
          title="Authorization overview"
          description="Decision events are displayed separately from ML risk assessments."
        >
          {eventsQuery.isLoading && !eventsPage ? (
            <LoadingSkeleton lines={3} />
          ) : eventsQuery.isError && !eventsPage ? (
            <ErrorState
              title="Authorization event data unavailable"
              description="The organization-scoped event collection could not be loaded."
              retry={() => void refresh()}
            />
          ) : (
            <div className="zt-decision-summary">
              <div>
                <AuthorizationDecisionIndicator decision="allowed" />
                <strong>
                  {eventsPage
                    ? partial(eventsPage)
                      ? `≥${allowCount}`
                      : allowCount
                    : "Unavailable"}
                </strong>
              </div>
              <div>
                <AuthorizationDecisionIndicator decision="denied" />
                <strong>
                  {eventsPage
                    ? partial(eventsPage)
                      ? `≥${denyCount}`
                      : denyCount
                    : "Unavailable"}
                </strong>
              </div>
              <p>
                These values count `authorization.allowed` and
                `authorization.denied` events only. Risk predictions do not
                grant access and are not substituted for authorization
                decisions.
              </p>
            </div>
          )}
        </Card>
        <Card
          title="Identity verification"
          description="Current browser session from the configured server-managed identity provider."
        >
          {humanSession ? (
            <>
              <div className="zt-identity-line">
                <Fingerprint size={16} aria-hidden="true" />
                <div>
                  <strong>{humanSession.user.displayName}</strong>
                  <span>{maskedEmail(humanSession.user.email)}</span>
                </div>
                <StatusIndicator
                  label="Server session"
                  tone="success"
                  icon={<UserRoundCheck size={13} />}
                />
              </div>
              <MetadataViewer
                title="Verified session context (display only)"
                values={{
                  subject_id: humanSession.user.subjectId,
                  active_organization_id: humanSession.activeOrganizationId,
                  authenticated_at: humanSession.authenticatedAt,
                  expires_at: humanSession.expiresAt,
                  roles_claim: humanSession.roles.join(", ") || "Not provided",
                  permission_claims:
                    humanSession.permissions.join(", ") || "Not provided",
                }}
              />
              <p className="zt-source-note">
                Role and permission claims are display-only context. The server
                performs authorization for every protected operation.
              </p>
            </>
          ) : (
            <DataUnavailable
              detail={
                state.session?.source === "development-mock"
                  ? "Mock identity does not represent a verified human authorization session."
                  : "No server-managed human session is available."
              }
            />
          )}
        </Card>
        <Card
          title="Access control"
          description="Server authorization remains authoritative for every resource request."
        >
          <DataUnavailable
            title="Resource access matrix unavailable"
            detail="The browser API publishes no resource-grant matrix, role bindings, policy explanation, or per-subject access decision endpoint. No access is inferred from a displayed role claim."
          />
        </Card>
        <Card
          title="RBAC and ABAC"
          description="Verified actor claims and policy attributes are evaluated server-side."
        >
          {humanSession ? (
            <MetadataViewer
              title="Current human operator claims (display only)"
              values={{
                roles: humanSession.roles.join(", ") || "Not provided",
                permissions:
                  humanSession.permissions.join(", ") || "Not provided",
                verified_subject: humanSession.user.subjectId,
              }}
            />
          ) : (
            <DataUnavailable detail="Operator claims require a server-managed human session." />
          )}
          <div className="zt-model-grid">
            <div>
              <strong>Role inventory</strong>
              <p>
                Unavailable · current claims are not an organization-wide role
                catalog.
              </p>
            </div>
            <div>
              <strong>ABAC attributes</strong>
              <p>
                Unavailable · no attribute or rule evaluation read endpoint.
              </p>
            </div>
          </div>
          <p className="zt-source-note">
            Devin's verified policy contract uses deny-by-default RBAC and ABAC
            evaluation, explicit deny precedence, and organization isolation.
            Those internal evaluation details are not exposed as a
            browser-readable history API.
          </p>
        </Card>
      </div>

      <section className="zt-panel" aria-labelledby="zt-decisions-title">
        <header>
          <div>
            <h2 id="zt-decisions-title">Authorization decision history</h2>
            <p>
              Recorded allow/deny event metadata · no policy explanation fields
              in v1 events
            </p>
          </div>
          <StatusIndicator
            label={
              eventsPage
                ? partial(eventsPage)
                  ? "Partial event page"
                  : "Event page loaded"
                : "Unavailable"
            }
            tone={
              eventsPage
                ? partial(eventsPage)
                  ? "warning"
                  : "info"
                : "unknown"
            }
          />
        </header>
        <AuthorizationEvents
          events={decisionEvents}
          page={eventsPage}
          partial={partial(eventsPage)}
          loading={eventsQuery.isLoading && !eventsPage}
          error={eventsQuery.isError}
          onRetry={() => void refresh()}
          onPageChange={setEventOffset}
        />
      </section>

      <div className="zt-management-grid">
        <section className="zt-panel" aria-labelledby="zt-policies-title">
          <header>
            <div>
              <h2 id="zt-policies-title">Security policies</h2>
              <p>Policy reference and version inventory</p>
            </div>
            <StatusIndicator
              label="Read only"
              tone="info"
              icon={<LockKeyhole size={13} />}
            />
          </header>
          <PolicyInventory
            policies={policies}
            page={policyPage}
            partial={partial(policyPage)}
            loading={policiesQuery.isLoading && !policyPage}
            error={policiesQuery.isError}
            onRetry={() => void refresh()}
            onPageChange={setPolicyOffset}
          />
          <DataUnavailable
            title="Policy editing unavailable"
            detail="Devin's internal contract requires policy.propose, an independent human approver for approval/activation, version validation and audit. The published Gateway API exposes GET /policies only."
          />
        </section>
        <section className="zt-panel" aria-labelledby="zt-permissions-title">
          <header>
            <div>
              <h2 id="zt-permissions-title">Permission management</h2>
              <p>Operator claims are not a permission-grant inventory</p>
            </div>
            <StatusIndicator label="No mutation endpoints" tone="unknown" />
          </header>
          <DataUnavailable
            title="Permission inventory unavailable"
            detail="Devin's internal PermissionManager defines scoped and expiring grants, restrictions, and two-human approval for privileged permissions. The browser contract has no grant list, resource matrix, permission expiry, or permission mutation API."
          />
          <DataUnavailable
            title="Agent-to-permission visualization unavailable"
            detail="No agent permission relationship read endpoint is published. Current human session claims are not shown as agent grants."
          />
          <DataUnavailable
            title="Revocation history unavailable"
            detail="GET /audit returns audit references and event references only; it does not expose permission revocation actions or subject filters."
          />
        </section>
      </div>

      <div className="zt-management-grid">
        <section className="zt-panel" aria-labelledby="zt-approvals-title">
          <header>
            <div>
              <h2 id="zt-approvals-title">Human approval requests</h2>
              <p>Reference metadata only · no decision or expiration state</p>
            </div>
            <StatusIndicator
              label="Decision actions unavailable"
              tone="unknown"
            />
          </header>
          <ApprovalReferences
            approvals={approvals}
            page={approvalPage}
            partial={partial(approvalPage)}
            loading={approvalsQuery.isLoading && !approvalPage}
            error={approvalsQuery.isError}
            onRetry={() => void refresh()}
            onPageChange={setApprovalOffset}
          />
          <DataUnavailable
            title="Approval details and expiration unavailable"
            detail="The v1 approval projection does not include request context, requester, reviewer, decision, expiry or binding details. A reference record cannot be treated as pending or actionable."
          />
          <DataUnavailable
            title="Approval and rejection unavailable"
            detail="Devin's approval contract requires human reviewers, assigned-reviewer authorization, self-approval prevention, expiry and request binding. The published Gateway API exposes GET /approvals only; this UI has no decision buttons."
          />
          <DataUnavailable
            title="Approval decision history unavailable"
            detail="GET /audit and GET /approvals expose references only. No decision history or subject-specific approval route is published."
          />
        </section>
        <section className="zt-panel" aria-labelledby="zt-sessions-title">
          <header>
            <div>
              <h2 id="zt-sessions-title">Session verification</h2>
              <p>
                Stored agent session metadata, separate from the signed-in human
                browser session
              </p>
            </div>
            <StatusIndicator
              label={
                sessionPage ? "Metadata available" : "Awaiting session records"
              }
              tone={sessionPage ? "info" : "unknown"}
            />
          </header>
          {sessionsQuery.isLoading && !sessionPage ? (
            <LoadingSkeleton lines={3} />
          ) : sessionsQuery.isError && !sessionPage ? (
            <ErrorState
              title="Session metadata unavailable"
              description="The Gateway session collection could not be loaded."
              retry={() => void refresh()}
            />
          ) : (
            <>
              <DataTable
                caption="Stored agent session reference metadata"
                columns={[
                  {
                    key: "session_ref",
                    header: "Session reference",
                    render: (session: SessionRecord) => (
                      <code className="zt-reference">
                        {session.session_ref}
                      </code>
                    ),
                  },
                  {
                    key: "agent_id",
                    header: "Agent record",
                    render: (session: SessionRecord) => (
                      <code className="zt-reference">{session.agent_id}</code>
                    ),
                  },
                  {
                    key: "created_at",
                    header: "Created (UTC)",
                    render: (session: SessionRecord) =>
                      utcTime(session.created_at),
                  },
                ]}
                rows={sessions}
                getRowId={(session) => session.id}
                empty={
                  <EmptyState
                    title="No session records returned"
                    description="The successful API response returned no session metadata."
                  />
                }
              />
              {sessionPage && (
                <Pagination
                  offset={sessionPage.offset}
                  limit={sessionPage.limit}
                  hasMore={sessionPage.has_more}
                  onOffsetChange={setSessionOffset}
                  label="Session metadata"
                />
              )}
              <p className="zt-source-note">
                GET /api/v1/sessions has no lifecycle status, expiry, validation
                result or revocation history.
              </p>
            </>
          )}
        </section>
      </div>

      <div className="zt-management-grid">
        <section className="zt-panel" aria-labelledby="zt-audit-title">
          <header>
            <div>
              <h2 id="zt-audit-title">Policy evaluation and audit history</h2>
              <p>
                Audit reference metadata does not contain policy outcomes or
                explanations
              </p>
            </div>
            <StatusIndicator
              label={
                auditPage
                  ? partial(auditPage)
                    ? "Partial audit page"
                    : "Audit page loaded"
                  : "Unavailable"
              }
              tone={auditPage ? "info" : "unknown"}
            />
          </header>
          {auditsQuery.isLoading && !auditPage ? (
            <LoadingSkeleton lines={3} />
          ) : auditsQuery.isError && !auditPage ? (
            <ErrorState
              title="Audit references unavailable"
              description="The organization-scoped audit collection could not be loaded."
              retry={() => void refresh()}
            />
          ) : (
            <>
              <DataTable
                caption="Audit and event reference metadata"
                columns={[
                  {
                    key: "created_at",
                    header: "Recorded (UTC)",
                    render: (audit: AuditRecord) => utcTime(audit.created_at),
                  },
                  {
                    key: "audit_ref",
                    header: "Audit reference",
                    render: (audit: AuditRecord) => (
                      <code className="zt-reference">{audit.audit_ref}</code>
                    ),
                  },
                  {
                    key: "event_id",
                    header: "Event reference",
                    render: (audit: AuditRecord) => (
                      <code className="zt-reference">{audit.event_id}</code>
                    ),
                  },
                ]}
                rows={auditRecords}
                getRowId={(audit) => audit.id}
                empty={
                  <EmptyState
                    title="No audit references returned"
                    description="The successful API response returned no audit metadata."
                  />
                }
              />
              {auditPage && (
                <Pagination
                  offset={auditPage.offset}
                  limit={auditPage.limit}
                  hasMore={auditPage.has_more}
                  onOffsetChange={setAuditOffset}
                  label="Audit references"
                />
              )}
              <p className="zt-source-note">
                This view does not verify audit integrity or infer a policy
                evaluation decision.
              </p>
            </>
          )}
        </section>
        <div className="zt-unavailable-stack">
          <DataUnavailable
            title="Policy evaluation explanations unavailable"
            detail="Authorization events include outcome kinds and references, but no reason codes, matched rules, policy hash or attribute explanation endpoint is published."
          />
          <DataUnavailable
            title="Policy simulation unavailable"
            detail="No policy simulation route or evaluation interface is published. The frontend does not expose a mock simulator."
          />
        </div>
      </div>

      <footer className="zt-footer">
        <div>
          <Activity size={14} aria-hidden="true" />{" "}
          <span>
            Authorization decisions come from recorded Gateway event kinds.
          </span>
        </div>
        <span>
          Risk predictions are evidence only and never substitute for
          authorization.
        </span>
        <a href="/threat-monitoring">
          Open event monitor <ArrowUpRight size={13} aria-hidden="true" />
        </a>
      </footer>
    </div>
  );
}
