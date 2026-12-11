"use client";

import { useEffect, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useSession } from "@/components/auth/session-provider";
import { SessionLoading } from "@/components/auth/session-notice";
import { Button } from "@/components/ui";

export function ProtectedRoute({
  children,
  allowMockPreview = false,
}: {
  children: ReactNode;
  /** Explicitly enables mock-only preview content; this never authorizes API calls. */
  allowMockPreview?: boolean;
}) {
  const { state, refresh, logout } = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (state.status === "unauthenticated" || state.status === "expired") {
      router.replace(
        `/login?returnTo=${encodeURIComponent(pathname || "/workspace")}`,
      );
    } else if (state.status === "denied") {
      router.replace("/access-denied");
    }
  }, [pathname, router, state.status]);

  if (
    state.status === "initializing" ||
    state.status === "signing-in" ||
    state.status === "signing-out"
  ) {
    return (
      <SessionLoading
        label={
          state.status === "signing-out"
            ? "Ending your session"
            : "Verifying your session"
        }
      />
    );
  }
  if (state.status === "unavailable") {
    return (
      <div className="auth-status-panel auth-status-error" role="alert">
        <strong>
          {state.logoutUnconfirmed
            ? "Sign-out could not be confirmed"
            : "Authentication service unavailable"}
        </strong>
        <p>
          {state.error?.message ??
            "Protected workspace access could not be verified."}
        </p>
        <p>
          Protected data remains unavailable until the server verifies this
          session.
        </p>
        <div className="auth-status-actions">
          {state.logoutUnconfirmed ? (
            <Button
              variant="secondary"
              onClick={() => {
                void logout().catch(() => {});
              }}
            >
              Retry sign-out
            </Button>
          ) : (
            <>
              <Button variant="secondary" onClick={() => void refresh()}>
                Retry session check
              </Button>
              <Link href="/login">Return to sign in</Link>
            </>
          )}
        </div>
      </div>
    );
  }
  if (
    state.status === "denied" ||
    state.status === "unauthenticated" ||
    state.status === "expired"
  ) {
    return (
      <SessionLoading
        label={
          state.status === "denied"
            ? "Opening access-denied information"
            : "Returning to sign in"
        }
      />
    );
  }
  if (!state.session) return <SessionLoading label="Verifying your session" />;
  if (state.session.source === "development-mock" && !allowMockPreview) {
    return (
      <div className="auth-status-panel auth-status-error" role="alert">
        <strong>Mock identity cannot open this protected view</strong>
        <p>
          Development mock authentication is limited to explicitly marked UI
          previews.
        </p>
      </div>
    );
  }
  return (
    <>
      {state.session.source === "development-mock" && (
        <div className="mock-preview-banner" role="status">
          DEVELOPMENT MOCK · preview only · no protected APIs or permissions are
          available
        </div>
      )}
      {children}
    </>
  );
}
