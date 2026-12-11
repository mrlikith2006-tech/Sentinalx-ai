import type { DashboardFrame } from "@/lib/api/schemas";
import type { DashboardEvent } from "@/components/dashboard/metrics";
import { spreadsheetCell } from "../../lib/privacy-presentation";

export type EventSeverity = "info" | "warning" | "error";
export type EventCategory =
  | "security"
  | "authorization"
  | "approval"
  | "privacy"
  | "risk"
  | "agent"
  | "service"
  | "research";
export type LiveEventFrame = Extract<
  DashboardFrame,
  { type: "dashboard.event" }
>;

export interface MonitoredEvent {
  event: DashboardEvent;
  severity: EventSeverity;
  category: EventCategory;
  transport: "historical" | "live";
}

export const CATEGORY_LABELS: Record<EventCategory, string> = {
  security: "Security assessment",
  authorization: "Authorization",
  approval: "Approval",
  privacy: "Privacy assessment",
  risk: "Risk assessment update",
  agent: "Agent lifecycle",
  service: "Service health",
  research: "Research activity",
};

/** REST Event lacks severity; this mapping mirrors backend/contracts/event_protocol.md. */
export function severityForKind(kind: DashboardEvent["kind"]): EventSeverity {
  if (kind === "service.failed") return "error";
  if (
    [
      "security.blocked",
      "authorization.denied",
      "approval.requested",
      "privacy.blocked",
    ].includes(kind)
  )
    return "warning";
  return "info";
}

export function categoryForKind(kind: DashboardEvent["kind"]): EventCategory {
  return kind.split(".")[0] as EventCategory;
}

export function asMonitoredEvent(event: DashboardEvent): MonitoredEvent {
  return {
    event,
    severity: severityForKind(event.kind),
    category: categoryForKind(event.kind),
    transport: "historical",
  };
}

export function fromLiveFrame(frame: LiveEventFrame): MonitoredEvent {
  return {
    event: frame.event,
    severity: frame.severity,
    category: frame.category,
    transport: "live",
  };
}

export function eventKey(item: MonitoredEvent): string {
  const event = item.event;
  return (
    event.event_id ??
    `${event.correlation_id}:${event.subject_ref}:${event.kind}:${event.occurred_at ?? "time-unavailable"}`
  );
}

export function eventTimeBounds(
  range: string,
  customFrom: string,
  customTo: string,
  now = Date.now(),
): { since?: string; fromDay?: string; toDay?: string } {
  if (range === "custom")
    return {
      since: customFrom
        ? new Date(`${customFrom}T00:00:00.000Z`).toISOString()
        : undefined,
      fromDay: customFrom || undefined,
      toDay: customTo || undefined,
    };
  const durations: Record<string, number> = {
    "1h": 3_600_000,
    "24h": 86_400_000,
    "7d": 604_800_000,
    "30d": 2_592_000_000,
  };
  return {
    since:
      range in durations
        ? new Date(now - durations[range]).toISOString()
        : undefined,
  };
}

export function matchesEventSearch(
  item: MonitoredEvent,
  search: string,
): boolean {
  if (!search.trim()) return true;
  const event = item.event;
  const haystack = [
    event.event_id,
    event.correlation_id,
    event.organization_id,
    event.subject_ref,
    event.kind,
    event.producer,
    item.category,
    item.severity,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return haystack.includes(search.trim().toLowerCase());
}

export function toSafeCsv(items: readonly MonitoredEvent[]): string {
  const columns = [
    "occurred_at",
    "event_id",
    "kind",
    "category",
    "severity",
    "producer",
    "correlation_id",
    "organization_id",
    "transport",
  ] as const;
  return [
    columns.join(","),
    ...items.map((item) =>
      [
        item.event.occurred_at,
        item.event.event_id,
        item.event.kind,
        item.category,
        item.severity,
        item.event.producer,
        item.event.correlation_id,
        item.event.organization_id,
        item.transport,
      ]
        .map(spreadsheetCell)
        .join(","),
    ),
  ].join("\r\n");
}
