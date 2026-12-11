import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Button,
  Dialog,
  ErrorState,
  LoadingSkeleton,
  Timeline,
} from "@/components/ui";
import type { AuditRecord } from "@/components/zero-trust/types";
import type { DashboardEvent } from "@/components/dashboard/metrics";
import { auditMetadataApi } from "@/services/audit-metadata-api";
import { ApiError } from "@/lib/api/api-error";
import { decisionKind, RELATED_LIMIT, sameId } from "./audit-model";

export const auditTime = (value: string) => (
  <time dateTime={value}>
    {new Date(value).toISOString().replace("T", " ").replace("Z", " UTC")}
  </time>
);
export const auditError = (error: unknown) =>
  error instanceof ApiError
    ? error.userMessage
    : "The Gateway could not load this collection.";
export type AuditScope = readonly ["gateway", "audit-center", string, string];
const reference = (value?: string) =>
  value ? <code>{value}</code> : "Unavailable";

function ApprovalReferences({
  record,
  scope,
}: {
  record: AuditRecord;
  scope: AuditScope;
}) {
  const [load, setLoad] = useState(false);
  const query = useQuery({
    queryKey: [...scope, "approval-references"],
    queryFn: ({ signal }) =>
      auditMetadataApi.approvals.list(
        { limit: RELATED_LIMIT, sort: "-created_at" },
        signal,
      ),
    enabled: load,
  });
  const page =
    !query.isError && query.data?.source === "live"
      ? query.data.data
      : undefined;
  const matches =
    page?.items.filter((item) => sameId(item.event_id, record.event_id)) ?? [];
  return (
    <section aria-label="Human approval references">
      <h3>Human approval references</h3>
      <p>
        Approval metadata is a separate authorized collection. A matching
        reference identifies an approval record. It does not carry the human
        decision.
      </p>
      {!load && (
        <Button variant="secondary" size="sm" onClick={() => setLoad(true)}>
          Look for linked approval references
        </Button>
      )}
      {load && query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Approval references unavailable"
          description={auditError(query.error)}
        />
      )}
      {query.data?.source === "development-mock" && (
        <p>Mock approval metadata is excluded.</p>
      )}
      {page && (
        <>
          {matches.length ? (
            <ul>
              {matches.map((item) => (
                <li key={item.id}>{reference(item.approval_ref)}</li>
              ))}
            </ul>
          ) : (
            <p>
              No reference matched this event in the loaded approval records.
            </p>
          )}
          <p>
            Searched {page.items.length} approval references from one Gateway
            page.{page.has_more ? " Additional records may exist." : ""}
          </p>
        </>
      )}
    </section>
  );
}

function EventDetail({
  record,
  scope,
  sampledEvents,
  sampledStatus,
}: {
  record: AuditRecord;
  scope: AuditScope;
  sampledEvents: DashboardEvent[];
  sampledStatus: string;
}) {
  const query = useQuery({
    queryKey: [...scope, "related-event", record.event_id],
    queryFn: ({ signal }) =>
      auditMetadataApi.events.list({ id: record.event_id, limit: 1 }, signal),
  });
  const event =
    !query.isError && query.data?.source === "live"
      ? query.data.data.items.find(
          (item) =>
            item.event_id &&
            sameId(item.event_id, record.event_id) &&
            sameId(item.organization_id, scope[2]),
        )
      : undefined;
  const outcome = decisionKind(event);
  const isGatewayDecision = Boolean(outcome && event?.producer === "gateway");
  const related = event
    ? [
        event,
        ...sampledEvents.filter(
          (item) =>
            sameId(item.correlation_id, event.correlation_id) &&
            item.event_id &&
            !sameId(item.event_id, record.event_id),
        ),
      ]
        .filter(
          (item): item is DashboardEvent & { occurred_at: string } =>
            item.occurred_at !== undefined,
        )
        .sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at))
    : [];

  return (
    <div className="audit-stack">
      <dl className="audit-facts">
        <div>
          <dt>Audit reference</dt>
          <dd>{reference(record.audit_ref)}</dd>
        </div>
        <div>
          <dt>Stored reference row ID</dt>
          <dd>{reference(record.id)}</dd>
        </div>
        <div>
          <dt>Linked event ID</dt>
          <dd>{reference(record.event_id)}</dd>
        </div>
        <div>
          <dt>Reference created</dt>
          <dd>{auditTime(record.created_at)}</dd>
        </div>
        <div>
          <dt>Organization scope</dt>
          <dd>{reference(scope[2])}</dd>
        </div>
        <div>
          <dt>Audit chain sequence</dt>
          <dd>Unavailable</dd>
        </div>
      </dl>
      <section aria-label="Linked Gateway event">
        <h3>Linked event metadata</h3>
        {query.isPending && <LoadingSkeleton />}
        {query.isError && (
          <ErrorState
            title="Linked event unavailable"
            description={auditError(query.error)}
            retry={() => void query.refetch()}
          />
        )}
        {query.data && !query.isError && !event && (
          <p>No matching event was returned for this organization.</p>
        )}
        {event && (
          <dl className="audit-facts">
            <div>
              <dt>Event kind</dt>
              <dd>{event.kind}</dd>
            </div>
            <div>
              <dt>Event producer</dt>
              <dd>{event.producer}</dd>
            </div>
            <div>
              <dt>Event occurred</dt>
              <dd>
                {event.occurred_at
                  ? auditTime(event.occurred_at)
                  : "Unavailable"}
              </dd>
            </div>
            <div>
              <dt>Correlation ID</dt>
              <dd>{reference(event.correlation_id)}</dd>
            </div>
            <div>
              <dt>Event subject</dt>
              <dd>{reference(event.subject_ref)}</dd>
            </div>
            <div>
              <dt>Authorization event</dt>
              <dd>{outcome ?? "Unavailable"}</dd>
            </div>
            <div>
              <dt>Gateway decision reference</dt>
              <dd>
                {reference(isGatewayDecision ? event.subject_ref : undefined)}
              </dd>
            </div>
          </dl>
        )}
      </section>
      <dl className="audit-facts">
        <div>
          <dt>Audit actor / agent identity</dt>
          <dd>Unavailable</dd>
        </div>
        <div>
          <dt>Resource and action</dt>
          <dd>Unavailable</dd>
        </div>
        <div>
          <dt>Policy version reference</dt>
          <dd>Unavailable</dd>
        </div>
      </dl>
      <ApprovalReferences record={record} scope={scope} />
      <section aria-label="Related event timeline">
        <h3>Related event timeline</h3>
        <p>
          Uses the exact event and any events with the same correlation ID in
          the loaded feed. {sampledStatus}
        </p>
        {related.length ? (
          <Timeline
            items={related.map((item) => ({
              id: item.event_id ?? record.event_id,
              title: item.kind,
              timestamp: item.occurred_at,
              description: `Source: ${item.producer}`,
            }))}
            label="Events sharing the linked event correlation ID"
          />
        ) : (
          <p>No dated related events are available.</p>
        )}
      </section>
    </div>
  );
}

export function AuditDetail(props: {
  record: AuditRecord;
  scope: AuditScope;
  sampledEvents: DashboardEvent[];
  sampledStatus: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog
      title="Audit reference details"
      description="Read-only Gateway reference and related event metadata."
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button
          variant="secondary"
          size="sm"
          aria-label={`View audit reference ${props.record.audit_ref}`}
        >
          View details
        </Button>
      }
    >
      {open && <EventDetail {...props} />}
    </Dialog>
  );
}
