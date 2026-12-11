"use client";

import Link from "next/link";
import { ArrowLeft, Bot, Shield } from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { useAgent } from "@/hooks/use-gateway-queries";
import { AgentStatusIndicator } from "@/components/security/indicators";
import {
  Card,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  MetadataViewer,
  StatusIndicator,
  Tabs,
} from "@/components/ui";
import { DataUnavailable } from "@/components/dashboard/dashboard-visuals";
import type { AgentRecord } from "@/components/dashboard/metrics";

function DetailsUnavailable({
  title,
  detail,
}: {
  title: string;
  detail: string;
}) {
  return (
    <Card title={title}>
      <DataUnavailable title={`${title} unavailable`} detail={detail} />
    </Card>
  );
}

function AgentOverview({
  agent,
  organizationId,
}: {
  agent: AgentRecord;
  organizationId: string;
}) {
  return (
    <div className="am-detail-grid">
      <Card
        title="Registry identity"
        description="Metadata returned by the organization-scoped Gateway registry."
      >
        <MetadataViewer
          title="Agent record"
          values={{
            agent_ref: agent.agent_ref,
            record_id: agent.id,
            registered_at_utc: agent.created_at,
            verified_organization_id: organizationId,
          }}
        />
      </Card>
      <Card
        title="Lifecycle status"
        description="Devin lifecycle vocabulary: REGISTERED, ACTIVE, SUSPENDED, REVOKED and EXPIRED."
      >
        <div className="am-detail-status">
          <AgentStatusIndicator status="unknown" />
          <p>
            The published Agent schema contains no lifecycle field, so the
            current state cannot be determined from this response.
          </p>
        </div>
      </Card>
      <DetailsUnavailable
        title="Ownership and resource associations"
        detail="The v1 Agent projection includes only id, agent_ref and created_at. Owner references and resource associations are not returned by GET /agents."
      />
      <DetailsUnavailable
        title="Suspension request"
        detail="Devin's internal identity contract requires agents.lifecycle authorization and human-only suspension. No Gateway lifecycle request or human approval endpoint is published, so this page cannot submit a request."
      />
      <DetailsUnavailable
        title="Revocation request"
        detail="No browser-facing agent revocation route is published. Revocation requires verified backend authorization and its owner-managed audit workflow; no frontend-only state change is offered."
      />
    </div>
  );
}

export function AgentDetailPage({ agentId }: { agentId: string }) {
  const { state } = useSession();
  const verifiedSession =
    state.status === "authenticated" ? state.session : null;
  const serverSession = verifiedSession?.source === "server";
  const organizationId =
    verifiedSession?.source === "server"
      ? verifiedSession.activeOrganizationId
      : "";
  const query = useAgent(agentId);
  const page = query.data?.data;
  const agent = page?.items[0];
  const invalidId =
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      agentId,
    );
  const registeredDate = agent
    ? new Date(agent.created_at)
        .toISOString()
        .replace("T", " ")
        .replace(".000Z", " UTC")
    : "Unavailable";

  if (!serverSession)
    return (
      <div className="agent-management" id="agent-detail-main">
        <Link className="am-back-link" href="/agent-management">
          <ArrowLeft size={14} /> Agent inventory
        </Link>
        <DataUnavailable
          detail={
            state.session?.source === "development-mock"
              ? "Development mock identity cannot query protected agent records."
              : "A server-verified session is required to view this organization-scoped agent record."
          }
        />
      </div>
    );

  return (
    <div className="agent-management" id="agent-detail-main">
      <Link className="am-back-link" href="/agent-management">
        <ArrowLeft size={14} /> Agent inventory
      </Link>
      <header className="am-header am-detail-header">
        <div>
          <p className="am-eyebrow">
            <Bot size={14} aria-hidden="true" /> AGENT IDENTITY /
            ORGANIZATION-SCOPED RECORD
          </p>
          <h1>Agent detail</h1>
          <p>
            Review only the identity metadata and security context exposed by
            the current Gateway contracts.
          </p>
        </div>
        <StatusIndicator
          label="Read-only contract view"
          tone="info"
          icon={<Shield size={13} />}
        />
      </header>

      {invalidId ? (
        <EmptyState
          title="Invalid agent record identifier"
          description="Agent detail routes use the UUID record id returned by GET /api/v1/agents."
        />
      ) : query.isLoading && !page ? (
        <LoadingSkeleton lines={5} />
      ) : query.isError && !page ? (
        <ErrorState
          title="Agent record unavailable"
          description="The Gateway could not return this agent record for the verified organization."
        />
      ) : !agent ? (
        <EmptyState
          title="Agent record not found"
          description="No matching agent record was returned. The record may not exist or may be outside the active organization."
        />
      ) : (
        <>
          <section
            className="am-detail-summary"
            aria-label="Agent record summary"
          >
            <div className="am-detail-identity">
              <span className="am-agent-avatar">
                <Bot size={20} aria-hidden="true" />
              </span>
              <div>
                <strong>{agent.agent_ref}</strong>
                <small>Record ID {agent.id}</small>
              </div>
            </div>
            <div className="am-detail-summary-status">
              <AgentStatusIndicator status="unknown" />
              <span>Registered {registeredDate}</span>
            </div>
          </section>
          <Tabs
            defaultValue="overview"
            tabs={[
              {
                value: "overview",
                label: "Overview",
                content: (
                  <AgentOverview
                    agent={agent}
                    organizationId={organizationId}
                  />
                ),
              },
              {
                value: "identity",
                label: "Identity",
                content: (
                  <Card title="Agent identity">
                    <MetadataViewer
                      title="Gateway Agent record"
                      values={{
                        agent_ref: agent.agent_ref,
                        record_id: agent.id,
                        created_at_utc: agent.created_at,
                        organization_id: organizationId,
                      }}
                    />
                    <p className="am-contract-copy">
                      The REST identity is a reference projection. Devin's
                      internal registry contract defines additional ownership
                      and lifecycle attributes, but they are not connected to
                      this HTTP response.
                    </p>
                  </Card>
                ),
              },
              {
                value: "capabilities",
                label: "Capabilities",
                content: (
                  <DetailsUnavailable
                    title="Declared capabilities"
                    detail="Devin's internal AgentDraft supports capability declarations, but the Gateway Agent response has no capabilities field and no Agent detail endpoint is published."
                  />
                ),
              },
              {
                value: "permissions",
                label: "Permissions",
                content: (
                  <DetailsUnavailable
                    title="Agent permissions"
                    detail="The Gateway Agent response has no permission grants. Roles and permissions from the current browser session belong to the signed-in human operator and are not agent permissions. No frontend permission changes are offered."
                  />
                ),
              },
              {
                value: "sessions",
                label: "Sessions",
                content: (
                  <DetailsUnavailable
                    title="Agent session history"
                    detail="GET /sessions returns session metadata but its collection filter supports only the session record id, not agent_id. No per-agent session history operation is published."
                  />
                ),
              },
              {
                value: "behavior",
                label: "Behavior",
                content: (
                  <DetailsUnavailable
                    title="Behavior assessment summary"
                    detail="The Gateway exposes POST /behavior for evidence-referenced submission only; it has no agent behavior history or summary read operation. This page does not submit assessments."
                  />
                ),
              },
              {
                value: "risk",
                label: "Risk",
                content: (
                  <DetailsUnavailable
                    title="Risk assessment summary"
                    detail="Risk reports can be listed or fetched by assessment id, but v1 has no agent_ref filter or agent-scoped risk summary endpoint. No organization-wide report scan is used to infer this agent's risk."
                  />
                ),
              },
              {
                value: "tool-activity",
                label: "Tool activity",
                content: (
                  <DetailsUnavailable
                    title="Tool activity and associations"
                    detail="The MCP operation is a POST review interface, not tool history. The event and MCP contracts do not expose an agent-scoped tool activity query or tool association list."
                  />
                ),
              },
              {
                value: "audit",
                label: "Audit history",
                content: (
                  <DetailsUnavailable
                    title="Agent lifecycle audit history"
                    detail="GET /audit returns reference metadata with no agent subject filter, and the Agent REST projection exposes no lifecycle event references. No per-agent audit history is available."
                  />
                ),
              },
            ]}
          />
          <div className="am-integrity-note">
            <Shield size={14} aria-hidden="true" />
            <span>
              All lifecycle and permission decisions remain
              server-authoritative. This frontend presents no client-side grants
              or state-changing agent actions.
            </span>
          </div>
        </>
      )}
    </div>
  );
}
