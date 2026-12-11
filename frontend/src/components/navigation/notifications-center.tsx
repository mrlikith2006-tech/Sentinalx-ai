"use client";

import { useState } from "react";
import Link from "next/link";
import { Bell, X } from "lucide-react";
import {
  Button,
  EmptyState,
  Popover,
  SelectField,
  StatusIndicator,
} from "@/components/ui";
import { useAppStore } from "@/store/app-store";
import { useSession } from "@/hooks/use-session";
import { notificationScope } from "@/lib/notification-events";

const labels = {
  security: "Security",
  approval: "Human approval",
  simulation: "Simulation",
  research: "Research",
  service: "Service availability",
} as const;

export function NotificationsCenter() {
  const { state } = useSession();
  const scope =
    state.status === "authenticated" && state.session?.source === "server"
      ? notificationScope(state.session)
      : null;
  return <NotificationView key={scope ?? "no-session"} scope={scope} />;
}

function NotificationView({ scope }: { scope: string | null }) {
  const [open, setOpen] = useState(false);
  const [read, setRead] = useState("all");
  const [category, setCategory] = useState("all");
  const notices = useAppStore((store) => store.notifications);
  const preference = useAppStore(
    (store) => store.displayPreferences.notifications,
  );
  const mark = useAppStore((store) => store.markNotifications);
  const dismiss = useAppStore((store) => store.dismissNotification);
  const clear = useAppStore((store) => store.clearNotifications);
  const visible = notices.filter(
    (row) =>
      row.scope === scope &&
      (preference === "all" || row.tone === "warning" || row.tone === "error"),
  );
  const unread = visible.filter((row) => !row.read).length;
  const rows = visible.filter(
    (row) =>
      (category === "all" || category === row.category) &&
      (read === "all" || row.read === (read === "read")),
  );
  return (
    <Popover
      label="Notifications"
      align="end"
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button
          variant="ghost"
          size="sm"
          className="app-icon-button"
          aria-label={`Notifications, ${unread} unread`}
        >
          <Bell size={17} aria-hidden="true" />
          <span className="app-notification-count">{unread || ""}</span>
        </Button>
      }
    >
      <div className="app-notifications">
        <div className="app-notifications-heading">
          <strong>Notifications</strong>
          <span role="status">{unread} unread · current session</span>
        </div>
        <div className="notification-filters">
          <SelectField
            label="Category"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            options={[
              { value: "all", label: "All categories" },
              ...Object.entries(labels).map(([value, label]) => ({
                value,
                label,
              })),
            ]}
          />
          <SelectField
            label="Read state"
            value={read}
            onChange={(event) => setRead(event.target.value)}
            options={[
              { value: "all", label: "All notices" },
              { value: "unread", label: "Unread" },
              { value: "read", label: "Read" },
            ]}
          />
        </div>
        {rows.length > 0 && (
          <div className="notification-actions">
            <Button
              variant="ghost"
              size="sm"
              disabled={rows.every((row) => row.read)}
              onClick={() =>
                mark(
                  rows.map((row) => row.id),
                  true,
                )
              }
            >
              Mark visible as read
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => clear(rows.map((row) => row.id))}
            >
              Clear visible
            </Button>
          </div>
        )}
        {rows.length ? (
          <ul>
            {rows.map((row) => (
              <li key={row.id}>
                <div>
                  <StatusIndicator
                    label={row.read ? "Read" : "Unread"}
                    tone={row.read ? "neutral" : "info"}
                  />
                  <strong>{row.title}</strong>
                  <p>{row.message}</p>
                  <small>
                    {labels[row.category]} ·{" "}
                    <time dateTime={row.createdAt}>
                      {new Date(row.createdAt).toLocaleString()}
                    </time>
                  </small>
                  <div className="notification-actions">
                    <Link
                      href={row.href}
                      onClick={() => {
                        mark([row.id], true);
                        setOpen(false);
                      }}
                    >
                      Open details
                    </Link>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => mark([row.id], !row.read)}
                    >
                      {row.read ? "Mark unread" : "Mark read"}
                    </Button>
                  </div>
                </div>
                <button
                  type="button"
                  className="app-notice-dismiss"
                  onClick={(event) => {
                    event.currentTarget
                      .closest(".app-notifications")
                      ?.querySelector("select")
                      ?.focus();
                    dismiss(row.id);
                  }}
                  aria-label={`Dismiss ${row.title}`}
                >
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState
            title="No matching notifications"
            description={
              scope
                ? "New authorized activity appears here as it is received."
                : "A verified session is required to receive activity notifications."
            }
          />
        )}
        {preference === "important" && (
          <p className="app-notification-foot">
            Settings limits this view to warnings and errors.
          </p>
        )}
      </div>
    </Popover>
  );
}
