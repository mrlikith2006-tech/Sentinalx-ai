import type { AuthSession } from "@/types/auth";
import type { AppNotification } from "@/store/app-store";
import type { DashboardFrame } from "@/lib/api/schemas";

export const notificationScope = (session: AuthSession) =>
  `${session.sessionId}:${session.activeOrganizationId}`;
export type LiveEventFrame = Extract<
  DashboardFrame,
  { type: "dashboard.event" }
>;

const notices: Partial<
  Record<LiveEventFrame["event"]["kind"], [AppNotification["category"], string]>
> = {
  "security.assessed": ["security", "Security assessment recorded"],
  "security.blocked": ["security", "Security block recorded"],
  "authorization.denied": ["security", "Authorization denied"],
  "privacy.blocked": ["security", "Privacy block recorded"],
  "approval.requested": ["approval", "Human approval requested"],
  "research.started": ["research", "Research experiment started"],
  "research.finished": ["research", "Research experiment finished"],
  "service.healthy": ["service", "Service health event recorded"],
  "service.failed": ["service", "Service failure event recorded"],
};

export function notificationForFrame(frame: LiveEventFrame, scope: string) {
  const data = notices[frame.event.kind];
  if (!data) return undefined;
  const [category, title] = data;
  const tone =
    frame.severity === "error"
      ? "error"
      : frame.severity === "warning"
        ? "warning"
        : "info";
  return {
    id: frame.event.event_id.toLowerCase(),
    scope,
    category,
    title,
    tone,
    href: `/threat-monitoring?event=${encodeURIComponent(frame.event.event_id)}`,
    createdAt: frame.event.occurred_at,
    source: "websocket",
    message: "Open the authorized event record for details.",
  } satisfies Omit<AppNotification, "read">;
}
