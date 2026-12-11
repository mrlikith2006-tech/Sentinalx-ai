"use client";

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  ArrowRight,
  ClipboardCheck,
  FileCheck2,
  Fingerprint,
  Scale,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { ToolReviewRequestSchema } from "@/lib/api/schemas";
import { gatewayServices } from "@/services/gateway-api";
import {
  Button,
  Card,
  ErrorState,
  Input,
  MetricCard,
  NotificationMessage,
  StatusIndicator,
} from "@/components/ui";
import { McpPreviewPanel } from "./mcp-preview";
import type { McpPreview } from "./mcp-types";
import "./mcp-security.css";

const stages = [
  {
    label: "Identity verification",
    description: "Verify the caller and organization.",
    icon: Fingerprint,
  },
  {
    label: "Schema validation",
    description: "Check tool state and limits, then validate arguments.",
    icon: FileCheck2,
  },
  {
    label: "Authorization",
    description: "Check the scoped tool permission for the agent.",
    icon: ShieldCheck,
  },
  {
    label: "Human approval",
    description: "Stop for independent review when required.",
    icon: Scale,
  },
  {
    label: "Approved processing",
    description: "Use the authorized executor within its limits.",
    icon: Workflow,
  },
  {
    label: "Response validation",
    description: "Check response size and any configured output schema.",
    icon: ClipboardCheck,
  },
  {
    label: "Audit event",
    description: "Record outcome metadata and reason codes.",
    icon: FileCheck2,
  },
];

function Lifecycle() {
  return (
    <Card
      title="Approved tool request lifecycle"
      description="The Gateway checks each request in order. Denied requests stop early. An approval request can be recorded before processing occurs."
    >
      <ol className="mcp-lifecycle" aria-label="MCP request checks in order">
        {stages.map(({ label, description, icon: Icon }, index) => (
          <li key={label}>
            <Icon size={19} aria-hidden="true" />
            <strong>{label}</strong>
            <span>{description}</span>
            {index < stages.length - 1 && (
              <ArrowRight className="mcp-arrow" size={14} aria-hidden="true" />
            )}
          </li>
        ))}
      </ol>
    </Card>
  );
}

function ReviewRequest() {
  const [validation, setValidation] = useState("");
  const review = useMutation({
    mutationFn: (body: (typeof ToolReviewRequestSchema)["_output"]) =>
      gatewayServices.mcp.review(body),
    retry: false,
    gcTime: 0,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (review.isPending) return;
    review.reset();
    const fields = new FormData(event.currentTarget);
    const parsed = ToolReviewRequestSchema.safeParse({
      tool_ref: String(fields.get("tool_ref") ?? "").trim(),
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
    });
    setValidation(
      parsed.success ? "" : "Enter a valid UUID for each reference.",
    );
    if (parsed.success) review.mutate(parsed.data);
  }

  const error = review.error instanceof ApiError ? review.error : null;
  return (
    <Card
      title="Submit tool review"
      description="Send reference IDs from your organization. The Gateway requires mcp.submit. An accepted receipt records submission only."
    >
      <form className="mcp-controls" onSubmit={submit}>
        <Input
          label="Tool reference UUID"
          name="tool_ref"
          autoComplete="off"
          required
          disabled={review.isPending}
        />
        <Input
          label="Evidence reference UUID"
          name="evidence_ref"
          autoComplete="off"
          required
          disabled={review.isPending}
        />
        <Button
          type="submit"
          loading={review.isPending}
          disabled={review.isPending}
        >
          Submit for review
        </Button>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {review.isError && (
        <ErrorState
          title="Tool review was not accepted"
          description={
            error?.status === 501
              ? "The Gateway has not connected the MCP review service."
              : (error?.userMessage ?? "The request could not be completed.")
          }
          requestId={error?.requestId}
        />
      )}
      {review.data && (
        <NotificationMessage
          title={
            review.data.source === "development-mock"
              ? "Mock review receipt"
              : "Review request accepted"
          }
        >
          Operation <code>{review.data.data.operation_id}</code>. Review status
          and results are unavailable through the current contract.
        </NotificationMessage>
      )}
    </Card>
  );
}

export function McpSecurityDashboard({ preview }: { preview?: McpPreview }) {
  const { state } = useSession();
  const [showPreview, setShowPreview] = useState(false);
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="mcp-stack">
      <header>
        <h1>MCP Security</h1>
        <p>
          Review tool eligibility, scoped authorization, and the safeguards that
          apply to MCP requests.
        </p>
      </header>
      <section className="mcp-grid" aria-label="Organization MCP overview">
        <MetricCard
          label="Registered MCP servers"
          value="Unavailable"
          detail="Server inventory is not published."
        />
        <MetricCard
          label="Active tools"
          value="Unavailable"
          detail="The Gateway does not expose tool registry reads."
        />
        <MetricCard
          label="Invocation telemetry"
          value="Unavailable"
          detail="Organization invocation history is not published."
        />
        <MetricCard
          label="MCP service availability"
          value="Unavailable"
          detail="No MCP health endpoint is published."
        />
      </section>
      <Lifecycle />
      <div className="mcp-grid">
        <Card
          title="Registry, permissions and history"
          action={<StatusIndicator label="Unavailable" tone="unknown" />}
        >
          <p>
            The public contract exposes no organization reads for tool metadata,
            agent-to-tool decisions, response validation, resource usage,
            lifecycle events, or invocation latency and errors.
          </p>
          <p>
            The generic security event feed does not identify MCP event types.
          </p>
        </Card>
        <Card
          title="Registry administration"
          action={<StatusIndicator label="Unavailable" tone="unknown" />}
        >
          <p>
            Registration, activation, suspension, reinstatement, and revocation
            need independently authorized registry endpoints. Those interfaces
            are internal to Devin’s service.
          </p>
          <p>
            Approval enforcement belongs to the Gateway. This page can submit a
            review reference through the published route.
          </p>
        </Card>
      </div>
      {session ? (
        <ReviewRequest
          key={`${session.sessionId}:${session.activeOrganizationId}`}
        />
      ) : (
        <Card title="Submit tool review">
          <p>
            A server-verified session is required to submit organization
            references.
          </p>
        </Card>
      )}
      {preview && (
        <section className="mcp-stack" aria-label="Development preview">
          <div>
            <Button
              variant="secondary"
              aria-expanded={showPreview}
              onClick={() => setShowPreview((value) => !value)}
            >
              {showPreview
                ? "Hide synthetic preview"
                : "Open synthetic preview"}
            </Button>
          </div>
          {showPreview && <McpPreviewPanel data={preview} />}
        </section>
      )}
    </div>
  );
}
