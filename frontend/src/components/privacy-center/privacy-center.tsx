"use client";

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Button,
  Card,
  ErrorState,
  Input,
  NotificationMessage,
  StatusIndicator,
} from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { PrivacyRequestSchema } from "@/lib/api/schemas";
import { gatewayServices } from "@/services/gateway-api";
import { PrivacyEvents, PrivacyRiskTrend } from "./privacy-activity";
import { PrivacyResearch } from "./privacy-research";
import { PrivacyPreviewPanel } from "./privacy-preview";
import type { PrivacyPreview } from "./privacy-preview-types";
import "./privacy-center.css";

function AssessmentRequest() {
  const [validation, setValidation] = useState("");
  const assessment = useMutation({
    mutationFn: (body: Parameters<typeof gatewayServices.privacy.assess>[0]) =>
      gatewayServices.privacy.assess(body),
    retry: false,
    gcTime: 0,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (assessment.isPending) return;
    assessment.reset();
    const fields = new FormData(event.currentTarget);
    const parsed = PrivacyRequestSchema.safeParse({
      policy_ref: String(fields.get("policy_ref") ?? "").trim(),
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
    });
    setValidation(
      parsed.success ? "" : "Enter a valid UUID for each reference.",
    );
    if (parsed.success) assessment.mutate(parsed.data);
  }

  const error = assessment.error instanceof ApiError ? assessment.error : null;
  return (
    <Card
      title="Request a privacy assessment"
      description="Use policy and evidence references issued for your organization. The Gateway checks privacy.submit."
    >
      <form className="privacy-grid privacy-form" onSubmit={submit}>
        <Input
          name="policy_ref"
          label="Policy reference UUID"
          autoComplete="off"
          required
          disabled={assessment.isPending}
        />
        <Input
          name="evidence_ref"
          label="Evidence reference UUID"
          autoComplete="off"
          required
          disabled={assessment.isPending}
        />
        <Button
          type="submit"
          loading={assessment.isPending}
          disabled={assessment.isPending}
        >
          Submit references
        </Button>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {assessment.isError && (
        <ErrorState
          title="Privacy assessment request failed"
          description={
            error?.status === 501
              ? "The Gateway has yet to connect the privacy assessment service."
              : (error?.userMessage ?? "The request could not be completed.")
          }
          requestId={error?.requestId}
        />
      )}
      {assessment.data && (
        <NotificationMessage
          title={
            assessment.data.source === "development-mock"
              ? "Mock privacy receipt"
              : "Privacy assessment submitted"
          }
        >
          Operation <code>{assessment.data.data.operation_id}</code>. The
          receipt confirms submission only. Outcome and review status are
          unavailable.
        </NotificationMessage>
      )}
    </Card>
  );
}

export function PrivacyCenter({ preview }: { preview?: PrivacyPreview }) {
  const { state } = useSession();
  const [showPreview, setShowPreview] = useState(false);
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="privacy-stack">
      <header>
        <h1>Privacy Center</h1>
        <p>
          Review privacy assessment evidence, redaction quality, and data
          governance using metadata and aggregate research measurements.
        </p>
      </header>
      {session ? (
        <div
          className="privacy-stack"
          key={`${session.sessionId}:${session.activeOrganizationId}`}
        >
          <PrivacyEvents />
          <PrivacyRiskTrend />
          <AssessmentRequest />
        </div>
      ) : (
        <Card title="Organization privacy activity">
          <p>
            Event history, risk observations, and assessment submission require
            a server-verified session.
          </p>
        </Card>
      )}
      <div className="privacy-grid">
        <Card
          title="Detection, classification and redaction"
          action={<StatusIndicator label="Unavailable" tone="unknown" />}
        >
          <p>
            The Gateway does not publish assessment results, entity counts,
            redaction reports, multimodal findings, or review explanations for
            organization records.
          </p>
        </Card>
        <Card
          title="Data governance and retention"
          action={<StatusIndicator label="Unavailable" tone="unknown" />}
        >
          <p>
            Organization policy versions, record expiration, exceptions, and
            privacy incident reports have no published read interfaces.
          </p>
          <p>
            Deletion requests require an independently authorized service
            operation and explicit confirmation. The Gateway does not publish a
            deletion request route.
          </p>
        </Card>
      </div>
      {preview && (
        <div className="privacy-stack">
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
          {showPreview && <PrivacyPreviewPanel data={preview} />}
        </div>
      )}
      <PrivacyResearch />
    </div>
  );
}
