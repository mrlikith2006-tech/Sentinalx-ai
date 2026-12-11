"use client";

import { useSession } from "@/components/auth/session-provider";

export function SessionNotice() {
  const { state, dismissNotice } = useSession();
  if (!state.notice) return null;
  const expired = state.notice.kind === "expired";

  return (
    <div
      className={`session-notice ${expired ? "session-notice-expired" : ""}`}
      role={expired ? "alert" : "status"}
      aria-live={expired ? "assertive" : "polite"}
    >
      <span className="session-notice-symbol" aria-hidden="true">
        {expired ? "!" : "◷"}
      </span>
      <p>{state.notice.message}</p>
      {expired ? (
        <a href="/login">Sign in</a>
      ) : (
        <button
          type="button"
          onClick={dismissNotice}
          aria-label="Dismiss session expiration notice"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}

export function SessionLoading({
  label = "Checking your session",
}: {
  label?: string;
}) {
  return (
    <div className="auth-status-panel" role="status" aria-live="polite">
      <span className="auth-spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
