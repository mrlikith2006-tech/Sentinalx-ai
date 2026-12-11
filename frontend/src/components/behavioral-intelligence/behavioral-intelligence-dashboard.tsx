"use client";

import { useMemo, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Bot,
  BrainCircuit,
  Clock3,
  GitCompareArrows,
  Info,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  Waves,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { useAgents } from "@/hooks/use-gateway-queries";
import { gatewayServices } from "@/services/gateway-api";
import { ApiError } from "@/lib/api/api-error";
import { DataUnavailable } from "@/components/dashboard/dashboard-visuals";
import {
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  MetricCard,
  NotificationMessage,
  Pagination,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import type { AgentRecord } from "@/components/dashboard/metrics";

const PAGE_SIZE = 50;
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function unavailable(title: string, detail: string) {
  return (
    <Card title={title}>
      <DataUnavailable detail={detail} />
    </Card>
  );
}

function ProfileTable({
  agents,
  loading,
  error,
  onRetry,
}: {
  agents: readonly AgentRecord[];
  loading: boolean;
  error: boolean;
  onRetry(): void;
}) {
  const columns: readonly DataColumn<AgentRecord>[] = [
    {
      key: "agent_ref",
      header: "Agent reference",
      render: (agent) => <code className="bi-ref">{agent.agent_ref}</code>,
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
    {
      key: "baseline",
      header: "Baseline",
      render: () => <StatusIndicator label="Not exposed" tone="unknown" />,
    },
    {
      key: "profile",
      header: "Behavioral profile",
      render: () => <span className="bi-unavailable">Unavailable</span>,
    },
    {
      key: "observations",
      header: "Observations",
      render: () => <span className="bi-unavailable">Not reported</span>,
    },
  ];

  if (loading && !agents.length) return <LoadingSkeleton lines={5} />;
  if (error && !agents.length)
    return (
      <ErrorState
        title="Agent references unavailable"
        description="The Gateway agent inventory could not be loaded for the verified organization."
        retry={onRetry}
      />
    );
  return (
    <DataTable
      caption="Organization-scoped agent references and behavioral profile availability"
      columns={columns}
      rows={agents}
      getRowId={(agent) => agent.id}
      empty={
        <EmptyState
          title="No agent references returned"
          description="The successful agent inventory response contains no records on this page."
        />
      }
    />
  );
}

function AssessmentRequest({
  agents,
  serverSession,
}: {
  agents: readonly AgentRecord[];
  serverSession: boolean;
}) {
  const [agentRef, setAgentRef] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [validation, setValidation] = useState("");
  const mutation = useMutation({
    mutationFn: (body: { evidence_ref: string; agent_ref: string }) =>
      gatewayServices.behavioralIntelligence.analyze(body),
    retry: false,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidation("");
    if (!serverSession) {
      setValidation(
        "A server-verified session is required. Development mock identity cannot submit assessments.",
      );
      return;
    }
    if (!UUID_PATTERN.test(agentRef) || !UUID_PATTERN.test(evidenceRef)) {
      setValidation(
        "Select an agent and provide a valid evidence reference UUID.",
      );
      return;
    }
    if (!agents.some((agent) => agent.agent_ref === agentRef)) {
      setValidation(
        "Choose an agent reference from the verified organization inventory.",
      );
      return;
    }
    mutation.mutate({ evidence_ref: evidenceRef, agent_ref: agentRef });
  }

  return (
    <Card
      title="Request an assessment"
      description="POST /api/v1/behavior · accepts references only"
    >
      <p className="bi-form-intro">
        This operation submits an existing evidence reference to the ML owner
        adapter. The Gateway response confirms acceptance only; it contains no
        score, explanation, profile or completion status.
      </p>
      {!serverSession && (
        <div className="bi-warning" role="status">
          <Info size={15} aria-hidden="true" />
          Assessment requests are disabled without a verified server session.
        </div>
      )}
      <form className="bi-assessment-form" onSubmit={submit}>
        <label className="bi-field">
          <span>Agent reference</span>
          <select
            value={agentRef}
            onChange={(event) => setAgentRef(event.target.value)}
            disabled={!serverSession || !agents.length}
            required
          >
            <option value="">Select an organization agent</option>
            {agents.map((agent) => (
              <option key={agent.id} value={agent.agent_ref}>
                {agent.agent_ref}
              </option>
            ))}
          </select>
        </label>
        <Input
          label="Evidence reference UUID"
          value={evidenceRef}
          onChange={(event) => setEvidenceRef(event.target.value)}
          placeholder="Existing, authorized evidence reference"
          autoComplete="off"
          disabled={!serverSession}
          aria-describedby="bi-evidence-help"
        />
        <p id="bi-evidence-help" className="bi-help">
          Use an opaque reference already authorized for this organization. Do
          not enter prompts, credentials, personal data or raw evidence.
        </p>
        {validation && (
          <p className="bi-form-error" role="alert">
            {validation}
          </p>
        )}
        {mutation.isError && (
          <ErrorState
            title="Assessment request was not accepted"
            description={`${mutation.error instanceof ApiError ? mutation.error.userMessage : "The request could not be completed."}${mutation.error instanceof ApiError ? ` Error: ${mutation.error.code}.${mutation.error.requestId ? ` Request ID: ${mutation.error.requestId}.` : ""}` : ""} No automatic retry was made.`}
          />
        )}
        {mutation.data && (
          <NotificationMessage
            title="Request accepted · result unavailable"
            tone="info"
          >
            Operation reference <code>{mutation.data.data.operation_id}</code>.
            Status: accepted. The contract publishes no polling or result
            retrieval endpoint; do not interpret acceptance as an assessment
            finding.
          </NotificationMessage>
        )}
        <Button
          type="submit"
          disabled={!serverSession || !agents.length || mutation.isPending}
          loading={mutation.isPending}
          leadingIcon={<ScanSearch size={15} aria-hidden="true" />}
        >
          Submit behavioral assessment
        </Button>
      </form>
    </Card>
  );
}

export function BehavioralIntelligenceDashboard() {
  const { state } = useSession();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const [offset, setOffset] = useState(0);
  const agentsQuery = useAgents({
    limit: PAGE_SIZE,
    offset,
    sort: "-created_at",
  });
  const agentPage = agentsQuery.data?.data;
  const agents = useMemo(() => agentPage?.items ?? [], [agentPage]);
  const countLabel = !serverSession
    ? "Unavailable"
    : agentsQuery.isLoading && !agentPage
      ? "Loading"
      : agentPage
        ? `${agentPage.items.length}${agentPage.has_more ? "+" : ""}`
        : "Unavailable";

  return (
    <div className="behavior-intelligence" id="behavioral-intelligence-main">
      <header className="bi-header">
        <div>
          <p className="bi-eyebrow">
            <Activity size={14} aria-hidden="true" /> ML INTELLIGENCE /
            BEHAVIORAL ANALYSIS
          </p>
          <h1>Behavioral intelligence</h1>
          <p>
            Review advisory behavioral analysis interfaces for AI agents.
            Statistical deviation is uncertain evidence and does not establish
            intent, authorize access or prove malicious activity.
          </p>
        </div>
        <StatusIndicator
          label="Advisory · no enforcement"
          tone="info"
          icon={<ShieldCheck size={13} />}
        />
      </header>

      {state.session?.source === "development-mock" && (
        <div className="bi-source-banner" role="status">
          DEVELOPMENT MOCK IDENTITY · protected agent data and assessment
          requests are not available.
        </div>
      )}
      {!serverSession && state.session?.source !== "development-mock" && (
        <div className="bi-source-banner" role="status">
          A server-verified session is required to load organization-scoped
          agent references or submit an assessment request.
        </div>
      )}
      {agentsQuery.data && (
        <div className="bi-source-banner bi-source-neutral" role="status">
          {agentsQuery.data.source === "development-mock"
            ? "Development API mock · not agent registry evidence."
            : "Gateway agent metadata · the response contains identity references only, not behavioral telemetry or profile results."}
        </div>
      )}

      <section
        className="bi-metrics"
        aria-label="Behavioral intelligence overview"
      >
        <MetricCard
          label="Agent references loaded"
          value={countLabel}
          detail={
            agentPage?.has_more
              ? "More references are available on later pages."
              : "Current agent inventory page."
          }
          icon={<Bot size={16} />}
        />
        <MetricCard
          label="Behavioral profiles"
          value="Unavailable"
          detail="No profile inventory endpoint is published."
          icon={<BrainCircuit size={16} />}
        />
        <MetricCard
          label="Baseline coverage"
          value="Unavailable"
          detail="Baseline identifiers and observation counts are not exposed."
          icon={<Waves size={16} />}
        />
        <MetricCard
          label="Assessment freshness"
          value="Unavailable"
          detail="No behavioral result timestamp is returned by v1."
          icon={<Clock3 size={16} />}
        />
      </section>

      <section className="bi-advisory" aria-label="Interpretation guidance">
        <AlertTriangle size={17} aria-hidden="true" />
        <p>
          <strong>Interpret deviations cautiously.</strong> A change from an
          established baseline can reflect normal workload variation, cold-start
          conditions, missing telemetry or model uncertainty. This dashboard
          does not infer sensitive personal characteristics and does not label
          agents as malicious.
        </p>
      </section>

      <div className="bi-layout">
        <div className="bi-primary-column">
          <Card
            title="Agent behavioral profiles"
            description="Agent references from GET /api/v1/agents · profile fields are not part of the Gateway contract"
            action={
              <Button
                variant="secondary"
                size="sm"
                leadingIcon={<RefreshCw size={14} />}
                onClick={() => void agentsQuery.refetch()}
              >
                Refresh
              </Button>
            }
          >
            <ProfileTable
              agents={agents}
              loading={agentsQuery.isLoading}
              error={agentsQuery.isError}
              onRetry={() => void agentsQuery.refetch()}
            />
            {agentPage && (
              <Pagination
                offset={agentPage.offset}
                limit={agentPage.limit}
                hasMore={agentPage.has_more}
                onOffsetChange={setOffset}
                label="Agent references"
              />
            )}
          </Card>

          <section
            className="bi-viz-grid"
            aria-label="Behavioral visualizations"
          >
            {unavailable(
              "Behavioral fingerprint",
              "No fingerprint or profile detail read endpoint exists in Gateway v1. Radar values would be synthetic without an owner-provided profile payload.",
            )}
            {unavailable(
              "Historical activity and request frequency",
              "Behavioral time-series observations and request counts are not included in the current REST or WebSocket event contracts.",
            )}
            {unavailable(
              "Approved tool usage",
              "No per-agent tool activity or approved-tool distribution is exposed by the Gateway contract.",
            )}
            {unavailable(
              "Session behavior and resource utilization",
              "Session metadata provides references and registration timestamps only; behavior windows and resource measurements are unavailable.",
            )}
            {unavailable(
              "Behavioral deviation timeline",
              "Behavior signals are not persisted in a queryable collection. Generic security events cannot be safely interpreted as behavioral deviations.",
            )}
            {unavailable(
              "Anomaly score and confidence",
              "The /behavior request returns an accepted operation reference, not assessment scores or confidence. No values are inferred from request acceptance.",
            )}
            {unavailable(
              "Feature contributions and baseline comparison",
              "The published API returns no contributing features, baseline values, cold-start state or comparison series.",
            )}
            {unavailable(
              "Profile versions and model references",
              "No behavioral profile or assessment response contains a profile version or associated model version. General model metadata is not mapped to behavior results.",
            )}
          </section>

          {unavailable(
            "Agent comparison",
            "The agent registry exposes identity references only. No behavioral profiles or comparable metric endpoints are available, so comparison is not meaningful yet.",
          )}
        </div>

        <aside
          className="bi-side-column"
          aria-label="Assessment and contract details"
        >
          <AssessmentRequest agents={agents} serverSession={serverSession} />
          <Card
            title="Assessment evidence contract"
            description="Owner operation · advisory output"
          >
            <dl className="bi-contract-list">
              <div>
                <dt>Request</dt>
                <dd>evidence_ref + agent_ref (UUIDs)</dd>
              </div>
              <div>
                <dt>Response</dt>
                <dd>operation_id + accepted status</dd>
              </div>
              <div>
                <dt>Result retrieval</dt>
                <dd>Not published in Gateway v1</dd>
              </div>
              <div>
                <dt>Authorization effect</dt>
                <dd>None · assessment cannot grant or deny access</dd>
              </div>
              <div>
                <dt>Retries</dt>
                <dd>Disabled for state-changing submission</dd>
              </div>
            </dl>
            <p className="bi-limitation">
              <Info size={14} aria-hidden="true" />
              Standalone behavioral profiling is documented as incomplete in the
              ML owner handoff. Acceptance does not confirm that the operation
              completed or that an ML adapter is installed.
            </p>
          </Card>
          <Card
            title="History and export"
            description="Historical reports are available only when an owner endpoint returns persisted assessment data."
          >
            <p className="bi-muted">
              Gateway v1 does not publish behavioral result history, profile
              version history, or a behavioral report export endpoint.
            </p>
            <Button variant="secondary" size="sm" disabled aria-disabled="true">
              Export unavailable
            </Button>
          </Card>
          <Card title="Data handling">
            <ul className="bi-handling-list">
              <li>Use opaque, organization-authorized references only.</li>
              <li>Never submit raw prompts, credentials or personal data.</li>
              <li>
                Do not infer behavior about real people or sensitive traits.
              </li>
              <li>
                Keep deviation, confidence and authorization decisions distinct.
              </li>
            </ul>
          </Card>
        </aside>
      </div>
      <footer className="bi-footer">
        <GitCompareArrows size={14} aria-hidden="true" />
        <span>
          Contract scope: GET /api/v1/agents and POST /api/v1/behavior. The
          current v1 behavioral operation accepts evidence references and
          returns a service receipt only.
        </span>
      </footer>
    </div>
  );
}
