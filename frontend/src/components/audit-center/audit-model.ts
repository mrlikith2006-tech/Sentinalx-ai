import type { AuditRecord } from "@/components/zero-trust/types";
import type { DashboardEvent } from "@/components/dashboard/metrics";

export const PAGE_SIZE = 25;
export const RELATED_LIMIT = 100;

export const categories = [
  {
    id: "agent",
    label: "Agent lifecycle events",
    detail: "Started and stopped events only.",
  },
  {
    id: "authentication",
    label: "Authentication events",
    detail:
      "Authentication events are absent from the Gateway event vocabulary.",
  },
  {
    id: "authorization",
    label: "Authorization decisions",
    detail:
      "Allowed and denied event kinds. Policy and reason codes are absent.",
  },
  {
    id: "permissions",
    label: "Permission changes",
    detail: "Grant and revocation audit detail is not published.",
  },
  {
    id: "policy",
    label: "Policy updates",
    detail: "Policy inventory has no link from audit references.",
  },
  {
    id: "mcp",
    label: "MCP tool requests",
    detail: "MCP audit entries are not part of the Gateway event vocabulary.",
  },
  {
    id: "human",
    label: "Human approval decisions",
    detail:
      "A request event or approval reference does not supply the later decision.",
  },
  {
    id: "privacy",
    label: "Privacy assessment references",
    detail: "Assessment and block event kinds only.",
  },
  {
    id: "service",
    label: "Service failure references",
    detail:
      "Failure event kind only. The event does not identify the affected service.",
  },
  {
    id: "integrity",
    label: "Audit integrity events",
    detail: "Devin's audit.integrity records are not published by the Gateway.",
  },
] as const;

const categoryByKind: Partial<Record<DashboardEvent["kind"], string>> = {
  "agent.started": "agent",
  "agent.stopped": "agent",
  "authorization.allowed": "authorization",
  "authorization.denied": "authorization",
  "privacy.assessed": "privacy",
  "privacy.blocked": "privacy",
  "service.failed": "service",
};

export const availableCategories = categories.filter(({ id }) =>
  Object.values(categoryByKind).includes(id),
);
export const categoryOf = (event?: DashboardEvent) =>
  event && categoryByKind[event.kind];
export const decisionKind = (event?: DashboardEvent) =>
  event?.kind === "authorization.allowed"
    ? "allowed"
    : event?.kind === "authorization.denied"
      ? "denied"
      : undefined;
export const sameId = (a: string, b: string) =>
  a.toLowerCase() === b.toLowerCase();

export function eventIndex(events: DashboardEvent[]) {
  return new Map(
    events.flatMap((event) =>
      event.event_id ? [[event.event_id.toLowerCase(), event] as const] : [],
    ),
  );
}

export function matchesAudit(
  row: AuditRecord,
  event: DashboardEvent | undefined,
  filters: {
    search: string;
    correlation: string;
    category: string;
    decision: string;
    until: string;
  },
) {
  const day = new Date(row.created_at).toISOString().slice(0, 10);
  return (
    (!filters.until || day <= filters.until) &&
    (!filters.search ||
      [row.id, row.audit_ref, row.event_id].some((value) =>
        value.toLowerCase().includes(filters.search),
      )) &&
    (!filters.correlation ||
      event?.correlation_id.toLowerCase().includes(filters.correlation) ===
        true) &&
    (filters.category === "all" || categoryOf(event) === filters.category) &&
    (filters.decision === "all" || decisionKind(event) === filters.decision)
  );
}
