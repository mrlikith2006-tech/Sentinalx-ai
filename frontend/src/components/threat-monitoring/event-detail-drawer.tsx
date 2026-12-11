"use client";

import { Database, Fingerprint, Link2, ShieldAlert } from "lucide-react";
import { Drawer, MetadataViewer, StatusIndicator } from "@/components/ui";
import type { MonitoredEvent } from "@/components/threat-monitoring/event-model";

export function EventDetailDrawer({
  item,
  onClose,
}: {
  item: MonitoredEvent | null;
  onClose(): void;
}) {
  const event = item?.event;
  const subjectLabel = event?.kind.startsWith("authorization.")
    ? "Authorization decision reference"
    : event?.kind.startsWith("privacy.")
      ? "Privacy assessment reference"
      : event?.kind.startsWith("security.")
        ? "Security assessment or block reference"
        : event?.kind === "risk.updated"
          ? "Risk update subject reference (assessment or decision not distinguished)"
          : "Event subject reference";

  return (
    <Drawer
      open={Boolean(item)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title="Security event details"
      description="Contract-backed event envelope and available evidence references."
    >
      {item && event && (
        <div className="tm-detail-stack">
          <div className="tm-detail-banner">
            <ShieldAlert size={18} aria-hidden="true" />
            <div>
              <strong>{event.kind}</strong>
              <span>
                {event.producer} · {item.category} ·{" "}
                {item.transport === "live"
                  ? "Live notification"
                  : "Historical REST record"}
              </span>
            </div>
            <StatusIndicator
              label={`${item.severity} severity`}
              tone={
                item.severity === "error"
                  ? "critical"
                  : item.severity === "warning"
                    ? "warning"
                    : "info"
              }
            />
          </div>
          <MetadataViewer
            title="Event envelope"
            values={{
              occurred_at_utc: event.occurred_at ?? null,
              event_id: event.event_id ?? null,
              schema_version: event.schema_version ?? null,
              correlation_id: event.correlation_id,
              organization_id: event.organization_id,
              producer: event.producer,
              canonical_kind: event.kind,
              severity: item.severity,
              source: item.transport,
            }}
          />
          <section className="tm-reference-card">
            <h3>
              <Fingerprint size={15} aria-hidden="true" /> Assessment evidence
            </h3>
            <dl>
              <div>
                <dt>{subjectLabel}</dt>
                <dd>
                  <code>{event.subject_ref}</code>
                </dd>
              </div>
              <div>
                <dt>Assessment confidence</dt>
                <dd>
                  Unavailable — the event contract carries no confidence field.
                </dd>
              </div>
              <div>
                <dt>Detection model reference</dt>
                <dd>
                  Unavailable — the event contract carries no model identifier.
                </dd>
              </div>
              <div>
                <dt>Privacy assessment reference</dt>
                <dd>
                  {event.kind.startsWith("privacy.")
                    ? event.subject_ref
                    : "Not attributed by this event kind"}
                </dd>
              </div>
              <div>
                <dt>Authorization decision reference</dt>
                <dd>
                  {event.kind.startsWith("authorization.")
                    ? event.subject_ref
                    : "Not attributed by this event kind"}
                </dd>
              </div>
              <div>
                <dt>Risk assessment reference</dt>
                <dd>
                  {event.kind === "risk.updated"
                    ? "Subject reference is available; assessment versus decision is unspecified."
                    : "Not attributed by this event kind"}
                </dd>
              </div>
            </dl>
          </section>
          <p className="tm-privacy-note">
            <Database size={14} aria-hidden="true" /> Raw prompts, completions,
            retrieved content, credentials and arbitrary payloads are not part
            of the v1 event schema and are not displayed.
          </p>
          <p className="tm-correlation">
            <Link2 size={14} aria-hidden="true" /> Correlation identifier:{" "}
            <code>{event.correlation_id}</code>
          </p>
        </div>
      )}
    </Drawer>
  );
}
