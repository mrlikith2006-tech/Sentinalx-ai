"use client";

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  EmptyState,
  ErrorState,
  Button,
  Card,
  Input,
  LoadingSkeleton,
  MetricCard,
  NotificationMessage,
  Pagination,
  StatusIndicator,
  Timeline,
} from "@/components/ui";
import { DashboardFreshness } from "@/components/dashboard/dashboard-visuals";
import { useSession } from "@/hooks/use-session";
import { useEvents, useQueryFreshness } from "@/hooks/use-gateway-queries";
import { ApiError } from "@/lib/api/api-error";
import { RetrievalRequestSchema } from "@/lib/api/schemas";
import { gatewayServices } from "@/services/gateway-api";
import { RagBenchmarks } from "./rag-benchmarks";
import { RagPreviewPanel } from "./rag-preview";
import type { RagPreview } from "./rag-preview-types";
import "./rag-security.css";

function RetrievalRequest() {
  const [validation, setValidation] = useState("");
  const request = useMutation({
    mutationFn: (body: Parameters<typeof gatewayServices.rag.inspect>[0]) =>
      gatewayServices.rag.inspect(body),
    retry: false,
    gcTime: 0,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.isPending) return;
    request.reset();
    const fields = new FormData(event.currentTarget);
    const result = RetrievalRequestSchema.safeParse({
      collection_ref: String(fields.get("collection_ref") ?? "").trim(),
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
    });
    setValidation(
      result.success ? "" : "Enter a valid UUID for each reference.",
    );
    if (result.success) request.mutate(result.data);
  }

  const error = request.error instanceof ApiError ? request.error : null;
  return (
    <Card
      title="Request a retrieval assessment"
      description="Submit collection and evidence references already issued for your organization. The Gateway checks rag.submit independently."
    >
      <form className="rag-grid rag-form" onSubmit={submit}>
        <Input
          name="collection_ref"
          label="Collection reference UUID"
          autoComplete="off"
          disabled={request.isPending}
          required
        />
        <Input
          name="evidence_ref"
          label="Evidence reference UUID"
          autoComplete="off"
          disabled={request.isPending}
          required
        />
        <Button
          type="submit"
          loading={request.isPending}
          disabled={request.isPending}
        >
          Submit references
        </Button>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {request.isError && (
        <ErrorState
          title="Retrieval assessment request failed"
          description={
            error?.status === 501
              ? "The Gateway has yet to connect the RAG assessment service."
              : (error?.userMessage ?? "The request could not be completed.")
          }
          requestId={error?.requestId}
        />
      )}
      {request.data && (
        <NotificationMessage
          title={
            request.data.source === "development-mock"
              ? "Mock assessment receipt"
              : "Assessment request accepted"
          }
        >
          Operation <code>{request.data.data.operation_id}</code>. The receipt
          confirms submission only. Retrieval permission and assessment results
          are unavailable.
        </NotificationMessage>
      )}
    </Card>
  );
}

const EVENT_PAGE_SIZE = 25;

function KnowledgeEventTimeline() {
  const [offset, setOffset] = useState(0);
  const query = useEvents({
    offset,
    limit: EVENT_PAGE_SIZE,
    sort: "-created_at",
  });
  const freshness = useQueryFreshness(query);
  const page = query.data?.data;
  const items = page?.items.filter((row) => row.producer === "rag") ?? [];
  const dated = items
    .flatMap((row) =>
      row.occurred_at ? [{ ...row, timestamp: row.occurred_at }] : [],
    )
    .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));

  return (
    <Card
      title="Knowledge security event timeline"
      description="RAG-produced events from the current page of the generic Gateway feed. The feed does not provide document or assessment details."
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
          <span className="sr-only">Loading knowledge security events</span>
          <LoadingSkeleton />
        </div>
      )}
      {query.isError && (
        <ErrorState
          title={page ? "Could not refresh events" : "Event feed unavailable"}
          description={
            query.error instanceof ApiError
              ? query.error.userMessage
              : "The Gateway event feed could not be loaded."
          }
        />
      )}
      {page && (
        <>
          <DashboardFreshness
            updatedAt={query.dataUpdatedAt}
            refreshing={query.isFetching}
            stale={freshness.state === "stale" || query.isError}
            source={freshness.source}
          />
          {query.data?.source === "development-mock" && (
            <p>
              Mock event feed. These records do not represent organizational
              findings.
            </p>
          )}
          {dated.length ? (
            <Timeline
              label="RAG-produced Gateway events"
              items={dated.map((row, index) => ({
                id: row.event_id ?? `${row.correlation_id}:${index}`,
                title: row.kind,
                description: `Correlation reference ${row.correlation_id}`,
                timestamp: row.timestamp,
              }))}
            />
          ) : (
            <EmptyState
              title="No dated RAG events on this page"
              description="Other pages may contain records from the RAG producer."
            />
          )}
          {items.length > dated.length && (
            <p>
              {items.length - dated.length} RAG events on this page have no
              occurrence timestamp.
            </p>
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

export function RagSecurityDashboard({ preview }: { preview?: RagPreview }) {
  const { state } = useSession();
  const [showPreview, setShowPreview] = useState(false);
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="rag-stack">
      <header>
        <h1>RAG Security</h1>
        <p>
          Review knowledge provenance, access checks, and evidence for generated
          claims. Similarity, source verification, and claim support answer
          different questions.
        </p>
      </header>
      <section
        className="rag-grid"
        aria-label="Organization RAG security overview"
      >
        <MetricCard
          label="Knowledge repositories"
          value="Unavailable"
          detail="No organization catalog endpoint."
        />
        <MetricCard
          label="Quarantined documents"
          value="Unavailable"
          detail="No document lifecycle endpoint."
        />
        <MetricCard
          label="Retrieval assessments"
          value="Unavailable"
          detail="Assessment submission returns a receipt only."
        />
        <MetricCard
          label="Vector database health"
          value="Unavailable"
          detail="No vector health or collection endpoint."
        />
      </section>
      <div className="rag-grid">
        <Card
          title="Document registration and integrity"
          action={<StatusIndicator tone="unknown" label="Unavailable" />}
        >
          <p>
            Document listing, version history, registration, upload, and
            quarantine management require authorized catalog endpoints. No such
            route is published by the Gateway.
          </p>
        </Card>
        <Card
          title="Trust, citations, and grounding"
          action={<StatusIndicator tone="unknown" label="Unavailable" />}
        >
          <p>
            Source verification, retrieval outcomes, citation reports, and
            grounding results are internal assessments. The Gateway does not
            publish organization reads for these records.
          </p>
        </Card>
      </div>
      {session ? (
        <div
          className="rag-stack"
          key={`${session.sessionId}:${session.activeOrganizationId}`}
        >
          <RetrievalRequest />
          <KnowledgeEventTimeline />
        </div>
      ) : (
        <Card title="Assessment requests and event feed">
          <p>
            Organization requests and events require a server-verified session.
          </p>
        </Card>
      )}
      {preview && (
        <div className="rag-stack">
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
          {showPreview && <RagPreviewPanel data={preview} />}
        </div>
      )}
      <RagBenchmarks />
    </div>
  );
}
